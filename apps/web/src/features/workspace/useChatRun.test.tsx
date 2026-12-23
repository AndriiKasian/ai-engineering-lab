import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import {
  AccessTokenError,
  createApiClient,
  createAuthenticatedApiClient,
  type ApiClient,
  type RunSelection,
} from "@/shared/api";

import { workspaceKeys } from "./queries";
import {
  ChatRunController,
  isActivePhase,
  selectionFor,
  useChatRun,
  type ChatRunState,
} from "./useChatRun";

const ORIGIN = "http://api.test";
const CONVERSATION = "11111111-1111-4111-8111-111111111111";
const OTHER_CONVERSATION = "99999999-9999-4999-8999-999999999999";
const RUN = "22222222-2222-4222-8222-222222222222";
const OTHER_RUN = "44444444-4444-4444-8444-444444444444";
const MESSAGE_ID = "55555555-5555-4555-8555-555555555555";
const NOW = "2026-12-23T10:00:00Z";
const LUNA = "openai:gpt-6-luna";
const MANUAL: RunSelection = { mode: "manual", model_key: LUNA };
const encoder = new TextEncoder();
const DELAYS = [0, 1, 1, 1] as const;

// --- synthetic wire data -------------------------------------------------------------

const decision = {
  mode: "manual",
  requested_model_key: LUNA,
  policy: null,
  reason: "manual_selection",
};
const finalMessage = (content: string, status = "complete") => ({
  id: MESSAGE_ID,
  role: "assistant",
  status,
  position: 2,
  content,
  created_at: NOW,
});
const usage = {
  input_tokens: 1,
  cached_input_tokens: 0,
  output_tokens: 2,
  reasoning_tokens: 0,
};

type EventSpec =
  | ["run.started"]
  | ["message.delta", string]
  | ["usage.updated"]
  | ["run.completed", string, "no-usage"?]
  | ["run.cancelled", string | null]
  | ["run.failed", string | null, string?];

function payload(spec: EventSpec): unknown {
  switch (spec[0]) {
    case "run.started":
      return { model_key: LUNA, decision };
    case "message.delta":
      return { text: spec[1] };
    case "usage.updated":
      return { input_tokens: 1, output_tokens: 2, provisional: true };
    case "run.completed":
      return {
        message: finalMessage(spec[1]),
        usage: spec[2] === "no-usage" ? null : usage,
      };
    case "run.cancelled":
      return {
        code: "cancel_requested",
        message: spec[1] === null ? null : finalMessage(spec[1], "incomplete"),
      };
    case "run.failed":
      return {
        code: spec[2] ?? "provider_error",
        message: spec[1] === null ? null : finalMessage(spec[1], "incomplete"),
      };
  }
}

function frame(spec: EventSpec, sequence: number, run = RUN): string {
  const body = {
    run_id: run,
    sequence,
    timestamp: NOW,
    type: spec[0],
    data: payload(spec),
  };
  return `event: ${spec[0]}\ndata: ${JSON.stringify(body)}\n\n`;
}

/** A hand-fed event stream, the body of the run response. */
class Feed {
  readonly cancelled = vi.fn();
  readonly response: Response;
  #controller!: ReadableStreamDefaultController<Uint8Array>;
  #sequence = 0;

  constructor() {
    const stream = new ReadableStream<Uint8Array>({
      start: (controller) => {
        this.#controller = controller;
      },
      cancel: this.cancelled,
    });
    this.response = new Response(stream, {
      status: 200,
      headers: { "Content-Type": "text/event-stream" },
    });
  }

  /** The request's abort ends the body with an error, as a real fetch does. */
  bind(signal: AbortSignal): void {
    signal.addEventListener("abort", () => {
      try {
        this.#controller.error(new DOMException("aborted", "AbortError"));
      } catch {
        // already closed
      }
    });
  }

  send(...specs: EventSpec[]): void {
    for (const spec of specs) {
      this.#controller.enqueue(encoder.encode(frame(spec, ++this.#sequence)));
    }
  }

  raw(text: string): void {
    this.#controller.enqueue(encoder.encode(text));
  }

  /** An event with an explicit sequence and run, for protocol violations. */
  sendAt(spec: EventSpec, sequence: number, run = RUN): void {
    this.#controller.enqueue(encoder.encode(frame(spec, sequence, run)));
  }

  end(): void {
    this.#controller.close();
  }

  fail(error: unknown = new TypeError("network error")): void {
    this.#controller.error(error);
  }
}

// --- harness -------------------------------------------------------------------------

const json = (
  body: unknown,
  status = 200,
  headers: Record<string, string> = {},
) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", ...headers },
  });
function refusal(
  code: string,
  status: number,
  extra: Record<string, unknown> = {},
  headers = {},
) {
  return json(
    { error: { code, message: "A fixed message", ...extra } },
    status,
    headers,
  );
}

function statusView(
  status: string,
  extra: Record<string, unknown> = {},
  id = RUN,
) {
  return {
    id,
    conversation_id: CONVERSATION,
    status,
    terminal_code: null,
    selection_mode: "manual",
    requested_model_key: LUNA,
    requested_policy: null,
    decision: { ...decision, model_key: LUNA },
    message: null,
    usage: null,
    cost_exceeded_reservation: false,
    cancel_requested: false,
    admitted_at: NOW,
    finished_at: null,
    ...extra,
  };
}

const savedMessage = (content: string, status = "complete") => ({
  id: MESSAGE_ID,
  run_id: RUN,
  role: "assistant",
  status,
  position: 2,
  content,
  created_at: NOW,
});

interface Logged {
  method: string;
  path: string;
  body: unknown;
  signal: AbortSignal;
}

type Responder = (
  request: Request,
  call: number,
) => Response | Promise<Response>;
interface Routes {
  run?: Responder;
  status?: Responder;
  cancel?: Responder;
}

function stubClient(routes: Routes) {
  const log: Logged[] = [];
  const counts = { run: 0, status: 0, cancel: 0 };
  const client = createApiClient({
    baseUrl: ORIGIN,
    fetch: async (request) => {
      const { pathname } = new URL(request.url);
      const text = await request.clone().text();
      log.push({
        method: request.method,
        path: pathname,
        body: text === "" ? null : (JSON.parse(text) as unknown),
        signal: request.signal,
      });
      const none: Responder = () => new Response("unexpected", { status: 500 });
      if (request.method === "POST" && pathname.endsWith("/runs")) {
        return (routes.run ?? none)(request, ++counts.run);
      }
      if (request.method === "POST" && pathname.endsWith("/cancel")) {
        return (routes.cancel ?? none)(request, ++counts.cancel);
      }
      if (
        request.method === "GET" &&
        pathname.startsWith("/api/v1/chat/runs/")
      ) {
        return (routes.status ?? none)(request, ++counts.status);
      }
      return new Response("unexpected", { status: 500 });
    },
  });
  return { client, log, counts };
}

function controllerFor(
  client: ApiClient,
  options: {
    conversation?: string;
    delays?: readonly number[];
    deadline?: number;
  } = {},
) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const refetch = vi.spyOn(queryClient, "refetchQueries");
  const controller = new ChatRunController(
    client,
    options.conversation ?? CONVERSATION,
    queryClient,
    options.delays ?? DELAYS,
    options.deadline,
  );
  controller.attach();
  const phases: string[] = [controller.getSnapshot().phase];
  controller.subscribe(() => {
    const phase = controller.getSnapshot().phase;
    if (phases.at(-1) !== phase) phases.push(phase);
  });
  return { controller, queryClient, refetch, phases };
}

const state = (controller: ChatRunController): ChatRunState =>
  controller.getSnapshot();
const until = async (check: () => boolean) => {
  await waitFor(() => {
    expect(check()).toBe(true);
  });
};

const feedRoute =
  (feed: Feed): Responder =>
  (request) => {
    feed.bind(request.signal);
    return feed.response;
  };

afterEach(() => {
  cleanup();
});

// --------------------------------------------------------------------------------------

