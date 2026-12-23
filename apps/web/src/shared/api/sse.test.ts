import { describe, expect, it, vi } from "vitest";

import {
  parseRunEvent,
  readRunEvents,
  readSseFrames,
  RunEventGuard,
  RunStreamError,
  SseParser,
  type RunEvent,
  type SseFrame,
} from "./sse";

const RUN = "11111111-1111-4111-8111-111111111111";
const OTHER_RUN = "22222222-2222-4222-8222-222222222222";
const MESSAGE_ID = "33333333-3333-4333-8333-333333333333";
const NOW = "2026-12-23T10:00:00Z";
const encoder = new TextEncoder();

const message = (content = "Final text", status = "complete") => ({
  id: MESSAGE_ID,
  role: "assistant",
  status,
  position: 2,
  content,
  created_at: NOW,
});
const decision = {
  mode: "manual",
  requested_model_key: "openai:gpt-6-luna",
  policy: null,
  reason: "manual_selection",
};
const usage = {
  input_tokens: 10,
  cached_input_tokens: 0,
  output_tokens: 20,
  reasoning_tokens: 0,
};

const DATA: Record<string, unknown> = {
  "run.started": { model_key: "openai:gpt-6-luna", decision },
  "message.delta": { text: "Hello" },
  "usage.updated": { input_tokens: 1, output_tokens: 2, provisional: true },
  "run.completed": { message: message(), usage },
  "run.cancelled": {
    code: "cancel_requested",
    message: message("Part", "incomplete"),
  },
  "run.failed": { code: "provider_error", message: null },
};

function envelope(
  type: string,
  sequence: number,
  data: unknown = DATA[type],
  runId = RUN,
) {
  return { run_id: runId, sequence, timestamp: NOW, type, data };
}

function frame(type: string, sequence: number, data?: unknown, runId = RUN) {
  return `event: ${type}\ndata: ${JSON.stringify(envelope(type, sequence, data, runId))}\n\n`;
}

function bodyOf(...chunks: (string | Uint8Array)[]) {
  return new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) {
        controller.enqueue(
          typeof chunk === "string" ? encoder.encode(chunk) : chunk,
        );
      }
      controller.close();
    },
  });
}

/** A stream the test feeds by hand, to look at what has arrived so far. */
function controlled() {
  let controller!: ReadableStreamDefaultController<Uint8Array>;
  const cancel = vi.fn();
  const body = new ReadableStream<Uint8Array>({
    start(c) {
      controller = c;
    },
    cancel,
  });
  return {
    body,
    cancel,
    push: (text: string) => {
      controller.enqueue(encoder.encode(text));
    },
    close: () => {
      controller.close();
    },
  };
}

async function collect<T>(source: AsyncIterable<T>): Promise<T[]> {
  const items: T[] = [];
  for await (const item of source) items.push(item);
  return items;
}

const frames = (source: ReadableStream<Uint8Array>) =>
  collect(readSseFrames(source));
const events = (source: ReadableStream<Uint8Array>) =>
  collect(readRunEvents(source));

async function codeOf(work: Promise<unknown>): Promise<string> {
  try {
    await work;
  } catch (error) {
    if (error instanceof RunStreamError) return error.code;
    throw error;
  }
  return "no error";
}

