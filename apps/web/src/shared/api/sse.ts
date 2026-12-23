/**
 * Server-sent events for chat runs (Task 3.9.3; Architecture §6.3–6.4,
 * ADR-0009 D14): a small project-owned parser over a `ReadableStream`, and the
 * runtime validation of each event against the generated contract.
 *
 * Why not `EventSource`: the run is started with a `POST` that carries a body
 * and an `Authorization` header, which `EventSource` cannot send. No SSE client
 * dependency is used (D14).
 *
 * Layers:
 * 1. {@link SseParser} / {@link readSseFrames}: bytes to frames (`event`,
 *    `data`), following the WHATWG rules the server's frames use: streaming
 *    UTF-8 decoding (a multibyte character split across chunks is rebuilt), LF,
 *    CRLF or CR line ends, several frames per chunk, multi-line `data`, comment
 *    lines (heartbeats) ignored, and an unfinished frame at the end of the
 *    stream discarded (it was never dispatched).
 * 2. {@link parseRunEvent}: one frame to one typed event. The JSON is
 *    `unknown` until every property of the generated schema has been checked
 *    (no type assertions, no validation dependency). The contract's objects are
 *    closed (`additionalProperties: false`), so an unknown property is invalid.
 * 3. {@link RunEventGuard}: the order of a run's events. The first event is
 *    `run.started` with sequence 1; a duplicate or stale sequence of the same run
 *    is ignored; a gap, another run's event or an invalid event ends the stream
 *    with a {@link RunStreamError}; nothing is applied after a terminal event.
 *
 * Limits (all in UTF-16 code units, which never undercount bytes by more than a
 * factor of three). The server states no byte limit for its frames. The largest
 * is `run.completed`, which carries the whole final message; the model output
 * is capped by tokens (the development default is 4,096 tokens, and a model's
 * registry cap is never higher). These are client-specific ceilings, far above
 * that cap and far below anything that could exhaust memory: a frame, and so
 * the pending buffer, may hold 1 MiB; the provisional text of one run may hold
 * 1 MiB.
 *
 * Resources: {@link readSseFrames} and {@link readRunEvents} cancel the body and
 * release its reader on every exit (end of stream, error, a consumer that stops
 * early, an aborted request).
 */
import type { components } from "@aiel/api-contract";

type Schemas = components["schemas"];

/** Any event of a run stream (the generated `RunEventUnion`). */
export type RunEvent = Schemas["RunEventUnion"];
export type RunEventType = RunEvent["type"];
type RunDecision = Schemas["RunDecision"];
type FinalMessage = Schemas["FinalMessage"];
type FinalUsage = Schemas["FinalUsage"];

export interface SseLimits {
  /** Most characters one frame (and the unfinished input) may hold. */
  readonly maxFrameChars: number;
  /** Most characters of `message.delta` text one run may deliver. */
  readonly maxTextChars: number;
}

export const RUN_STREAM_LIMITS: SseLimits = {
  maxFrameChars: 1 << 20,
  maxTextChars: 1 << 20,
};

export type RunStreamErrorCode =
  | "frame_too_large"
  | "text_too_large"
  | "invalid_encoding"
  | "invalid_event"
  | "wrong_event_name"
  | "bad_start"
  | "foreign_run"
  | "sequence_gap";

/**
 * The stream broke the protocol. The message is fixed: nothing from the
 * stream's content is ever included.
 */
export class RunStreamError extends Error {
  override readonly name = "RunStreamError";
  readonly code: RunStreamErrorCode;

  constructor(code: RunStreamErrorCode) {
    super(`The run stream is not valid (${code})`);
    this.code = code;
  }
}

// --- frames ----------------------------------------------------------------------------

export interface SseFrame {
  readonly event: string;
  readonly data: string;
}

/** Incremental line and frame assembly over already decoded text. */
export class SseParser {
  readonly #limits: SseLimits;
  #buffer = "";
  #event = "";
  #data: string[] = [];
  #frameChars = 0;

  constructor(limits: SseLimits = RUN_STREAM_LIMITS) {
    this.#limits = limits;
  }