describe("selectionFor", () => {
  it("names the chosen model or policy exactly as the contract requires", () => {
    expect(selectionFor({ kind: "model", key: LUNA })).toEqual(MANUAL);
    expect(selectionFor({ kind: "policy", id: "rule.balanced" })).toEqual({
      mode: "automatic",
      policy: "rule.balanced",
    });
    for (const id of ["rule.cost_first", "rule.balanced", "budget.aware"]) {
      expect(selectionFor({ kind: "policy", id })?.mode).toBe("automatic");
    }
  });

  it("sends nothing for what the contract cannot name", () => {
    expect(selectionFor(null)).toBeNull();
    expect(selectionFor({ kind: "policy", id: "policy.future" })).toBeNull();
    expect(selectionFor({ kind: "policy", id: "__proto__" })).toBeNull();
    expect(selectionFor({ kind: "model", key: "" })).toBeNull();
    expect(selectionFor({ kind: "model", key: "x".repeat(97) })).toBeNull();
    expect(selectionFor({ kind: "model", key: "x".repeat(96) })).not.toBeNull();
  });
});

describe("a run that streams to completion", () => {
  it("shows text before the end, then the committed result, and reads the saved conversation", async () => {
    const feed = new Feed();
    const { client, log } = stubClient({ run: feedRoute(feed) });
    const { controller, refetch, phases } = controllerFor(client);
    const admitted = vi.fn();

    expect(
      controller.submit({
        message: "  Hello  ",
        selection: MANUAL,
        onAdmitted: admitted,
      }),
    ).toBe(true);
    expect(state(controller)).toMatchObject({
      phase: "connecting",
      message: "Hello",
      text: "",
    });
    expect(admitted).not.toHaveBeenCalled();

    feed.send(["run.started"]);
    await until(() => state(controller).phase === "streaming");
    expect(state(controller)).toMatchObject({ runId: RUN, modelKey: LUNA });
    expect(admitted).toHaveBeenCalledTimes(1);

    feed.send(
      ["message.delta", "Hel"],
      ["usage.updated"],
      ["message.delta", "lo"],
    );
    await until(() => state(controller).text === "Hello");
    // incremental: nothing has ended, the stream is still open
    expect(state(controller).phase).toBe("streaming");
    expect(feed.cancelled).not.toHaveBeenCalled();

    feed.send(["run.completed", "Hello, committed."]);
    await until(() => state(controller).settled);
    expect(state(controller)).toMatchObject({
      phase: "completed",
      text: "Hello, committed.", // the committed message replaces the provisional text
      ending: { incomplete: false, stopLost: false },
      problem: null,
    });
    expect(phases).toEqual(["idle", "connecting", "streaming", "completed"]);
    expect(refetch).toHaveBeenCalledWith(
      { queryKey: workspaceKeys.conversation(CONVERSATION) },
      { throwOnError: true },
    );
    // the paid request was sent once, with the three contract fields
    const posts = log.filter((entry) => entry.path.endsWith("/runs"));
    expect(posts).toHaveLength(1);
    expect(posts[0]?.path).toBe(`/api/v1/conversations/${CONVERSATION}/runs`);
    expect(posts[0]?.body).toEqual({
      client_request_id: expect.stringMatching(/^[0-9a-f-]{36}$/) as unknown,
      message: "Hello",
      selection: MANUAL,
    });
    expect(admitted).toHaveBeenCalledTimes(1);
  });

  it("keeps the provisional text and reports it when the saved conversation cannot be read", async () => {
    const feed = new Feed();
    const { client } = stubClient({ run: feedRoute(feed) });
    const { controller, refetch } = controllerFor(client);
    refetch.mockRejectedValueOnce(new Error("offline"));

    controller.submit({ message: "Hi", selection: MANUAL });
    feed.send(
      ["run.started"],
      ["message.delta", "Hel"],
      ["run.completed", "Hello"],
    );
    await until(() => state(controller).problem !== null);

    expect(state(controller)).toMatchObject({
      phase: "completed",
      text: "Hello",
      settled: false,
      problem: { kind: "refresh_failed" },
    });
    controller.refresh(); // the safe manual refresh reads it again
    await until(() => state(controller).settled);
    expect(state(controller).problem).toBeNull();
  });

  it("applies nothing after a terminal event and releases the stream", async () => {
    const feed = new Feed();
    const { client } = stubClient({ run: feedRoute(feed) });
    const { controller } = controllerFor(client);

    controller.submit({ message: "Hi", selection: MANUAL });
    feed.send(
      ["run.started"],
      ["run.completed", "Done"],
      ["message.delta", "late"],
    );
    await until(() => state(controller).settled);

    expect(state(controller).text).toBe("Done");
    expect(feed.cancelled).toHaveBeenCalledTimes(1);
  });

  it("represents a failed run with its code and the partial text", async () => {
    const feed = new Feed();
    const { client } = stubClient({ run: feedRoute(feed) });
    const { controller, phases } = controllerFor(client);

    controller.submit({ message: "Hi", selection: MANUAL });
    feed.send(
      ["run.started"],
      ["message.delta", "Par"],
      ["run.failed", "Partial", "provider_timeout"],
    );
    await until(() => state(controller).settled);

    expect(phases).toEqual(["idle", "connecting", "streaming", "failed"]);
    expect(state(controller)).toMatchObject({
      phase: "failed",
      text: "Partial",
      ending: { code: "provider_timeout", incomplete: true },
    });
  });
});

describe("usage", () => {
  it("keeps the provider-reported usage of a completed run, by run, across submissions", async () => {
    const feed1 = new Feed();
    const feed2 = new Feed();
    let call = 0;
    const { client } = stubClient({
      run: (request) => feedRoute(++call === 1 ? feed1 : feed2)(request, call),
    });
    const { controller } = controllerFor(client);

    controller.submit({ message: "One", selection: MANUAL });
    feed1.send(["run.started"], ["run.completed", "First"]);
    await until(() => state(controller).settled);
    expect(state(controller).usageByRun).toEqual({
      [RUN]: { inputTokens: 1, outputTokens: 2 },
    });

    controller.submit({ message: "Two", selection: MANUAL });
    expect(state(controller).usageByRun[RUN]).toBeDefined(); // not lost by a new submission
    feed2.send(["run.started"]);
    await until(() => state(controller).phase === "streaming");
    expect(state(controller).usageByRun[RUN]).toEqual({
      inputTokens: 1,
      outputTokens: 2,
    });
  });

  it("invents nothing: no usage in the event, none recorded; stopped and failed runs add none", async () => {
    const none = new Feed();
    const a = stubClient({ run: feedRoute(none) });
    const first = controllerFor(a.client);
    first.controller.submit({ message: "Hi", selection: MANUAL });
    none.send(["run.started"], ["run.completed", "Done", "no-usage"]);
    await until(() => state(first.controller).settled);
    expect(state(first.controller).usageByRun).toEqual({});

    for (const terminal of [
      ["run.cancelled", "Part"],
      ["run.failed", "Part", "provider_error"],
    ] as EventSpec[]) {
      const feed = new Feed();
      const made = stubClient({ run: feedRoute(feed) });
      const parts = controllerFor(made.client);
      parts.controller.submit({ message: "Hi", selection: MANUAL });
      feed.send(["run.started"], terminal);
      await until(() => state(parts.controller).settled);
      expect(state(parts.controller).usageByRun, terminal[0]).toEqual({});
    }
  });

  it("is not carried to another conversation or identity", async () => {
    const feed = new Feed();
    const { client } = stubClient({ run: feedRoute(feed) });
    const { controller } = controllerFor(client);
    controller.submit({ message: "Hi", selection: MANUAL });
    feed.send(["run.started"], ["run.completed", "Done"]);
    await until(() => state(controller).settled);

    controller.dispose();
    expect(state(controller).usageByRun).toEqual({});
  });
});