describe("SSE frames", () => {
  it("reads LF, CRLF and CR line ends", async () => {
    for (const eol of ["\n", "\r\n", "\r"]) {
      const text = `event: a${eol}data: one${eol}${eol}event: b${eol}data: two${eol}${eol}`;
      expect(await frames(bodyOf(text))).toEqual([
        { event: "a", data: "one" },
        { event: "b", data: "two" },
      ]);
    }
  });

  it("gives the same frames wherever the chunks are cut, even inside a CRLF", async () => {
    const text =
      "event: a\r\ndata: one\r\n\r\n: heartbeat\r\nevent: b\r\ndata: two\r\n\r\n";
    const bytes = encoder.encode(text);
    const expected = [
      { event: "a", data: "one" },
      { event: "b", data: "two" },
    ];
    for (let cut = 0; cut <= bytes.length; cut++) {
      expect(
        await frames(bodyOf(bytes.slice(0, cut), bytes.slice(cut))),
      ).toEqual(expected);
    }
    // one byte at a time
    expect(
      await frames(bodyOf(...Array.from(bytes, (b) => new Uint8Array([b])))),
    ).toEqual(expected);
  });

  it("rebuilds multibyte characters split across chunks", async () => {
    const bytes = encoder.encode('event: m\ndata: {"t":"héllo 🙂 日本"}\n\n');
    const expected = [{ event: "m", data: '{"t":"héllo 🙂 日本"}' }];
    for (let cut = 0; cut <= bytes.length; cut++) {
      expect(
        await frames(bodyOf(bytes.slice(0, cut), bytes.slice(cut))),
      ).toEqual(expected);
    }
  });

  it("reads several frames in one chunk and joins multi-line data", async () => {
    expect(
      await frames(
        bodyOf(
          "event: a\ndata: x\ndata: y\ndata:\ndata: z\n\nevent: b\ndata:no space\n\n",
        ),
      ),
    ).toEqual([
      { event: "a", data: "x\ny\n\nz" },
      { event: "b", data: "no space" },
    ]);
  });

  it("ignores comment heartbeats, other fields and frames without data", async () => {
    expect(
      await frames(
        bodyOf(
          ": keep-alive\n\nid: 7\nretry: 1000\nevent: orphan\n\n: again\nevent: a\ndata: 1\n\n",
        ),
      ),
    ).toEqual([{ event: "a", data: "1" }]);
  });

  it("names an unnamed event `message`", async () => {
    expect(await frames(bodyOf("data: 1\n\n"))).toEqual([
      { event: "message", data: "1" },
    ]);
  });

  it("discards a frame that was not finished when the stream ended", async () => {
    expect(
      await frames(bodyOf("event: a\ndata: 1\n\nevent: b\ndata: 2")),
    ).toEqual([{ event: "a", data: "1" }]);
    expect(await frames(bodyOf("event: a\ndata: 1\n"))).toEqual([]);
  });

  it("treats a final CR as a line end", async () => {
    expect(await frames(bodyOf("event: a\rdata: 1\r\r"))).toEqual([
      { event: "a", data: "1" },
    ]);
  });

  it("drops a byte order mark at the start", async () => {
    expect(await frames(bodyOf("\uFEFFevent: a\ndata: 1\n\n"))).toEqual([
      { event: "a", data: "1" },
    ]);
  });

  it("refuses bytes that are not UTF-8, also a character cut off at the end", async () => {
    expect(
      await codeOf(
        frames(
          bodyOf(
            new Uint8Array([0x64, 0x61, 0x74, 0x61, 0x3a, 0xff, 0x0a, 0x0a]),
          ),
        ),
      ),
    ).toBe("invalid_encoding");
    const cut = encoder.encode("data: é\n\n").slice(0, 7); // ends inside é
    expect(await codeOf(frames(bodyOf(cut)))).toBe("invalid_encoding");
  });

  it("bounds a frame, the unfinished input and one huge chunk", async () => {
    const limits = { maxFrameChars: 64, maxTextChars: 64 };
    const parser = new SseParser(limits);
    expect(() => parser.push(`data: ${"x".repeat(100)}`)).toThrow(
      RunStreamError,
    );
    // many short lines of one frame
    const lines = new SseParser(limits);
    expect(() => lines.push("data: 0123456789\n".repeat(10))).toThrow(
      RunStreamError,
    );
    // a flood of comments never accumulates
    const comments = new SseParser(limits);
    expect(() => comments.push(": c\n".repeat(1000))).not.toThrow();
    // a chunk larger than the limit is refused before it is decoded
    const big = new Uint8Array(1000).fill(0x78);
    await expect(
      collect(readSseFrames(bodyOf(big), limits)),
    ).rejects.toMatchObject({ code: "frame_too_large" });
  });

  it("releases the body when the consumer stops early, when it fails and at the end", async () => {
    const early = controlled();
    const reader = readSseFrames(early.body);
    early.push("event: a\ndata: 1\n\n");
    expect((await reader.next()).value).toEqual({ event: "a", data: "1" });
    await reader.return();
    expect(early.cancel).toHaveBeenCalledTimes(1);
    expect(early.body.locked).toBe(false);

    const failing = controlled();
    failing.push("data: \u0000\n\n");
    failing.push("\n");
    const broken = new ReadableStream<Uint8Array>({
      pull(controller) {
        controller.error(new TypeError("network error"));
      },
      cancel: failing.cancel,
    });
    await expect(frames(broken)).rejects.toThrow("network error");
    expect(broken.locked).toBe(false);

    const done = bodyOf("event: a\ndata: 1\n\n");
    await frames(done);
    expect(done.locked).toBe(false);
  });
});

