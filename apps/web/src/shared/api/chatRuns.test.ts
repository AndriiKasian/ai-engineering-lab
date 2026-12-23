import { describe, expect, it, vi } from "vitest";

import {
  cancelRun,
  getRunStatus,
  submitRun,
  type RunCreateRequest,
} from "./chatRuns";
import {
  AccessTokenError,
  createAuthenticatedApiClient,
  type ApiClient,
  type ApiFetch,
} from "./client";
import type { RunEvent } from "./sse";

const ORIGIN = "http://api.test";
const CONVERSATION = "11111111-1111-4111-8111-111111111111";
const RUN = "22222222-2222-4222-8222-222222222222";
const REQUEST_ID = "33333333-3333-4333-8333-333333333333";
const NOW = "2026-12-23T10:00:00Z";
const encoder = new TextEncoder();

const REQUEST: RunCreateRequest = {
  client_request_id: REQUEST_ID,
  message: "Hello",
  selection: { mode: "manual", model_key: "openai:gpt-6-luna" },
};

interface Seen {
  method: string;
  url: string;
  authorization: string | null;
  accept: string | null;
  body: unknown;
}

function setup(
  respond: (request: Request, call: number) => Response | Promise<Response>,
  options: { scheme?: "Bearer" | "Demo"; token?: () => Promise<string> } = {},
) {
  const seen: Seen[] = [];
  const fetchStub: ApiFetch = async (request) => {
    const text = await request.clone().text();
    seen.push({
      method: request.method,
      url: request.url,
      authorization: request.headers.get("Authorization"),
      accept: request.headers.get("Accept"),
      body: text === "" ? null : (JSON.parse(text) as unknown),
    });
    return respond(request, seen.length);
  };
  const client: ApiClient = createAuthenticatedApiClient({
    baseUrl: ORIGIN,
    fetch: fetchStub,
    getAccessToken: options.token ?? (() => Promise.resolve("synthetic-token")),
    ...(options.scheme === undefined
      ? {}
      : { authorizationScheme: options.scheme }),
  });
  return { client, seen };
}

const json = (
  body: unknown,
  status = 200,
  headers: Record<string, string> = {},
) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", ...headers },
  });

const chatError = (code: string, extra: Record<string, unknown> = {}) => ({
  error: { code, message: "A fixed message", ...extra },
});

function sse(...chunks: string[]) {
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
      controller.close();
    },
  });
  return new Response(stream, {
    status: 200,
    headers: { "Content-Type": "text/event-stream; charset=utf-8" },
  });
}

const started = (sequence = 1) =>
  `event: run.started\ndata: ${JSON.stringify({
    run_id: RUN,
    sequence,
    timestamp: NOW,
    type: "run.started",
    data: {
      model_key: "openai:gpt-6-luna",
      decision: {
        mode: "manual",
        requested_model_key: "openai:gpt-6-luna",
        policy: null,
        reason: "manual_selection",
      },
    },
  })}\n\n`;

const statusView = (status: string, id = RUN) => ({
  id,
  conversation_id: CONVERSATION,
  status,
  terminal_code: null,
  selection_mode: "manual",
  requested_model_key: "openai:gpt-6-luna",
  requested_policy: null,
  decision: null,
  message: null,
  usage: null,
  cost_exceeded_reservation: false,
  cancel_requested: false,
  admitted_at: NOW,
  finished_at: null,
});