describe("submitting", () => {
  it("lets only one submission through, also in the same instant", async () => {
    const feed = new Feed();
    const { client, counts } = stubClient({ run: feedRoute(feed) });
    const { controller } = controllerFor(client);

    const results = [
      controller.submit({ message: "Hi", selection: MANUAL }),
      controller.submit({ message: "Hi", selection: MANUAL }),
      controller.submit({ message: "Other", selection: MANUAL }),
    ];
    expect(results).toEqual([true, false, false]);
    feed.send(["run.started"]);
    await until(() => state(controller).phase === "streaming");
    expect(controller.submit({ message: "Hi", selection: MANUAL })).toBe(false);
    expect(counts.run).toBe(1);

    feed.send(["run.completed", "Done"]);
    await until(() => state(controller).settled);
    expect(isActivePhase(state(controller).phase)).toBe(false);
    expect(controller.submit({ message: "Next", selection: MANUAL })).toBe(
      true,
    );
  });

  it("does not send an empty message", () => {
    const { client, counts } = stubClient({});
    const { controller } = controllerFor(client);
    expect(controller.submit({ message: " \n\t ", selection: MANUAL })).toBe(
      false,
    );
    expect(counts.run).toBe(0);
    expect(state(controller).phase).toBe("idle");
  });

  it("keeps the draft when the API refuses, and a new attempt is a new request", async () => {
    const { client, log } = stubClient({
      run: () => refusal("quota_exceeded", 429, {}, { "Retry-After": "30" }),
    });
    const { controller, refetch } = controllerFor(client);
    const admitted = vi.fn();

    controller.submit({
      message: "Hi",
      selection: MANUAL,
      onAdmitted: admitted,
    });
    await until(() => state(controller).problem !== null);

    expect(state(controller)).toMatchObject({
      phase: "idle",
      message: null,
      problem: {
        kind: "refused",
        status: 429,
        code: "quota_exceeded",
        retryAfter: 30,
      },
    });
    expect(admitted).not.toHaveBeenCalled();
    expect(refetch).not.toHaveBeenCalled();
    controller.submit({ message: "Hi", selection: MANUAL });
    await until(() => log.length === 2);
    const ids = log.map(
      (entry) =>
        (entry.body as { client_request_id: string }).client_request_id,
    );
    expect(ids[0]).not.toBe(ids[1]);
  });

  it("reads the conversation again when another run is in progress, and starts nothing", async () => {
    const { client, counts } = stubClient({
      run: () => refusal("run_in_progress", 409),
    });
    const { controller, refetch } = controllerFor(client);

    controller.submit({ message: "Hi", selection: MANUAL });
    await until(() => state(controller).settled);

    expect(state(controller).problem).toMatchObject({
      kind: "refused",
      code: "run_in_progress",
    });
    expect(refetch).toHaveBeenCalledTimes(1);
    expect(counts).toMatchObject({ run: 1, status: 0, cancel: 0 });
  });

  it("reports an expired credential and an unavailable token, sending nothing", async () => {
    const unauthorized = stubClient({
      run: () => new Response("no", { status: 401 }),
    });
    const first = controllerFor(unauthorized.client);
    first.controller.submit({ message: "Hi", selection: MANUAL });
    await until(() => state(first.controller).problem !== null);
    expect(state(first.controller).problem).toEqual({ kind: "sign_in" });

    const sent = vi.fn(() => new Response("x"));
    const noToken = createAuthenticatedApiClient({
      baseUrl: ORIGIN,
      fetch: () => Promise.resolve(sent()),
      getAccessToken: () => Promise.reject(new AccessTokenError(false)),
    });
    const second = controllerFor(noToken);
    second.controller.submit({ message: "Hi", selection: MANUAL });
    await until(() => state(second.controller).problem !== null);
    expect(state(second.controller).problem).toEqual({ kind: "not_sent" });
    expect(sent).not.toHaveBeenCalled();
  });
});

describe("an unknown admission is never guessed or repeated", () => {
  async function unknownOutcome(routes: Routes) {
    const made = stubClient(routes);
    const parts = controllerFor(made.client);
    const admitted = vi.fn();
    parts.controller.submit({
      message: "Hi",
      selection: MANUAL,
      onAdmitted: admitted,
    });
    await until(() => state(parts.controller).problem !== null);
    return { ...made, ...parts, admitted };
  }

  it("after a network failure: reads the conversation, shows the uncertainty, sends once", async () => {
    const { controller, counts, refetch, admitted } = await unknownOutcome({
      run: () => {
        throw new TypeError("network error");
      },
    });
    await until(() => state(controller).settled);
    expect(state(controller)).toMatchObject({
      phase: "idle",
      runId: null,
      message: null,
      problem: { kind: "uncertain" },
    });
    expect(refetch).toHaveBeenCalledTimes(1);
    expect(counts).toMatchObject({ run: 1, status: 0 }); // no run id was invented
    expect(admitted).not.toHaveBeenCalled();
  });

  it("after a bare server error", async () => {
    const { controller, counts } = await unknownOutcome({
      run: () => new Response("oops", { status: 502 }),
    });
    expect(state(controller).problem).toEqual({ kind: "uncertain" });
    expect(counts.run).toBe(1);
  });

  it("after a success that is not a run stream", async () => {
    const { controller, counts } = await unknownOutcome({
      run: () =>
        new Response("<html>", {
          status: 200,
          headers: { "Content-Type": "text/html" },
        }),
    });
    expect(state(controller).problem).toEqual({ kind: "uncertain" });
    expect(counts.run).toBe(1);
  });

  it("after a stream that ends before run.started", async () => {
    const feed = new Feed();
    const made = stubClient({ run: feedRoute(feed) });
    const parts = controllerFor(made.client);
    parts.controller.submit({ message: "Hi", selection: MANUAL });
    feed.raw(": only a heartbeat\n\n");
    feed.end();
    await until(() => state(parts.controller).problem !== null);
    expect(state(parts.controller).problem).toEqual({ kind: "uncertain" });
    expect(made.counts).toMatchObject({ run: 1, status: 0 });
  });

  it("after an invalid first event", async () => {
    const feed = new Feed();
    const made = stubClient({ run: feedRoute(feed) });
    const parts = controllerFor(made.client);
    parts.controller.submit({ message: "Hi", selection: MANUAL });
    feed.sendAt(["message.delta", "x"], 1); // the first event must be run.started
    await until(() => state(parts.controller).problem !== null);
    expect(state(parts.controller).problem).toEqual({ kind: "uncertain" });
    expect(feed.cancelled).toHaveBeenCalled();
  });

  it("blocks every other submission, and resends the very same request only on explicit retry", async () => {
    const { controller, log, counts } = await unknownOutcome({
      run: () => new Response("oops", { status: 503 }),
    });
    expect(state(controller)).toMatchObject({
      phase: "idle",
      unresolved: true,
      problem: { kind: "uncertain" },
    });
    const id = (n: number) =>
      (log[n]?.body as { client_request_id: string }).client_request_id;

    // not the same message, not another one, not even an edited one
    expect(controller.submit({ message: "Hi", selection: MANUAL })).toBe(false);
    expect(controller.submit({ message: "Other", selection: MANUAL })).toBe(
      false,
    );
    expect(
      controller.submit({
        message: "Hi",
        selection: { mode: "automatic", policy: "rule.balanced" },
      }),
    ).toBe(false);
    expect(counts.run).toBe(1);

    expect(controller.retryUnresolved()).toBe(true);
    expect(controller.retryUnresolved()).toBe(false); // already sending
    await until(() => log.length === 2);
    // the original identity and payload, whatever the caller would draft now
    expect(log[1]?.body).toEqual(log[0]?.body);
    expect(id(1)).toBe(id(0));
  });

  it("only a discard releases the block, and the next message is a new request", async () => {
    const { controller, log } = await unknownOutcome({
      run: () => new Response("oops", { status: 503 }),
    });
    const first = (log[0]?.body as { client_request_id: string })
      .client_request_id;

    expect(controller.discardUnresolved()).toBe(true);
    expect(state(controller)).toMatchObject({
      unresolved: false,
      problem: null,
    });
    expect(controller.retryUnresolved()).toBe(false); // nothing left to resend
    expect(controller.submit({ message: "Hi", selection: MANUAL })).toBe(true);
    await until(() => log.length === 2);
    expect(
      (log[1]?.body as { client_request_id: string }).client_request_id,
    ).not.toBe(first);
  });

  it("stays blocked while the conversation is being read again, and after it was", async () => {
    const made = stubClient({
      run: () => new Response("oops", { status: 502 }),
    });
    const parts = controllerFor(made.client);
    let finishRead: () => void = () => undefined;
    parts.refetch.mockImplementation(
      () =>
        new Promise<void>((resolve) => {
          finishRead = resolve;
        }),
    );

    parts.controller.submit({ message: "Hi", selection: MANUAL });
    await until(() => state(parts.controller).unresolved);
    // the history read is still outstanding
    expect(state(parts.controller).settled).toBe(false);
    expect(
      parts.controller.submit({ message: "Other", selection: MANUAL }),
    ).toBe(false);

    finishRead();
    await until(() => state(parts.controller).settled);
    // reading the history never resolves it: it carries no request ID
    expect(state(parts.controller)).toMatchObject({
      unresolved: true,
      problem: { kind: "uncertain" },
    });
    expect(
      parts.controller.submit({ message: "Other", selection: MANUAL }),
    ).toBe(false);
    expect(made.counts.run).toBe(1);
  });

  it("keeps the request unresolved while another run is followed", async () => {
    let attempt = 0;
    const { client } = stubClient({
      run: () =>
        ++attempt === 1
          ? new Response("x", { status: 502 })
          : new Response("x", { status: 502 }),
      status: () =>
        json(
          statusView(
            "completed",
            { message: savedMessage("Someone's answer") },
            OTHER_RUN,
          ),
        ),
    });
    const { controller } = controllerFor(client);
    controller.submit({ message: "Hi", selection: MANUAL });
    await until(() => state(controller).unresolved);

    controller.recover(OTHER_RUN); // the history showed an active run
    await until(() => state(controller).phase === "completed");

    expect(state(controller).unresolved).toBe(true);
    expect(controller.submit({ message: "Next", selection: MANUAL })).toBe(
      false,
    );
    expect(controller.discardUnresolved()).toBe(true);
    expect(controller.submit({ message: "Next", selection: MANUAL })).toBe(
      true,
    );
  });

  it("clears the block only when a resend starts the run", async () => {
    let attempt = 0;
    const feed = new Feed();
    const { client } = stubClient({
      run: (request) => {
        attempt++;
        if (attempt === 1) return new Response("x", { status: 502 });
        if (attempt === 2) return refusal("quota_exceeded", 429);
        return feedRoute(feed)(request, attempt);
      },
    });
    const { controller } = controllerFor(client);
    controller.submit({ message: "Hi", selection: MANUAL });
    await until(() => state(controller).unresolved);

    controller.retryUnresolved();
    await until(() => state(controller).problem?.kind === "refused");
    expect(state(controller).unresolved).toBe(true); // a refusal of the resend settles nothing
    expect(controller.submit({ message: "Hi", selection: MANUAL })).toBe(false);

    expect(controller.retryUnresolved()).toBe(true);
    feed.send(["run.started"], ["run.completed", "ok"]);
    await until(() => state(controller).settled);
    expect(state(controller).unresolved).toBe(false); // confirmed admission
    expect(controller.submit({ message: "Next", selection: MANUAL })).toBe(
      true,
    );
  });

  it("follows the run an earlier attempt created (run_exists), starting no second one", async () => {
    let attempt = 0;
    const { client, counts } = stubClient({
      run: () => {
        attempt++;
        return attempt === 1
          ? new Response("gateway timeout", { status: 504 })
          : refusal("run_exists", 409, { run_id: RUN });
      },
      status: () =>
        json(
          statusView("completed", {
            message: savedMessage("The saved answer"),
          }),
        ),
    });
    const { controller } = controllerFor(client);
    const admitted = vi.fn();

    controller.submit({ message: "Hi", selection: MANUAL });
    await until(() => state(controller).problem !== null);
    expect(controller.retryUnresolved(admitted)).toBe(true);
    await until(
      () =>
        state(controller).settled && state(controller).phase === "completed",
    );

    expect(admitted).toHaveBeenCalledTimes(1);
    expect(state(controller)).toMatchObject({
      runId: RUN,
      text: "The saved answer",
      problem: null,
    });
    expect(counts.run).toBe(2); // the user's two explicit sends, nothing automatic
    expect(counts.status).toBe(1);
  });
});