describe("run events: each variant is validated", () => {
  const ok = (type: string, data?: unknown) =>
    parseRunEvent({
      event: type,
      data: JSON.stringify(envelope(type, 1, data)),
    });
  const bad = (type: string, data: unknown, name = type) =>
    parseRunEvent({
      event: name,
      data: JSON.stringify(envelope(type, 1, data)),
    });

  it("accepts all six variants and returns them typed", () => {
    for (const type of Object.keys(DATA)) {
      const event = ok(type);
      expect(event.type).toBe(type);
      expect(event.run_id).toBe(RUN);
    }
    const completed = ok("run.completed");
    if (completed.type === "run.completed") {
      expect(completed.data.message.content).toBe("Final text");
      expect(completed.data.usage?.output_tokens).toBe(20);
    }
    expect(ok("run.completed", { message: message(), usage: null }).type).toBe(
      "run.completed",
    );
    expect(
      ok("run.cancelled", { code: "client_disconnected", message: null }).type,
    ).toBe("run.cancelled");
  });

  it("rejects invalid nested payloads of every variant", () => {
    const cases: [string, unknown][] = [
      ["run.started", { model_key: 7, decision }],
      ["run.started", { model_key: "m" }],
      [
        "run.started",
        { model_key: "m", decision: { ...decision, mode: "other" } },
      ],
      [
        "run.started",
        { model_key: "m", decision: { ...decision, reason: null } },
      ],
      ["run.started", { model_key: "m", decision: { ...decision, extra: 1 } }],
      ["run.started", { model_key: "m", decision, extra: 1 }],
      ["message.delta", {}],
      ["message.delta", { text: 5 }],
      ["message.delta", { text: "a", extra: true }],
      [
        "usage.updated",
        { input_tokens: 1, output_tokens: 2, provisional: false },
      ],
      [
        "usage.updated",
        { input_tokens: -1, output_tokens: 2, provisional: true },
      ],
      [
        "usage.updated",
        { input_tokens: 1.5, output_tokens: 2, provisional: true },
      ],
      ["usage.updated", { input_tokens: 1, provisional: true }],
      ["run.completed", { message: { ...message(), role: "user" }, usage }],
      [
        "run.completed",
        { message: { ...message(), status: "pending" }, usage },
      ],
      ["run.completed", { message: { ...message(), id: "not-a-uuid" }, usage }],
      [
        "run.completed",
        { message: { ...message(), created_at: "yesterday" }, usage },
      ],
      ["run.completed", { message: { ...message(), position: "2" }, usage }],
      ["run.completed", { message: { ...message(), content: 5 }, usage }],
      ["run.completed", { message: null, usage }],
      ["run.completed", { message: message() }],
      [
        "run.completed",
        { message: message(), usage: { ...usage, input_tokens: "1" } },
      ],
      ["run.completed", { message: message(), usage: { input_tokens: 1 } }],
      ["run.cancelled", { code: "other", message: null }],
      ["run.cancelled", { code: "cancel_requested" }],
      [
        "run.cancelled",
        { code: "cancel_requested", message: { content: "x" } },
      ],
      ["run.failed", { code: 5, message: null }],
      ["run.failed", { code: "x" }],
      ["run.failed", { code: "x", message: "partial" }],
    ];
    for (const [type, data] of cases) {
      expect(() => bad(type, data), JSON.stringify([type, data])).toThrow(
        RunStreamError,
      );
    }
  });

  it("rejects an invalid envelope", () => {
    const base = envelope("message.delta", 1);
    const variants: unknown[] = [
      { ...base, sequence: 0 },
      { ...base, sequence: 1.5 },
      { ...base, sequence: "1" },
      { ...base, run_id: "run-1" },
      { ...base, timestamp: "now" },
      { ...base, timestamp: "2026-13-45T99:99:99Z" },
      { ...base, type: "message.other" },
      { ...base, type: 7 },
      { ...base, data: "text" },
      { ...base, data: [] },
      { ...base, extra: true },
      { run_id: RUN, sequence: 1, timestamp: NOW, type: "message.delta" },
      [],
      "text",
      null,
    ];
    for (const value of variants) {
      expect(() =>
        parseRunEvent({ event: "message.delta", data: JSON.stringify(value) }),
      ).toThrow(RunStreamError);
    }
    expect(() =>
      parseRunEvent({ event: "message.delta", data: "{not json" }),
    ).toThrow(RunStreamError);
    expect(() => parseRunEvent({ event: "message.delta", data: "" })).toThrow(
      RunStreamError,
    );
  });

  it("requires the frame's event name to equal the envelope's type", () => {
    expect(() =>
      bad("message.delta", DATA["message.delta"], "run.started"),
    ).toThrow(expect.objectContaining({ code: "wrong_event_name" }));
    expect(() =>
      bad("message.delta", DATA["message.delta"], "message"),
    ).toThrow(RunStreamError);
  });

  it("does not read inherited or prototype keys", () => {
    const data =
      '{"run_id":"' +
      RUN +
      '","sequence":1,"timestamp":"' +
      NOW +
      '","type":"message.delta","data":{"__proto__":{"text":"x"}}}';
    expect(() => parseRunEvent({ event: "message.delta", data })).toThrow(
      RunStreamError,
    );
  });
});