describe("submitRun", () => {
  it("posts the request once, authenticated, and returns the validated event stream", async () => {
    const { client, seen } = setup(() => sse(started()));

    const result = await submitRun(client, CONVERSATION, REQUEST);

    expect(result.kind).toBe("stream");
    expect(seen).toHaveLength(1);
    expect(seen[0]).toMatchObject({
      method: "POST",
      url: `${ORIGIN}/api/v1/conversations/${CONVERSATION}/runs`,
      authorization: "Bearer synthetic-token",
    });
    // exactly the generated request, and nothing else
    expect(seen[0]?.body).toEqual(REQUEST);
    expect(Object.keys(seen[0]?.body as object).sort()).toEqual([
      "client_request_id",
      "message",
      "selection",
    ]);
    if (result.kind !== "stream") return;
    const events: RunEvent[] = [];
    for await (const event of result.events) events.push(event);
    expect(events.map((e) => e.type)).toEqual(["run.started"]);
  });

  it("sends an automatic policy as the contract defines it", async () => {
    const { client, seen } = setup(() => sse(started()));
    await submitRun(client, CONVERSATION, {
      ...REQUEST,
      selection: { mode: "automatic", policy: "rule.balanced" },
    });
    expect(seen[0]?.body).toMatchObject({
      selection: { mode: "automatic", policy: "rule.balanced" },
    });
  });

  it("uses the demo credential for a demo principal", async () => {
    const { client, seen } = setup(() => sse(started()), { scheme: "Demo" });
    await submitRun(client, CONVERSATION, REQUEST);
    expect(seen[0]?.authorization).toBe("Demo synthetic-token");
  });

  it("reports an admission refusal with its code, as definitive below 500", async () => {
    const cases: [number, Response, string | null][] = [
      [
        404,
        json(chatError("conversation_not_found"), 404),
        "conversation_not_found",
      ],
      [413, json(chatError("message_too_large"), 413), "message_too_large"],
      [
        422,
        json(chatError("invalid_request", { fields: ["body.message"] }), 422),
        "invalid_request",
      ],
      [401, new Response("Unauthorized", { status: 401 }), null],
      [403, new Response("", { status: 403 }), null],
    ];
    for (const [status, response, code] of cases) {
      const { client, seen } = setup(() => response);
      const result = await submitRun(client, CONVERSATION, REQUEST);
      expect(result).toMatchObject({
        kind: "refused",
        status,
        definitive: true,
      });
      expect(
        result.kind === "refused" ? (result.error?.code ?? null) : "x",
      ).toBe(code);
      expect(seen).toHaveLength(1);
    }
  });

  it("reads the existing run of a duplicate request and the wait of a rate limit", async () => {
    const exists = setup(() =>
      json(chatError("run_exists", { run_id: RUN }), 409),
    );
    expect(await submitRun(exists.client, CONVERSATION, REQUEST)).toMatchObject(
      {
        kind: "refused",
        status: 409,
        error: { code: "run_exists", runId: RUN },
      },
    );

    const limited = setup(() =>
      json(chatError("quota_exceeded"), 429, { "Retry-After": "42" }),
    );
    expect(
      await submitRun(limited.client, CONVERSATION, REQUEST),
    ).toMatchObject({
      kind: "refused",
      status: 429,
      error: { code: "quota_exceeded", retryAfter: 42 },
    });

    // a run_id that is not a UUID is not trusted
    const odd = setup(() =>
      json(chatError("run_exists", { run_id: "../x" }), 409),
    );
    expect(await submitRun(odd.client, CONVERSATION, REQUEST)).toMatchObject({
      error: { code: "run_exists", runId: null },
    });
  });

  it("treats a chat error envelope as a refusal even on a 503", async () => {
    const { client } = setup(() =>
      json(chatError("provider_not_configured"), 503),
    );
    expect(await submitRun(client, CONVERSATION, REQUEST)).toMatchObject({
      kind: "refused",
      status: 503,
      definitive: true,
      error: { code: "provider_not_configured" },
    });
  });

  it("does not treat a server failure as a definitive refusal, and never repeats the request", async () => {
    for (const status of [500, 502, 503, 504]) {
      const { client, seen } = setup(() => new Response("oops", { status }));
      const result = await submitRun(client, CONVERSATION, REQUEST);
      expect(result).toMatchObject({
        kind: "refused",
        status,
        definitive: false,
      });
      expect(seen).toHaveLength(1);
    }
  });

  it("separates transport failures from HTTP answers", async () => {
    const network = setup(() => {
      throw new TypeError("network error");
    });
    expect(await submitRun(network.client, CONVERSATION, REQUEST)).toEqual({
      kind: "unknown",
    });
    expect(network.seen).toHaveLength(1); // no automatic repeat of the paid request

    const interactive = setup(() => sse(started()), {
      token: () => Promise.reject(new AccessTokenError(true)),
    });
    expect(await submitRun(interactive.client, CONVERSATION, REQUEST)).toEqual({
      kind: "not_sent",
      interactionRequired: true,
    });
    expect(interactive.seen).toHaveLength(0);

    const broken = setup(() => sse(started()), {
      token: () => Promise.reject(new Error("provider detail")),
    });
    expect(await submitRun(broken.client, CONVERSATION, REQUEST)).toEqual({
      kind: "not_sent",
      interactionRequired: false,
    });
  });

  it("reports an aborted request, before and during the call", async () => {
    const before = new AbortController();
    before.abort();
    const first = setup(() => sse(started()));
    expect(
      await submitRun(first.client, CONVERSATION, REQUEST, before.signal),
    ).toEqual({
      kind: "aborted",
    });
    expect(first.seen).toHaveLength(0);

    const during = new AbortController();
    const second = setup(
      (request) =>
        new Promise<Response>((_resolve, reject) => {
          request.signal.addEventListener("abort", () => {
            reject(new DOMException("The request was aborted", "AbortError"));
          });
          during.abort();
        }),
    );
    expect(
      await submitRun(second.client, CONVERSATION, REQUEST, during.signal),
    ).toEqual({
      kind: "aborted",
    });
  });

  it("does not accept a success that is not an event stream, and releases it", async () => {
    const cancelled = vi.fn();
    const body = new ReadableStream<Uint8Array>({ cancel: cancelled });
    const html = setup(
      () =>
        new Response(body, {
          status: 200,
          headers: { "Content-Type": "text/html" },
        }),
    );
    expect(await submitRun(html.client, CONVERSATION, REQUEST)).toEqual({
      kind: "unknown",
    });
    await vi.waitFor(() => {
      expect(cancelled).toHaveBeenCalled();
    });

    const empty = setup(
      () =>
        new Response(null, {
          status: 200,
          headers: { "Content-Type": "text/event-stream" },
        }),
    );
    expect(await submitRun(empty.client, CONVERSATION, REQUEST)).toEqual({
      kind: "unknown",
    });
  });
});