describe("a stream that ends without a terminal event", () => {
  async function started() {
    const feed = new Feed();
    const status: Responder = vi.fn(() => json(statusView("streaming")));
    const made = stubClient({ run: feedRoute(feed), status });
    const parts = controllerFor(made.client);
    parts.controller.submit({ message: "Hi", selection: MANUAL });
    feed.send(["run.started"], ["message.delta", "Par"]);
    await until(() => state(parts.controller).text === "Par");
    return { feed, status, ...made, ...parts };
  }

  it("goes through disconnected to reconciling and ends with the saved result", async () => {
    const feed = new Feed();
    const { client, counts } = stubClient({
      run: feedRoute(feed),
      status: (_request, call) =>
        call < 3
          ? json(statusView("streaming"))
          : json(
              statusView("completed", { message: savedMessage("Saved text") }),
            ),
    });
    const { controller, phases } = controllerFor(client);
    controller.submit({ message: "Hi", selection: MANUAL });
    feed.send(["run.started"], ["message.delta", "Sav"]);
    await until(() => state(controller).text === "Sav");

    feed.end(); // no terminal event
    await until(() => state(controller).settled);

    expect(phases).toEqual([
      "idle",
      "connecting",
      "streaming",
      "disconnected",
      "reconciling",
      "completed",
    ]);
    expect(state(controller)).toMatchObject({
      phase: "completed",
      text: "Saved text",
    });
    expect(counts.status).toBe(3); // polling stopped at the terminal state
    expect(counts.run).toBe(1);
  });

  it("does the same when the connection breaks", async () => {
    const { feed, controller, phases, counts } = await started();
    expect(counts.run).toBe(1);
    feed.fail(new TypeError("network error"));
    await until(() => state(controller).phase === "reconciling");
    expect(phases).toContain("disconnected");
  });

  it("does the same for an invalid, a gapped and a foreign event, and never shows their text", async () => {
    const cases: [string, (feed: Feed) => void][] = [
      [
        "sequence gap",
        (feed) => {
          feed.sendAt(["message.delta", "GAP"], 9);
        },
      ],
      [
        "foreign run",
        (feed) => {
          feed.sendAt(["message.delta", "FOREIGN"], 3, OTHER_RUN);
        },
      ],
      [
        "invalid payload",
        (feed) => {
          feed.raw('event: message.delta\ndata: {"nope":1}\n\n');
        },
      ],
      [
        "not json",
        (feed) => {
          feed.raw("event: message.delta\ndata: <b>\n\n");
        },
      ],
      [
        "wrong event name",
        (feed) => {
          feed.raw(
            frame(["message.delta", "NAME"], 3).replace(
              "event: message.delta",
              "event: run.failed",
            ),
          );
        },
      ],
    ];
    for (const [label, corrupt] of cases) {
      const { feed, controller } = await started();
      corrupt(feed);
      await until(() => state(controller).phase === "reconciling");
      expect(state(controller).text, label).toBe("Par");
      expect(feed.cancelled, label).toHaveBeenCalled();
      controller.dispose();
    }
  });

  it("ignores duplicate and stale frames", async () => {
    const { feed, controller } = await started();
    feed.sendAt(["message.delta", "Par"], 2); // a duplicate of sequence 2
    feed.sendAt(["run.started"], 1); // stale
    feed.sendAt(["message.delta", "t"], 3);
    await until(() => state(controller).text === "Part");
    expect(state(controller).phase).toBe("streaming");
  });

  it("gives up after its bounded attempts and offers a manual refresh", async () => {
    const { feed, controller, counts } = await started();
    feed.end();
    await until(() => state(controller).stalled);
    expect(counts.status).toBe(DELAYS.length);
    expect(state(controller).phase).toBe("reconciling");

    await new Promise((resolve) => setTimeout(resolve, 30));
    expect(counts.status).toBe(DELAYS.length); // no polling beyond the bound

    controller.refresh();
    await until(() => counts.status === DELAYS.length * 2);
    await until(() => state(controller).stalled);
  });

  it("keeps reading after a temporary failure, and stops on a missing or forbidden run", async () => {
    const feed = new Feed();
    const answers = [
      () => new Response("down", { status: 503 }),
      () => refusal("quota_exceeded", 429),
      () => json(statusView("failed", { terminal_code: "provider_error" })),
    ];
    const { client, counts } = stubClient({
      run: feedRoute(feed),
      status: (_r, call) =>
        (answers[call - 1] ?? answers[2] ?? (() => new Response("")))(),
    });
    const { controller } = controllerFor(client, { delays: [0, 1, 1, 1, 1] });
    controller.submit({ message: "Hi", selection: MANUAL });
    feed.send(["run.started"]);
    await until(() => state(controller).runId === RUN);
    feed.end();
    await until(() => state(controller).phase === "failed");
    expect(counts.status).toBe(3);
    expect(state(controller).ending?.code).toBe("provider_error");

    for (const [response, problem] of [
      [new Response("gone", { status: 404 }), "run_missing"],
      [new Response("no", { status: 401 }), "sign_in"],
    ] as const) {
      const f = new Feed();
      const made = stubClient({
        run: feedRoute(f),
        status: () => response.clone(),
      });
      const parts = controllerFor(made.client);
      parts.controller.submit({ message: "Hi", selection: MANUAL });
      f.send(["run.started"]);
      await until(() => state(parts.controller).runId === RUN);
      f.end();
      await until(() => state(parts.controller).problem?.kind === problem);
      expect(made.counts.status).toBe(1);
    }
  });
});