  /** Characters held that no frame has consumed yet (for the byte-level check). */
  get pendingChars(): number {
    return this.#buffer.length + this.#frameChars;
  }

  push(text: string): SseFrame[] {
    this.#buffer += text;
    const frames: SseFrame[] = [];
    const buffer = this.#buffer;
    let start = 0;
    for (let index = 0; index < buffer.length; index++) {
      const code = buffer.charCodeAt(index);
      if (code !== 10 && code !== 13) continue;
      // A CR at the very end may be the first half of a CRLF: wait for more.
      if (code === 13 && index + 1 === buffer.length) break;
      const line = buffer.slice(start, index);
      if (code === 13 && buffer.charCodeAt(index + 1) === 10) index++;
      start = index + 1;
      const frame = this.#line(line);
      if (frame !== null) frames.push(frame);
    }
    this.#buffer = buffer.slice(start);
    if (this.pendingChars > this.#limits.maxFrameChars) {
      throw new RunStreamError("frame_too_large");
    }
    return frames;
  }

  /**
   * The input ended. A final CR counts as a line end; an unfinished line or
   * frame is dropped, as the SSE rules say (it was never dispatched).
   */
  finish(): SseFrame[] {
    const frames: SseFrame[] = [];
    if (this.#buffer.endsWith("\r")) {
      const frame = this.#line(this.#buffer.slice(0, -1));
      if (frame !== null) frames.push(frame);
    }
    this.#buffer = "";
    this.#event = "";
    this.#data = [];
    this.#frameChars = 0;
    return frames;
  }

  #line(line: string): SseFrame | null {
    if (line === "") {
      if (this.#data.length === 0) {
        this.#event = "";
        this.#frameChars = 0;
        return null;
      }
      const frame = {
        event: this.#event === "" ? "message" : this.#event,
        data: this.#data.join("\n"),
      };
      this.#event = "";
      this.#data = [];
      this.#frameChars = 0;
      return frame;
    }
    if (line.startsWith(":")) return null; // a comment: the heartbeat
    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "event") {
      this.#event = value;
      this.#frameChars += field.length + value.length;
    } else if (field === "data") {
      this.#data.push(value);
      this.#frameChars += value.length + 1;
    }
    // `id`, `retry` and unknown fields are ignored: the server sends none and
    // there is no replay.
    if (this.#frameChars > this.#limits.maxFrameChars) {
      throw new RunStreamError("frame_too_large");
    }
    return null;
  }
}

/**
 * Read a response body as frames. Cancels the body and releases the reader on
 * every exit, including a consumer that stops early.
 */
export async function* readSseFrames(
  body: ReadableStream<Uint8Array>,
  limits: SseLimits = RUN_STREAM_LIMITS,
): AsyncGenerator<SseFrame, void> {
  const reader = body.getReader();
  const decoder = new TextDecoder("utf-8", { fatal: true });
  const parser = new SseParser(limits);
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      // Before decoding: a single huge chunk must not be materialized first.
      if (parser.pendingChars + value.byteLength > limits.maxFrameChars * 3) {
        throw new RunStreamError("frame_too_large");
      }
      let text: string;
      try {
        text = decoder.decode(value, { stream: true });
      } catch {
        throw new RunStreamError("invalid_encoding");
      }
      yield* parser.push(text);
    }
    let rest: string;
    try {
      rest = decoder.decode(); // fails on a character cut off at the end
    } catch {
      throw new RunStreamError("invalid_encoding");
    }
    yield* parser.push(rest);
    yield* parser.finish();
  } finally {
    reader.cancel().catch(() => undefined);
    reader.releaseLock();
  }
}

// --- events ----------------------------------------------------------------------------

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function hasExactKeys(
  value: Record<string, unknown>,
  keys: readonly string[],
): boolean {
  const own = Object.keys(value);
  return (
    own.length === keys.length && keys.every((k) => Object.hasOwn(value, k))
  );
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const TIMESTAMP =
  /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})$/;

function isUuid(value: unknown): value is string {
  return typeof value === "string" && UUID.test(value);
}