describe("getRunStatus", () => {
  it("returns the authoritative run", async () => {
    const { client, seen } = setup(() => json(statusView("streaming")));
    const result = await getRunStatus(client, RUN);
    expect(result).toMatchObject({
      kind: "ok",
      run: { id: RUN, status: "streaming" },
    });
    expect(seen[0]).toMatchObject({
      method: "GET",
      url: `${ORIGIN}/api/v1/chat/runs/${RUN}`,
      authorization: "Bearer synthetic-token",
    });
  });

  it("uses the demo credential too", async () => {
    const { client, seen } = setup(() => json(statusView("completed")), {
      scheme: "Demo",
    });
    await getRunStatus(client, RUN);
    expect(seen[0]?.authorization).toBe("Demo synthetic-token");
  });

  it("tells a missing run, a rejected credential and a temporary failure apart", async () => {
    const answers: [Response, string][] = [
      [json(chatError("run_not_found"), 404), "not_found"],
      [new Response("no", { status: 401 }), "unauthorized"],
      [new Response("no", { status: 500 }), "unavailable"],
      [new Response("no", { status: 503 }), "unavailable"],
      [json(chatError("quota_exceeded"), 429), "unavailable"],
    ];
    for (const [response, kind] of answers) {
      const { client } = setup(() => response);
      expect((await getRunStatus(client, RUN)).kind).toBe(kind);
    }
    const network = setup(() => {
      throw new TypeError("network error");
    });
    expect((await getRunStatus(network.client, RUN)).kind).toBe("unavailable");
    const noToken = setup(() => json(statusView("streaming")), {
      token: () => Promise.reject(new AccessTokenError(true)),
    });
    expect((await getRunStatus(noToken.client, RUN)).kind).toBe("unauthorized");
  });

  it("does not accept the state of another run", async () => {
    const other = "44444444-4444-4444-8444-444444444444";
    const { client } = setup(() => json(statusView("completed", other)));
    expect((await getRunStatus(client, RUN)).kind).toBe("unavailable");
  });

  it("reports an aborted read", async () => {
    const controller = new AbortController();
    controller.abort();
    const { client, seen } = setup(() => json(statusView("streaming")));
    expect(await getRunStatus(client, RUN, controller.signal)).toEqual({
      kind: "aborted",
    });
    expect(seen).toHaveLength(0);
  });
});