describe("cancellation", () => {
  async function running() {
    const feed = new Feed();
    const made = stubClient({
      run: feedRoute(feed),
      cancel: () =>
        json({ run_id: RUN, status: "streaming", cancel_requested: true }, 202),
    });
    const parts = controllerFor(made.client);
    parts.controller.submit({ message: "Hi", selection: MANUAL });
    feed.send(["run.started"], ["message.delta", "Par"]);
    await until(() => state(parts.controller).text === "Par");
    return { feed, ...made, ...parts };
  }

  it("is not possible before the run is known", () => {
    const { client, counts } = stubClient({
      run: () => new Promise<Response>(() => undefined),
    });
    const { controller } = controllerFor(client);
    expect(controller.cancel()).toBe(false); // idle
    controller.submit({ message: "Hi", selection: MANUAL });
    expect(controller.cancel()).toBe(false); // connecting: no run ID yet
    expect(counts.cancel).toBe(0);
  });

  it("is requested once, stays pending while the stream continues, and the server's state decides", async () => {
    const { feed, controller, counts, phases } = await running();

    expect(controller.cancel()).toBe(true);
    expect(controller.cancel()).toBe(false);
    expect(controller.cancel()).toBe(false);
    await until(() => counts.cancel === 1);
    expect(state(controller)).toMatchObject({
      phase: "streaming",
      cancel: "pending",
    });

    // HTTP 202 did not end anything: the stream is still read
    feed.send(["message.delta", "tial"]);
    await until(() => state(controller).text === "Partial");

    feed.send(["run.cancelled", "Partial"]);
    await until(() => state(controller).settled);
    expect(state(controller)).toMatchObject({
      phase: "cancelled",
      cancel: "none",
      text: "Partial",
      ending: { code: "cancel_requested", incomplete: true, stopLost: false },
    });
    expect(phases.at(-1)).toBe("cancelled");
    expect(counts.cancel).toBe(1);
  });

  it("loses the race when the run completes first, and says so", async () => {
    const { feed, controller, counts } = await running();
    controller.cancel();
    await until(() => counts.cancel === 1);

    feed.send(["run.completed", "Whole answer"]);
    await until(() => state(controller).settled);

    expect(state(controller)).toMatchObject({
      phase: "completed",
      text: "Whole answer",
      cancel: "none",
      ending: { incomplete: false, stopLost: true },
    });
  });

  it("does not claim success when the request fails, and may be asked again", async () => {
    const feed = new Feed();
    let call = 0;
    const { client, counts } = stubClient({
      run: feedRoute(feed),
      cancel: () => {
        call++;
        return call === 1
          ? new Response("down", { status: 500 })
          : json(
              { run_id: RUN, status: "streaming", cancel_requested: true },
              202,
            );
      },
    });
    const { controller } = controllerFor(client);
    controller.submit({ message: "Hi", selection: MANUAL });
    feed.send(["run.started"]);
    await until(() => state(controller).runId === RUN);

    controller.cancel();
    await until(() => state(controller).cancel === "failed");
    expect(state(controller).phase).toBe("streaming");

    expect(controller.cancel()).toBe(true); // an explicit second attempt after a failure
    await until(() => counts.cancel === 2);
    expect(state(controller).cancel).toBe("pending");
  });

  it("works for a run that is followed through its status, which then decides", async () => {
    const feed = new Feed();
    let stopped = false;
    const { client } = stubClient({
      run: feedRoute(feed),
      cancel: () => {
        stopped = true;
        return json(
          { run_id: RUN, status: "streaming", cancel_requested: true },
          202,
        );
      },
      status: () =>
        stopped
          ? json(
              statusView("cancelled", {
                terminal_code: "cancel_requested",
                message: savedMessage("Part", "incomplete"),
              }),
            )
          : json(statusView("streaming")),
    });
    const { controller } = controllerFor(client, {
      delays: Array.from({ length: 80 }, () => 5),
    });
    controller.submit({ message: "Hi", selection: MANUAL });
    feed.send(["run.started"]);
    await until(() => state(controller).runId === RUN);
    feed.end();
    await until(() => state(controller).phase === "reconciling");

    expect(controller.cancel()).toBe(true);
    await until(() => state(controller).phase === "cancelled");
    expect(state(controller)).toMatchObject({
      text: "Part",
      cancel: "none",
      ending: { code: "cancel_requested", incomplete: true },
    });
  });
});

describe("the committed result is the record", () => {
  it("drops provisional text when the terminal event carries no message", async () => {
    const terminals: EventSpec[] = [
      ["run.cancelled", null],
      ["run.failed", null, "provider_error"],
    ];
    for (const terminal of terminals) {
      const feed = new Feed();
      const { client } = stubClient({ run: feedRoute(feed) });
      const { controller } = controllerFor(client);
      controller.submit({ message: "Hi", selection: MANUAL });
      feed.send(["run.started"], ["message.delta", "Provisional words"]);
      await until(() => state(controller).text === "Provisional words");

      feed.send(terminal);
      await until(() => state(controller).settled);

      expect(state(controller).text, terminal[0]).toBe("");
      expect(state(controller)).toMatchObject({
        phase: terminal[0] === "run.failed" ? "failed" : "cancelled",
        ending: { incomplete: true },
      });
    }
  });

  it("does the same when the status carries no message", async () => {
    for (const status of ["cancelled", "failed", "completed"]) {
      const feed = new Feed();
      const { client } = stubClient({
        run: feedRoute(feed),
        status: () => json(statusView(status, { message: null })),
      });
      const { controller } = controllerFor(client);
      controller.submit({ message: "Hi", selection: MANUAL });
      feed.send(["run.started"], ["message.delta", "Provisional words"]);
      await until(() => state(controller).text === "Provisional words");
      feed.end(); // the stream is lost; the committed status decides

      await until(() => state(controller).settled);
      expect(state(controller).text, status).toBe("");
      expect(state(controller).phase).toBe(status);
    }
  });
});