describe("run events: order", () => {
  const accept = (
    guard: RunEventGuard,
    type: string,
    sequence: number,
    data?: unknown,
    run = RUN,
  ) =>
    guard.accept({
      event: type,
      data: JSON.stringify(envelope(type, sequence, data, run)),
    });

  it("starts with run.started, sequence 1, and applies each sequence once", () => {
    const guard = new RunEventGuard();
    expect(accept(guard, "run.started", 1)?.sequence).toBe(1);
    expect(accept(guard, "message.delta", 2, { text: "a" })?.sequence).toBe(2);
    // a duplicate and a stale sequence are ignored
    expect(accept(guard, "message.delta", 2, { text: "again" })).toBeNull();
    expect(accept(guard, "run.started", 1)).toBeNull();
    expect(accept(guard, "message.delta", 3, { text: "b" })?.sequence).toBe(3);
    expect(accept(guard, "message.delta", 2, { text: "late" })).toBeNull();
  });

  it("refuses a wrong start", () => {
    for (const [type, sequence] of [
      ["message.delta", 1],
      ["run.started", 2],
      ["run.completed", 1],
    ] as const) {
      expect(() => accept(new RunEventGuard(), type, sequence)).toThrow(
        expect.objectContaining({ code: "bad_start" }),
      );
    }
  });

  it("refuses a gap, another run's event and a second start", () => {
    const guard = new RunEventGuard();
    accept(guard, "run.started", 1);
    expect(() => accept(guard, "message.delta", 3, { text: "x" })).toThrow(
      expect.objectContaining({ code: "sequence_gap" }),
    );
    expect(() =>
      accept(guard, "message.delta", 2, { text: "x" }, OTHER_RUN),
    ).toThrow(expect.objectContaining({ code: "foreign_run" }));
    // even a stale event of another run is refused, not ignored
    expect(() =>
      accept(guard, "message.delta", 1, { text: "x" }, OTHER_RUN),
    ).toThrow(expect.objectContaining({ code: "foreign_run" }));
    expect(() => accept(guard, "run.started", 2)).toThrow(RunStreamError);
  });

  it("applies nothing after a terminal event", () => {
    for (const terminal of ["run.completed", "run.cancelled", "run.failed"]) {
      const guard = new RunEventGuard();
      accept(guard, "run.started", 1);
      expect(accept(guard, terminal, 2)?.type).toBe(terminal);
      expect(accept(guard, "message.delta", 3, { text: "late" })).toBeNull();
      expect(accept(guard, "run.failed", 3)).toBeNull();
      // not even an invalid one
      expect(guard.accept({ event: "x", data: "garbage" })).toBeNull();
    }
  });

  it("bounds the provisional text of a run", () => {
    const guard = new RunEventGuard({ maxFrameChars: 100, maxTextChars: 10 });
    accept(guard, "run.started", 1);
    accept(guard, "message.delta", 2, { text: "123456" });
    expect(() => accept(guard, "message.delta", 3, { text: "78901" })).toThrow(
      expect.objectContaining({ code: "text_too_large" }),
    );
  });
});