describe("the status response is validated before it is believed", () => {
  const valid = (extra: Record<string, unknown> = {}) => ({
    ...statusView("completed"),
    decision: { mode: "manual", model_key: "openai:gpt-6-luna" },
    terminal_code: "provider_error",
    message: { content: "Saved", status: "incomplete" },
    cancel_requested: true,
    ...extra,
  });

  it("reads exactly the fields the interface uses", async () => {
    const { client } = setup(() => json(valid()));
    expect(await getRunStatus(client, RUN)).toEqual({
      kind: "ok",
      run: {
        id: RUN,
        status: "completed",
        cancelRequested: true,
        terminalCode: "provider_error",
        modelKey: "openai:gpt-6-luna",
        message: { content: "Saved", status: "incomplete" },
      },
    });
    const bare = setup(() => json(statusView("streaming")));
    expect(await getRunStatus(bare.client, RUN)).toMatchObject({
      kind: "ok",
      run: {
        modelKey: null,
        message: null,
        terminalCode: null,
        cancelRequested: false,
      },
    });
  });

  it("treats null, malformed and mismatched bodies as unavailable", async () => {
    const bodies: [string, unknown][] = [
      ["null", null],
      ["an array", []],
      ["a string", "completed"],
      ["a number", 7],
      ["an empty object", {}],
      ["another run", valid({ id: "44444444-4444-4444-8444-444444444444" })],
      ["no id", valid({ id: undefined })],
      ["an invalid status", valid({ status: "done" })],
      ["a numeric status", valid({ status: 3 })],
      ["no status", valid({ status: undefined })],
      ["a mistyped cancel flag", valid({ cancel_requested: "yes" })],
      ["no cancel flag", valid({ cancel_requested: undefined })],
      ["a mistyped terminal code", valid({ terminal_code: 5 })],
      ["a decision that is not an object", valid({ decision: "manual" })],
      ["a decision without a model", valid({ decision: { mode: "manual" } })],
      [
        "a decision with a mistyped model",
        valid({ decision: { model_key: 4 } }),
      ],
      ["a message that is not an object", valid({ message: "text" })],
      ["a message without content", valid({ message: { status: "complete" } })],
      [
        "a message with a mistyped content",
        valid({ message: { content: 4, status: "complete" } }),
      ],
      [
        "a message with an invalid status",
        valid({ message: { content: "x", status: "partial" } }),
      ],
    ];
    for (const [label, body] of bodies) {
      const { client } = setup(() => json(body));
      expect((await getRunStatus(client, RUN)).kind, label).toBe("unavailable");
    }
  });

  it("treats an empty or unparsable success as unavailable, without throwing", async () => {
    for (const response of [
      new Response("", {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
      new Response("{not json", {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
      new Response(null, { status: 204 }),
    ]) {
      const { client } = setup(() => response);
      expect((await getRunStatus(client, RUN)).kind).toBe("unavailable");
    }
  });
});

describe("cancelRun", () => {
  const view = (status = "streaming") => ({
    run_id: RUN,
    status,
    cancel_requested: true,
  });

  it("posts one cancel request and reports it as accepted, not as done", async () => {
    const { client, seen } = setup(() => json(view(), 202));
    const result = await cancelRun(client, RUN);
    expect(result).toMatchObject({
      kind: "accepted",
      view: { run_id: RUN, status: "streaming", cancel_requested: true },
    });
    expect(seen).toHaveLength(1);
    expect(seen[0]).toMatchObject({
      method: "POST",
      url: `${ORIGIN}/api/v1/chat/runs/${RUN}/cancel`,
      body: null,
    });
  });

  it("reports the state of a run that completed first", async () => {
    const { client } = setup(() => json(view("completed"), 202));
    expect(await cancelRun(client, RUN)).toMatchObject({
      kind: "accepted",
      view: { status: "completed" },
    });
  });

  it("uses the demo credential and reports failures without claiming success", async () => {
    const demo = setup(() => json(view(), 202), { scheme: "Demo" });
    await cancelRun(demo.client, RUN);
    expect(demo.seen[0]?.authorization).toBe("Demo synthetic-token");

    const answers: [Response, string][] = [
      [json(chatError("run_not_found"), 404), "not_found"],
      [new Response("no", { status: 401 }), "unauthorized"],
      [new Response("no", { status: 500 }), "unavailable"],
    ];
    for (const [response, kind] of answers) {
      const { client, seen } = setup(() => response);
      expect((await cancelRun(client, RUN)).kind).toBe(kind);
      expect(seen).toHaveLength(1); // never repeated by the transport
    }
    const network = setup(() => {
      throw new TypeError("network error");
    });
    expect((await cancelRun(network.client, RUN)).kind).toBe("unavailable");
    const other = setup(() =>
      json(
        {
          run_id: "44444444-4444-4444-8444-444444444444",
          status: "x",
          cancel_requested: true,
        },
        202,
      ),
    );
    expect((await cancelRun(other.client, RUN)).kind).toBe("unavailable");
  });
});

describe("the cancel response is validated before it is believed", () => {
  const view = (extra: Record<string, unknown> = {}) => ({
    run_id: RUN,
    status: "streaming",
    cancel_requested: true,
    ...extra,
  });

  it("treats null, malformed and mismatched bodies as unavailable", async () => {
    const bodies: [string, unknown][] = [
      ["null", null],
      ["an array", []],
      ["a string", "accepted"],
      ["an empty object", {}],
      ["another run", view({ run_id: "44444444-4444-4444-8444-444444444444" })],
      ["no run", view({ run_id: undefined })],
      ["an invalid status", view({ status: "stopped" })],
      ["no status", view({ status: undefined })],
      ["a mistyped flag", view({ cancel_requested: 1 })],
      ["no flag", view({ cancel_requested: undefined })],
    ];
    for (const [label, body] of bodies) {
      const { client } = setup(() => json(body, 202));
      expect((await cancelRun(client, RUN)).kind, label).toBe("unavailable");
    }
    const empty = setup(
      () =>
        new Response("", {
          status: 202,
          headers: { "Content-Type": "application/json" },
        }),
    );
    expect((await cancelRun(empty.client, RUN)).kind).toBe("unavailable");
    const broken = setup(
      () =>
        new Response("{nope", {
          status: 202,
          headers: { "Content-Type": "application/json" },
        }),
    );
    expect((await cancelRun(broken.client, RUN)).kind).toBe("unavailable");
  });

  it("accepts a valid body, whatever the run's status is", async () => {
    for (const status of [
      "admitted",
      "streaming",
      "completed",
      "cancelled",
      "failed",
    ]) {
      const { client } = setup(() => json(view({ status }), 202));
      expect(await cancelRun(client, RUN)).toEqual({
        kind: "accepted",
        view: { run_id: RUN, status, cancel_requested: true },
      });
    }
  });
});