describe("a late answer to a stop request", () => {
  async function stopPending() {
    const feed = new Feed();
    let answer: (response: Response) => void = () => undefined;
    const made = stubClient({
      run: feedRoute(feed),
      cancel: () =>
        new Promise<Response>((resolve) => {
          answer = resolve;
        }),
    });
    const parts = controllerFor(made.client);
    parts.controller.submit({ message: "Hi", selection: MANUAL });
    feed.send(["run.started"], ["message.delta", "Par"]);
    await until(() => state(parts.controller).text === "Par");
    parts.controller.cancel();
    await until(() => made.counts.cancel === 1);
    return {
      feed,
      answer: (response: Response) => {
        answer(response);
      },
      ...made,
      ...parts,
    };
  }
  const settle = () => new Promise((resolve) => setTimeout(resolve, 20));

  it("cannot mark a completed run as failed to stop", async () => {
    const { feed, controller, answer } = await stopPending();
    feed.send(["run.completed", "Whole answer"]);
    await until(() => state(controller).settled);
    const before = state(controller);

    answer(new Response("down", { status: 500 }));
    await settle();

    expect(state(controller)).toEqual(before);
    expect(state(controller)).toMatchObject({ cancel: "none", problem: null });
  });

  it("changes nothing after a terminal state, whatever it answers", async () => {
    const answers: [string, () => Response][] = [
      ["not found", () => refusal("run_not_found", 404)],
      ["unauthorized", () => new Response("no", { status: 401 })],
      ["server error", () => new Response("down", { status: 503 })],
      [
        "accepted",
        () =>
          json(
            { run_id: RUN, status: "streaming", cancel_requested: true },
            202,
          ),
      ],
    ];
    for (const [label, response] of answers) {
      const { feed, controller, answer } = await stopPending();
      feed.send(["run.cancelled", "Part"]);
      await until(() => state(controller).settled);
      const before = state(controller);

      answer(response());
      await settle();

      expect(state(controller), label).toEqual(before);
      controller.dispose();
    }
  });

  it("changes nothing after the run ended through its status", async () => {
    const feed = new Feed();
    let answer: (response: Response) => void = () => undefined;
    const { client, counts } = stubClient({
      run: feedRoute(feed),
      cancel: () =>
        new Promise<Response>((resolve) => {
          answer = resolve;
        }),
      status: () =>
        json(statusView("completed", { message: savedMessage("Done") })),
    });
    const { controller } = controllerFor(client);
    controller.submit({ message: "Hi", selection: MANUAL });
    feed.send(["run.started"]);
    await until(() => state(controller).runId === RUN);
    controller.cancel();
    await until(() => counts.cancel === 1);
    feed.end();
    await until(() => state(controller).settled);
    const before = state(controller);

    answer(refusal("run_not_found", 404));
    await settle();
    expect(state(controller)).toEqual(before);
  });

  it("records that a run failed before the stop could take effect, keeping the failure", async () => {
    const { feed, controller } = await stopPending();

    feed.send(["run.failed", "Partial answer", "provider_timeout"]);
    await until(() => state(controller).settled);

    expect(state(controller)).toMatchObject({
      phase: "failed", // the server's state, never cancelled
      text: "Partial answer",
      cancel: "none",
      ending: { code: "provider_timeout", incomplete: true, stopLost: true },
    });
  });

  it("does so when the failure is read from the status", async () => {
    const feed = new Feed();
    let stopped = false;
    const { client } = stubClient({
      run: feedRoute(feed),
      cancel: () => {
        stopped = true;
        return json(
          { run_id: RUN, status: "streaming", cancel_requested: true },
          202,
        );
      },
      status: () =>
        stopped
          ? json(
              statusView("failed", {
                terminal_code: "incomplete_output",
                message: savedMessage("Cut off", "incomplete"),
              }),
            )
          : json(statusView("streaming")),
    });
    const { controller } = controllerFor(client, {
      delays: Array.from({ length: 80 }, () => 5),
    });
    controller.submit({ message: "Hi", selection: MANUAL });
    feed.send(["run.started"]);
    await until(() => state(controller).runId === RUN);
    feed.end();
    await until(() => state(controller).phase === "reconciling");
    controller.cancel();

    await until(() => state(controller).phase === "failed");
    expect(state(controller)).toMatchObject({
      text: "Cut off",
      ending: { code: "incomplete_output", stopLost: true },
    });
  });

  it("does not call it a lost stop when the stop request itself failed, or when it was honoured", async () => {
    const failedStop = await stopPending();
    failedStop.answer(new Response("down", { status: 500 }));
    await until(() => state(failedStop.controller).cancel === "failed");
    failedStop.feed.send(["run.failed", "Part", "provider_error"]);
    await until(() => state(failedStop.controller).settled);
    expect(state(failedStop.controller).ending?.stopLost).toBe(false);

    const honoured = await stopPending();
    honoured.feed.send(["run.cancelled", "Part"]);
    await until(() => state(honoured.controller).settled);
    expect(state(honoured.controller)).toMatchObject({
      phase: "cancelled",
      ending: { stopLost: false },
    });
  });

  it("still reports a failed stop while the run is active", async () => {
    const { controller, answer } = await stopPending();
    answer(new Response("down", { status: 500 }));
    await until(() => state(controller).cancel === "failed");
    expect(state(controller).phase).toBe("streaming");
  });
});

describe("reconciliation has a real deadline", () => {
  const MANY = Array.from({ length: 1000 }, () => 1);

  async function disconnected(
    status: Responder,
    deadline: number,
    delays: readonly number[] = MANY,
  ) {
    const feed = new Feed();
    const made = stubClient({ run: feedRoute(feed), status });
    const parts = controllerFor(made.client, { delays, deadline });
    parts.controller.submit({ message: "Hi", selection: MANUAL });
    feed.send(["run.started"]);
    await until(() => state(parts.controller).runId === RUN);
    feed.end();
    return { feed, ...made, ...parts };
  }

  it("ends a window by time even when every read is still running", async () => {
    const reads: AbortSignal[] = [];
    const { controller, counts } = await disconnected((request) => {
      reads.push(request.signal);
      return new Promise<Response>(() => undefined); // never answers, ignores its signal
    }, 40);
    await until(() => state(controller).stalled);

    expect(counts.status).toBe(1); // the first read never came back
    expect(reads[0]?.aborted).toBe(true); // and was abandoned at the deadline
    // a timeout says nothing about the run
    expect(state(controller)).toMatchObject({
      phase: "reconciling",
      runId: RUN,
      problem: null,
      cancel: "none",
      ending: null,
    });
  });

  it("stops polling that keeps answering 'still running' when the time is up", async () => {
    const { controller, counts } = await disconnected(
      () => json(statusView("streaming")),
      40,
    );
    await until(() => state(controller).stalled);
    const reads = counts.status;
    expect(reads).toBeGreaterThan(1);
    expect(reads).toBeLessThan(MANY.length);
    await new Promise((resolve) => setTimeout(resolve, 40));
    expect(counts.status).toBe(reads); // nothing continues after the deadline
  });

  it("opens a new bounded window on manual refresh, once, and it ends too", async () => {
    const { controller, counts } = await disconnected(
      () => new Promise<Response>(() => undefined),
      30,
    );
    await until(() => state(controller).stalled);

    controller.refresh();
    controller.refresh(); // a second click in the same moment starts nothing more
    expect(state(controller).stalled).toBe(false);
    await until(() => counts.status === 2);
    await until(() => state(controller).stalled);
    expect(counts.status).toBe(2);
  });

  it("lets a refresh find the result", async () => {
    let answered = false;
    const { controller } = await disconnected(() => {
      if (!answered) return new Promise<Response>(() => undefined);
      return json(
        statusView("completed", { message: savedMessage("Late but saved") }),
      );
    }, 30);
    await until(() => state(controller).stalled);

    answered = true;
    controller.refresh();
    await until(() => state(controller).phase === "completed");
    expect(state(controller)).toMatchObject({
      text: "Late but saved",
      stalled: false,
    });
  });

  it("ends the window, its timer and its read when disposed", async () => {
    const reads: AbortSignal[] = [];
    const { controller, counts } = await disconnected((request) => {
      reads.push(request.signal);
      return new Promise<Response>(() => undefined);
    }, 30);
    await until(() => counts.status === 1);

    controller.dispose();
    expect(reads[0]?.aborted).toBe(true);
    await new Promise((resolve) => setTimeout(resolve, 60)); // past the deadline
    expect(state(controller)).toMatchObject({ phase: "idle", stalled: false });
    expect(counts.status).toBe(1);
  });

  it("is not ended early by the deadline of an earlier window", async () => {
    const { controller, counts } = await disconnected(
      () => new Promise<Response>(() => undefined),
      40,
    );
    await until(() => state(controller).stalled);
    controller.refresh();
    await new Promise((resolve) => setTimeout(resolve, 15)); // less than a window
    expect(state(controller).stalled).toBe(false);
    expect(counts.status).toBe(2);
  });
});