function isTimestamp(value: unknown): value is string {
  return (
    typeof value === "string" &&
    TIMESTAMP.test(value) &&
    !Number.isNaN(Date.parse(value))
  );
}

function isCount(value: unknown): value is number {
  return typeof value === "number" && Number.isInteger(value) && value >= 0;
}

function nullableString(value: unknown): value is string | null {
  return value === null || typeof value === "string";
}

function parseDecision(value: unknown): RunDecision | null {
  if (
    !isRecord(value) ||
    !hasExactKeys(value, ["mode", "requested_model_key", "policy", "reason"])
  ) {
    return null;
  }
  const { mode, requested_model_key, policy, reason } = value;
  if (
    (mode !== "manual" && mode !== "automatic") ||
    !nullableString(requested_model_key) ||
    !nullableString(policy) ||
    typeof reason !== "string"
  ) {
    return null;
  }
  return { mode, requested_model_key, policy, reason };
}

function parseFinalMessage(value: unknown): FinalMessage | null {
  if (
    !isRecord(value) ||
    !hasExactKeys(value, [
      "id",
      "role",
      "status",
      "position",
      "content",
      "created_at",
    ])
  ) {
    return null;
  }
  const { id, role, status, position, content, created_at } = value;
  if (
    !isUuid(id) ||
    role !== "assistant" ||
    (status !== "complete" && status !== "incomplete") ||
    !isCount(position) ||
    typeof content !== "string" ||
    !isTimestamp(created_at)
  ) {
    return null;
  }
  return { id, role, status, position, content, created_at };
}

function parseFinalUsage(value: unknown): FinalUsage | null {
  if (
    !isRecord(value) ||
    !hasExactKeys(value, [
      "input_tokens",
      "cached_input_tokens",
      "output_tokens",
      "reasoning_tokens",
    ])
  ) {
    return null;
  }
  const { input_tokens, cached_input_tokens, output_tokens, reasoning_tokens } =
    value;
  if (
    !isCount(input_tokens) ||
    !isCount(cached_input_tokens) ||
    !isCount(output_tokens) ||
    !isCount(reasoning_tokens)
  ) {
    return null;
  }
  return { input_tokens, cached_input_tokens, output_tokens, reasoning_tokens };
}

/** `null` is a valid value for a nullable property; `undefined` means invalid. */
function nullable<T>(
  value: unknown,
  parse: (value: unknown) => T | null,
): T | null | undefined {
  if (value === null) return null;
  return parse(value) ?? undefined;
}

function invalid(): never {
  throw new RunStreamError("invalid_event");
}

/**
 * One frame to one event, or a {@link RunStreamError}. The frame's `event` name
 * must equal the envelope's `type`.
 */