describe("a run's response body", () => {
  it("yields events before the stream is complete and ends after the terminal event", async () => {
    const source = controlled();
    const reader = readRunEvents(source.body);
    const seen: RunEvent[] = [];

    source.push(frame("run.started", 1));
    seen.push((await reader.next()).value as RunEvent);
    source.push(frame("message.delta", 2, { text: "Hel" }).slice(0, 25)); // half a frame
    source.push(frame("message.delta", 2, { text: "Hel" }).slice(25));
    seen.push((await reader.next()).value as RunEvent);
    // the stream is still open: the text arrived before completion
    expect(seen.map((e) => e.type)).toEqual(["run.started", "message.delta"]);
    expect(source.cancel).not.toHaveBeenCalled();

    source.push(`: heartbeat\n\n${frame("message.delta", 3, { text: "lo" })}`);
    source.push(
      frame("run.completed", 4) + frame("message.delta", 5, { text: "never" }),
    );
    expect((await reader.next()).value).toMatchObject({
      type: "message.delta",
    });
    expect((await reader.next()).value).toMatchObject({
      type: "run.completed",
    });
    expect((await reader.next()).done).toBe(true);
    expect(source.cancel).toHaveBeenCalledTimes(1); // released after the terminal event
  });

  it("ends without error when the body ends without a terminal event", async () => {
    const list = await events(
      bodyOf(
        frame("run.started", 1),
        frame("message.delta", 2, { text: "a" }),
        "event: message.delta\ndata: {",
      ),
    );
    expect(list.map((e) => e.type)).toEqual(["run.started", "message.delta"]);
    expect(await events(bodyOf())).toEqual([]);
  });

  it("stops with an error at the first invalid event and releases the body", async () => {
    const source = controlled();
    source.push(
      frame("run.started", 1) + frame("message.delta", 3, { text: "gap" }),
    );
    const seen: string[] = [];
    await expect(
      (async () => {
        for await (const event of readRunEvents(source.body))
          seen.push(event.type);
      })(),
    ).rejects.toMatchObject({ code: "sequence_gap" });
    expect(seen).toEqual(["run.started"]);
    expect(source.cancel).toHaveBeenCalledTimes(1);
  });

  it("ignores duplicate frames delivered twice", async () => {
    const first = frame("run.started", 1);
    const delta = frame("message.delta", 2, { text: "a" });
    const list = await events(
      bodyOf(first, first, delta, delta, frame("run.completed", 3)),
    );
    expect(list.map((e) => e.sequence)).toEqual([1, 2, 3]);
  });
});

describe("frames are plain data", () => {
  it("never carry anything but event and data", async () => {
    const [first] = await frames(
      bodyOf("event: a\ndata: 1\nid: 5\nretry: 9\n\n"),
    );
    const parsed: SseFrame | undefined = first;
    expect(Object.keys(parsed ?? {})).toEqual(["event", "data"]);
  });
});