describe("a resend that fails before the admission is known", () => {
  /** A request that was sent but whose answer was lost; the resend then fails. */
  async function unresolvedThen(
    resend: Responder,
    options: { tokenOk?: () => boolean } = {},
  ) {
    const log: Logged[] = [];
    let calls = 0;
    const client = createAuthenticatedApiClient({
      baseUrl: ORIGIN,
      getAccessToken: () =>
        options.tokenOk === undefined || options.tokenOk()
          ? Promise.resolve("token")
          : Promise.reject(new AccessTokenError(true)),
      fetch: async (request) => {
        log.push({
          method: request.method,
          path: new URL(request.url).pathname,
          body: JSON.parse(await request.clone().text()) as unknown,
          signal: request.signal,
        });
        calls++;
        return calls === 1
          ? new Response("gateway timeout", { status: 504 })
          : resend(request, calls);
      },
    });
    const parts = controllerFor(client);
    parts.controller.submit({ message: "Hi", selection: MANUAL });
    await until(() => state(parts.controller).unresolved);
    return { ...parts, log, calls: () => calls };
  }
  const idOf = (log: Logged[], n: number) =>
    (log[n]?.body as { client_request_id: string }).client_request_id;

  it("stays unresolved when no token can be obtained, and the same request can be sent later", async () => {
    let tokenOk = true;
    const feed = new Feed();
    const { controller, log, calls } = await unresolvedThen(
      (request) => feedRoute(feed)(request, 2),
      { tokenOk: () => tokenOk },
    );
    tokenOk = false;
    controller.retryUnresolved();
    await until(() => state(controller).problem?.kind === "sign_in");

    expect(calls()).toBe(1); // nothing was sent
    expect(state(controller)).toMatchObject({
      unresolved: true,
      phase: "idle",
    });
    expect(controller.submit({ message: "Other", selection: MANUAL })).toBe(
      false,
    );

    tokenOk = true;
    expect(controller.retryUnresolved()).toBe(true);
    await until(() => calls() === 2);
    expect(idOf(log, 1)).toBe(idOf(log, 0));
    expect(log[1]?.body).toEqual(log[0]?.body);
    feed.send(["run.started"], ["run.completed", "ok"]);
    await until(() => state(controller).settled);
    expect(state(controller).unresolved).toBe(false); // confirmed admission
  });

  it("stays unresolved after a bare 401 or 403, and keeps its identity", async () => {
    for (const status of [401, 403]) {
      let replies = 0;
      const { controller, log } = await unresolvedThen(() => {
        replies++;
        return replies < 3
          ? new Response("denied", { status })
          : refusal("run_exists", 409, { run_id: RUN });
      });
      controller.retryUnresolved();
      await until(
        () =>
          state(controller).problem !== null &&
          !isActivePhase(state(controller).phase),
      );
      expect(state(controller), String(status)).toMatchObject({
        unresolved: true,
        phase: "idle",
      });
      expect(state(controller).problem?.kind).toBe(
        status === 401 ? "sign_in" : "refused",
      );
      expect(controller.submit({ message: "Other", selection: MANUAL })).toBe(
        false,
      );

      controller.retryUnresolved(); // another bare refusal
      await until(
        () => log.length === 3 && !isActivePhase(state(controller).phase),
      );
      expect(state(controller).unresolved).toBe(true);
      expect(new Set([0, 1, 2].map((n) => idOf(log, n))).size).toBe(1);
      expect(log[2]?.body).toEqual(log[0]?.body);
      controller.dispose();
    }
  });

  it("stays unresolved when run_exists names no usable run", async () => {
    for (const extra of [{}, { run_id: "not-a-uuid" }, { run_id: null }]) {
      const { controller, log } = await unresolvedThen(() =>
        refusal("run_exists", 409, extra),
      );
      controller.retryUnresolved();
      await until(
        () => log.length === 2 && !isActivePhase(state(controller).phase),
      );
      await until(() => state(controller).settled);
      expect(state(controller)).toMatchObject({
        unresolved: true,
        problem: { kind: "uncertain" },
      });
      expect(controller.submit({ message: "Other", selection: MANUAL })).toBe(
        false,
      );
      expect(idOf(log, 1)).toBe(idOf(log, 0));
      controller.dispose();
    }
  });

  it("stays unresolved for a first run_exists that names no run", async () => {
    const { client, counts } = stubClient({
      run: () => refusal("run_exists", 409, {}),
    });
    const { controller } = controllerFor(client);
    controller.submit({ message: "Hi", selection: MANUAL });
    await until(() => state(controller).unresolved);
    expect(counts.status).toBe(0); // no run was guessed
    expect(controller.submit({ message: "Other", selection: MANUAL })).toBe(
      false,
    );
  });

  it("is not resolved by any structured refusal of the resend, whichever the server says", async () => {
    // Routing, model and provider refusals are decided before the request ID is
    // looked up under the owner's lock; the others answer this request, not the
    // earlier one, which may still be in flight. None proves non-admission.
    const refusals: [string, number][] = [
      ["conversation_not_found", 404],
      ["message_too_large", 413],
      ["invalid_request", 422],
      ["idempotency_key_reused", 422],
      ["model_not_enabled", 422],
      ["no_eligible_model", 422],
      ["context_exceeded", 422],
      ["run_in_progress", 409],
      ["run_limit_reached", 409],
      ["conversation_changed", 409],
      ["quota_exceeded", 429],
      ["budget_exceeded", 429],
      ["provider_not_configured", 503],
    ];
    for (const [code, status] of refusals) {
      const { controller, log } = await unresolvedThen(() =>
        refusal(code, status),
      );
      controller.retryUnresolved();
      await until(
        () => log.length === 2 && !isActivePhase(state(controller).phase),
      );
      expect(state(controller), code).toMatchObject({
        unresolved: true,
        phase: "idle",
        problem: { kind: "refused", code },
      });
      expect(
        controller.submit({ message: "Other", selection: MANUAL }),
        code,
      ).toBe(false);
      // identity and payload are unchanged, and a further resend is still possible
      expect(idOf(log, 1), code).toBe(idOf(log, 0));
      expect(log[1]?.body, code).toEqual(log[0]?.body);
      expect(controller.retryUnresolved(), code).toBe(true);
      await until(() => log.length === 3);
      expect(idOf(log, 2), code).toBe(idOf(log, 0));
      controller.dispose();
    }
  });

  it("is resolved by a confirmed admission through run_exists", async () => {
    const existing = await unresolvedThen(() =>
      refusal("run_exists", 409, { run_id: RUN }),
    );
    existing.controller.retryUnresolved();
    await until(() => state(existing.controller).phase === "reconciling");
    expect(state(existing.controller).unresolved).toBe(false);
  });

  it("is resolved by an explicit discard after failed resends", async () => {
    const { controller } = await unresolvedThen(
      () => new Response("denied", { status: 401 }),
    );
    controller.retryUnresolved();
    await until(() => state(controller).problem?.kind === "sign_in");
    expect(controller.discardUnresolved()).toBe(true);
    expect(state(controller)).toMatchObject({
      unresolved: false,
      problem: null,
    });
    expect(controller.submit({ message: "Other", selection: MANUAL })).toBe(
      true,
    );
  });
});

describe("status and cancel answers that cannot be believed", () => {
  it("keeps reading after malformed status bodies until a valid one arrives", async () => {
    const feed = new Feed();
    const bodies: unknown[] = [
      null,
      [],
      {},
      statusView("done"),
      statusView("streaming", { cancel_requested: "no" }),
      statusView("streaming", { id: OTHER_RUN }),
    ];
    const { client, counts } = stubClient({
      run: feedRoute(feed),
      status: (_r, call) =>
        call <= bodies.length
          ? json(bodies[call - 1])
          : json(
              statusView("completed", {
                message: savedMessage("Valid at last"),
              }),
            ),
    });
    const { controller } = controllerFor(client, {
      delays: [0, ...Array.from({ length: 30 }, () => 1)],
    });
    controller.submit({ message: "Hi", selection: MANUAL });
    feed.send(["run.started"]);
    await until(() => state(controller).runId === RUN);
    feed.end();

    await until(() => state(controller).phase === "completed");
    expect(counts.status).toBe(bodies.length + 1);
    expect(state(controller)).toMatchObject({
      text: "Valid at last",
      stalled: false,
      problem: null,
    });
  });

  it("reports a stalled reading, not an exception, when no body is ever valid", async () => {
    const feed = new Feed();
    const { client, counts } = stubClient({
      run: feedRoute(feed),
      status: () => json({ nonsense: true }),
    });
    const { controller } = controllerFor(client, { delays: [0, 1, 1] });
    controller.submit({ message: "Hi", selection: MANUAL });
    feed.send(["run.started"]);
    await until(() => state(controller).runId === RUN);
    feed.end();
    await until(() => state(controller).stalled);
    expect(counts.status).toBe(3);
    expect(state(controller)).toMatchObject({
      phase: "reconciling",
      ending: null,
      problem: null,
    });
  });

  it("does not take a malformed cancel answer for success", async () => {
    for (const body of [
      null,
      {},
      { run_id: OTHER_RUN, status: "streaming", cancel_requested: true },
      { run_id: RUN, status: "stopped", cancel_requested: true },
    ]) {
      const feed = new Feed();
      const { client } = stubClient({
        run: feedRoute(feed),
        cancel: () => json(body, 202),
      });
      const { controller } = controllerFor(client);
      controller.submit({ message: "Hi", selection: MANUAL });
      feed.send(["run.started"]);
      await until(() => state(controller).runId === RUN);
      controller.cancel();
      await until(() => state(controller).cancel === "failed");
      expect(state(controller).phase).toBe("streaming");
      controller.dispose();
    }
  });
});