export function parseRunEvent(frame: SseFrame): RunEvent {
  let json: unknown;
  try {
    json = JSON.parse(frame.data);
  } catch {
    return invalid();
  }
  if (
    !isRecord(json) ||
    !hasExactKeys(json, ["run_id", "sequence", "timestamp", "type", "data"])
  ) {
    return invalid();
  }
  const { run_id, sequence, timestamp, type, data } = json;
  if (
    !isUuid(run_id) ||
    typeof sequence !== "number" ||
    !Number.isInteger(sequence) ||
    sequence < 1 ||
    !isTimestamp(timestamp) ||
    typeof type !== "string" ||
    !isRecord(data)
  ) {
    return invalid();
  }
  if (frame.event !== type) throw new RunStreamError("wrong_event_name");

  switch (type) {
    case "run.started": {
      if (!hasExactKeys(data, ["model_key", "decision"])) return invalid();
      const decision = parseDecision(data.decision);
      if (typeof data.model_key !== "string" || decision === null) {
        return invalid();
      }
      return {
        run_id,
        sequence,
        timestamp,
        type,
        data: { model_key: data.model_key, decision },
      };
    }
    case "message.delta": {
      if (!hasExactKeys(data, ["text"]) || typeof data.text !== "string") {
        return invalid();
      }
      return { run_id, sequence, timestamp, type, data: { text: data.text } };
    }
    case "usage.updated": {
      if (
        !hasExactKeys(data, ["input_tokens", "output_tokens", "provisional"]) ||
        !isCount(data.input_tokens) ||
        !isCount(data.output_tokens) ||
        data.provisional !== true
      ) {
        return invalid();
      }
      return {
        run_id,
        sequence,
        timestamp,
        type,
        data: {
          input_tokens: data.input_tokens,
          output_tokens: data.output_tokens,
          provisional: true,
        },
      };
    }
    case "run.completed": {
      if (!hasExactKeys(data, ["message", "usage"])) return invalid();
      const message = parseFinalMessage(data.message);
      const usage = nullable(data.usage, parseFinalUsage);
      if (message === null || usage === undefined) return invalid();
      return { run_id, sequence, timestamp, type, data: { message, usage } };
    }
    case "run.cancelled": {
      if (!hasExactKeys(data, ["code", "message"])) return invalid();
      const { code } = data;
      const message = nullable(data.message, parseFinalMessage);
      if (
        (code !== "cancel_requested" && code !== "client_disconnected") ||
        message === undefined
      ) {
        return invalid();
      }
      return { run_id, sequence, timestamp, type, data: { code, message } };
    }
    case "run.failed": {
      if (!hasExactKeys(data, ["code", "message"])) return invalid();
      const { code } = data;
      const message = nullable(data.message, parseFinalMessage);
      if (typeof code !== "string" || message === undefined) return invalid();
      return { run_id, sequence, timestamp, type, data: { code, message } };
    }
    default:
      return invalid();
  }
}

export function isTerminalEvent(
  event: RunEvent,
): event is Extract<
  RunEvent,
  { type: "run.completed" | "run.cancelled" | "run.failed" }
> {
  return (
    event.type === "run.completed" ||
    event.type === "run.cancelled" ||
    event.type === "run.failed"
  );
}

/** The order rules of one run's stream (see the module comment). */
export class RunEventGuard {
  readonly #maxText: number;
  #runId: string | null = null;
  #last = 0;
  #terminal = false;
  #textChars = 0;

  constructor(limits: SseLimits = RUN_STREAM_LIMITS) {
    this.#maxText = limits.maxTextChars;
  }

  /**
   * The event to apply, or `null` for one to ignore (a duplicate, a stale
   * sequence, anything after a terminal event). Throws {@link RunStreamError}
   * for an invalid event, a gap or another run's event.
   */
  accept(frame: SseFrame): RunEvent | null {
    if (this.#terminal) return null;
    const event = parseRunEvent(frame);
    if (this.#runId === null) {
      if (event.type !== "run.started" || event.sequence !== 1) {
        throw new RunStreamError("bad_start");
      }
      this.#runId = event.run_id;
    } else {
      if (event.run_id !== this.#runId) throw new RunStreamError("foreign_run");
      if (event.sequence <= this.#last) return null;
      if (event.sequence !== this.#last + 1) {
        throw new RunStreamError("sequence_gap");
      }
      if (event.type === "run.started")
        throw new RunStreamError("invalid_event");
    }
    if (event.type === "message.delta") {
      this.#textChars += event.data.text.length;
      if (this.#textChars > this.#maxText) {
        throw new RunStreamError("text_too_large");
      }
    }
    this.#last = event.sequence;
    if (isTerminalEvent(event)) this.#terminal = true;
    return event;
  }
}

/**
 * The validated events of one run's response body, in order. The generator ends
 * after the terminal event or when the body ends (a body that ends without a
 * terminal event is the caller's to reconcile). It throws
 * {@link RunStreamError} for a protocol violation, and whatever the transport
 * throws (an aborted or broken connection).
 */
export async function* readRunEvents(
  body: ReadableStream<Uint8Array>,
  limits: SseLimits = RUN_STREAM_LIMITS,
): AsyncGenerator<RunEvent, void> {
  const guard = new RunEventGuard(limits);
  for await (const frame of readSseFrames(body, limits)) {
    const event = guard.accept(frame);
    if (event === null) continue;
    yield event;
    if (isTerminalEvent(event)) return;
  }
}