describe("recovering a run found in saved data", () => {
  it("follows its status, with no replay, until it is terminal", async () => {
    const { client, counts } = stubClient({
      status: (_r, call) =>
        call < 2
          ? json(statusView("admitted"))
          : json(
              statusView("completed", { message: savedMessage("Recovered") }),
            ),
    });
    const { controller, phases, refetch } = controllerFor(client);

    controller.recover(RUN);
    expect(state(controller)).toMatchObject({
      phase: "reconciling",
      recovered: true,
      runId: RUN,
      text: "",
    });
    await until(() => state(controller).settled);

    expect(phases).toEqual(["idle", "reconciling", "completed"]);
    expect(state(controller).text).toBe("Recovered");
    expect(counts).toMatchObject({ run: 0, status: 2 });
    expect(refetch).toHaveBeenCalledTimes(1);
  });

  it("is ignored while something else is going on, and after the run ended", async () => {
    const { client, counts } = stubClient({
      status: () =>
        json(statusView("completed", { message: savedMessage("Done") })),
    });
    const { controller } = controllerFor(client);
    controller.recover(RUN);
    controller.recover(RUN);
    controller.recover(OTHER_RUN);
    await until(() => state(controller).settled);
    controller.recover(RUN); // not idle: the run is over
    await new Promise((resolve) => setTimeout(resolve, 10));
    expect(counts.status).toBe(1);
  });

  it("reports a run that no longer exists", async () => {
    const { client } = stubClient({
      status: () => new Response("", { status: 404 }),
    });
    const { controller } = controllerFor(client);
    controller.recover(RUN);
    await until(() => state(controller).problem !== null);
    expect(state(controller)).toMatchObject({
      phase: "idle",
      problem: { kind: "run_missing" },
    });
  });

  it("shows a stop request already made, from the server's own record", async () => {
    let released = false;
    const { client } = stubClient({
      status: () =>
        released
          ? json(statusView("cancelled", { terminal_code: "cancel_requested" }))
          : json(statusView("streaming", { cancel_requested: true })),
    });
    const { controller } = controllerFor(client, {
      delays: [0, ...Array.from({ length: 80 }, () => 5)],
    });
    controller.recover(RUN);
    await until(() => state(controller).cancel === "pending");
    released = true;
    await until(() => state(controller).phase === "cancelled");
    expect(state(controller).cancel).toBe("none");
  });
});

describe("ownership and cleanup", () => {
  it("ends the stream and changes nothing after disposal", async () => {
    const feed = new Feed();
    const { client, log } = stubClient({ run: feedRoute(feed) });
    const { controller, refetch } = controllerFor(client);
    controller.submit({ message: "Hi", selection: MANUAL });
    feed.send(["run.started"], ["message.delta", "Par"]);
    await until(() => state(controller).text === "Par");
    const before = state(controller);

    controller.dispose();
    expect(log[0]?.signal.aborted).toBe(true);
    try {
      feed.send(["message.delta", "late"], ["run.completed", "late"]);
    } catch {
      // the aborted body is already closed
    }
    await new Promise((resolve) => setTimeout(resolve, 10));

    expect(state(controller)).toEqual({
      ...before,
      phase: "idle",
      runId: null,
      message: null,
      text: "",
      modelKey: null,
      ending: null,
    });
    expect(refetch).not.toHaveBeenCalled();
    expect(controller.submit({ message: "Hi", selection: MANUAL })).toBe(false);
    expect(controller.cancel()).toBe(false);
  });

  it("stops reading the status when disposed", async () => {
    const { client, counts } = stubClient({
      status: () => json(statusView("streaming")),
    });
    const { controller } = controllerFor(client, {
      delays: [0, ...Array.from({ length: 80 }, () => 5)],
    });
    controller.recover(RUN);
    await until(() => counts.status >= 2);
    controller.dispose();
    const seen = counts.status;
    await new Promise((resolve) => setTimeout(resolve, 40));
    expect(counts.status).toBeLessThanOrEqual(seen + 1); // at most the read in flight
    expect(state(controller).phase).toBe("idle");
  });

  it("does not touch the cache when a late request answer arrives after disposal", async () => {
    let release: (response: Response) => void = () => undefined;
    const { client } = stubClient({
      run: () =>
        new Promise<Response>((resolve) => {
          release = resolve;
        }),
    });
    const { controller, refetch } = controllerFor(client);
    const admitted = vi.fn();
    controller.submit({
      message: "Hi",
      selection: MANUAL,
      onAdmitted: admitted,
    });
    controller.dispose();

    const late = new Feed();
    late.send(["run.started"], ["run.completed", "late"]);
    release(late.response);
    await new Promise((resolve) => setTimeout(resolve, 10));

    expect(refetch).not.toHaveBeenCalled();
    expect(admitted).not.toHaveBeenCalled();
    expect(state(controller).phase).toBe("idle");
  });

  it("can be attached again after a development remount and still works", async () => {
    const { client } = stubClient({
      status: () =>
        json(statusView("completed", { message: savedMessage("Again") })),
    });
    const { controller } = controllerFor(client);
    controller.recover(RUN);
    controller.dispose(); // the simulated unmount
    controller.attach(); // the simulated remount
    controller.recover(RUN);
    await until(() => state(controller).settled);
    expect(state(controller).text).toBe("Again");
  });

  it("ignores what an earlier submission settles after a newer one started", async () => {
    const feed1 = new Feed();
    const feed2 = new Feed();
    let call = 0;
    const { client } = stubClient({
      run: (request) => feedRoute(++call === 1 ? feed1 : feed2)(request, call),
    });
    const { controller, refetch } = controllerFor(client);
    let finishFirstRefetch: () => void = () => undefined;
    refetch.mockImplementationOnce(
      () =>
        new Promise<void>((resolve) => {
          finishFirstRefetch = resolve;
        }),
    );

    controller.submit({ message: "One", selection: MANUAL });
    feed1.send(["run.started"], ["run.completed", "First"]);
    await until(() => state(controller).phase === "completed");

    controller.submit({ message: "Two", selection: MANUAL });
    feed2.send(["run.started"]);
    await until(() => state(controller).phase === "streaming");
    finishFirstRefetch(); // the first run's read finishes late
    await new Promise((resolve) => setTimeout(resolve, 10));

    expect(state(controller)).toMatchObject({
      phase: "streaming",
      message: "Two",
      settled: false,
    });
  });
});

describe("useChatRun", () => {
  function wrapperFor(queryClient: QueryClient) {
    return function Wrapper({ children }: { children: ReactNode }) {
      return (
        <QueryClientProvider client={queryClient}>
          {children}
        </QueryClientProvider>
      );
    };
  }

  it("exposes the state, and ends the stream when it unmounts", async () => {
    const feed = new Feed();
    const { client, log } = stubClient({ run: feedRoute(feed) });
    const queryClient = new QueryClient();
    const { result, unmount } = renderHook(
      () => useChatRun(client, CONVERSATION, DELAYS),
      {
        wrapper: wrapperFor(queryClient),
      },
    );
    expect(result.current.state.phase).toBe("idle");

    act(() => {
      result.current.submit({ message: "Hi", selection: MANUAL });
    });
    expect(result.current.state.phase).toBe("connecting");
    feed.send(["run.started"], ["message.delta", "Hi!"]);
    await waitFor(() => {
      expect(result.current.state.text).toBe("Hi!");
    });

    unmount();
    expect(log[0]?.signal.aborted).toBe(true);
  });

  it("does not let a previous conversation or identity's run reach the next one", async () => {
    const feed = new Feed();
    const first = stubClient({ run: feedRoute(feed) });
    const second = stubClient({
      run: () => new Response("unused", { status: 500 }),
    });
    const queryClient = new QueryClient();
    const refetch = vi.spyOn(queryClient, "refetchQueries");
    const { result, rerender } = renderHook(
      ({ client, conversation }: { client: ApiClient; conversation: string }) =>
        useChatRun(client, conversation, DELAYS),
      {
        wrapper: wrapperFor(queryClient),
        initialProps: { client: first.client, conversation: CONVERSATION },
      },
    );
    act(() => {
      result.current.submit({ message: "Hi", selection: MANUAL });
    });
    feed.send(["run.started"], ["message.delta", "old"]);
    await waitFor(() => {
      expect(result.current.state.text).toBe("old");
    });

    // another identity's client opens another conversation
    rerender({ client: second.client, conversation: OTHER_CONVERSATION });
    expect(first.log[0]?.signal.aborted).toBe(true);
    expect(result.current.state.phase).toBe("idle");
    try {
      feed.send(["run.completed", "stale"]);
    } catch {
      // the aborted body is closed
    }
    await new Promise((resolve) => setTimeout(resolve, 15));

    expect(result.current.state).toMatchObject({
      phase: "idle",
      text: "",
      message: null,
    });
    expect(refetch).not.toHaveBeenCalled();
    expect(second.counts.run).toBe(0);
  });
});
