/**
 * Transport of chat runs (Task 3.9.3; ADR-0009 D14): start a run and read its
 * event stream, read a run's authoritative status, and request its
 * cancellation. All three use the typed client it is given, so private and demo
 * principals reuse their own authentication (`createAuthenticatedApiClient`) and
 * an `AbortSignal` ends the request; nothing here reads or stores a credential.
 *
 * Outcomes are values, not exceptions, so the caller must say what each means:
 * - an HTTP error status of the API (admission refused, or a failure);
 * - a failure of the transport (no response; or the request never left);
 * - a successful `text/event-stream` response, whose body is read by
 *   {@link readRunEvents}.
 *
 * The run is paid for, so nothing here ever repeats a `POST`: sending it again
 * is always the caller's decision, with the same `client_request_id` so that the
 * server's idempotency applies.
 *
 * Streaming is `parseAs: "stream"` of the installed openapi-fetch (0.17), which
 * returns the response body untouched for a success and parses an error body as
 * JSON (or text) as for any other call.
 */
import type { components } from "@aiel/api-contract";

import {
  AccessTokenError,
  UnexpectedDestinationError,
  type ApiClient,
} from "./client";
import { readRunEvents, type RunEvent } from "./sse";

type Schemas = components["schemas"];
export type RunCreateRequest = Schemas["RunCreateRequest"];
export type RunSelection = RunCreateRequest["selection"];
export type RunCancelView = Schemas["RunCancelView"];

/** The parts of the chat error envelope the interface uses. */
export interface ChatErrorInfo {
  readonly code: string;
  /** Present for `run_exists`: the run that already has this request ID. */
  readonly runId: string | null;
  readonly retryAfter: number | null;
}

export type SubmitResult =
  /** Admitted: the run's validated events (see {@link readRunEvents}). */
  | { kind: "stream"; events: AsyncGenerator<RunEvent, void> }
  /**
   * The API answered with an error status. If `definitive`, admission was
   * refused and nothing was created (a status below 500, or a chat error
   * envelope); otherwise whether the run exists is not known.
   */
  | {
      kind: "refused";
      status: number;
      definitive: boolean;
      error: ChatErrorInfo | null;
    }
  /** The request was not sent: no access token, or an unexpected destination. */
  | { kind: "not_sent"; interactionRequired: boolean }
  /** No usable answer (network failure, a success that is not an event stream). */
  | { kind: "unknown" }
  /** The caller's signal ended the request. */
  | { kind: "aborted" };

export type RunStatusResult =
  | { kind: "ok"; run: RunState }
  | { kind: "not_found" }
  | { kind: "unauthorized" }
  | { kind: "unavailable" }
  | { kind: "aborted" };

export type RunCancelResult =
  | { kind: "accepted"; view: RunCancelView }
  | { kind: "not_found" }
  | { kind: "unauthorized" }
  | { kind: "unavailable" }
  | { kind: "aborted" };

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** Read the chat error envelope from an unvalidated error body. */
export function parseChatError(
  body: unknown,
  response: Response,
): ChatErrorInfo | null {
  if (!isRecord(body) || !isRecord(body.error)) return null;
  const { code, run_id, retry_after } = body.error;
  if (typeof code !== "string") return null;
  const header = Number(response.headers.get("Retry-After"));
  const retryAfter =
    typeof retry_after === "number" && Number.isInteger(retry_after)
      ? retry_after
      : Number.isInteger(header) && header > 0
        ? header
        : null;
  return {
    code,
    runId: typeof run_id === "string" && UUID.test(run_id) ? run_id : null,
    retryAfter,
  };
}

/** Why a request that produced no response failed. */
function failureOf(
  error: unknown,
  signal: AbortSignal | undefined,
):
  | { kind: "aborted" }
  | { kind: "not_sent"; interactionRequired: boolean }
  | { kind: "unknown" } {
  if (signal?.aborted === true) return { kind: "aborted" };
  if (error instanceof AccessTokenError) {
    return { kind: "not_sent", interactionRequired: error.interactionRequired };
  }
  if (error instanceof UnexpectedDestinationError) {
    return { kind: "not_sent", interactionRequired: false };
  }
  return { kind: "unknown" };
}

/**
 * Start a run. Sends the request once; never retries.
 */
export async function submitRun(
  client: ApiClient,
  conversationId: string,
  request: RunCreateRequest,
  signal?: AbortSignal,
): Promise<SubmitResult> {
  let result;
  try {
    result = await client.POST("/api/v1/conversations/{conversation_id}/runs", {
      params: { path: { conversation_id: conversationId } },
      body: request,
      parseAs: "stream",
      ...(signal === undefined ? {} : { signal }),
    });
  } catch (error) {
    return failureOf(error, signal);
  }
  const { data, error, response } = result;
  if (!response.ok) {
    const info = parseChatError(error, response);
    return {
      kind: "refused",
      status: response.status,
      // Below 500 the API refused before creating anything. A chat error
      // envelope is only ever written for a deliberate refusal (even for a 503
      // such as `provider_not_configured`); a bare 5xx may be a failure after
      // the run was created.
      definitive: response.status < 500 || info !== null,
      error: info,
    };
  }
  const type = response.headers.get("Content-Type") ?? "";
  if (!type.toLowerCase().startsWith("text/event-stream") || !data) {
    // Admitted or not, this is no run stream: release it and report no outcome.
    data?.cancel().catch(() => undefined);
    return { kind: "unknown" };
  }
  return { kind: "stream", events: readRunEvents(data) };
}

/** What a reading of the run status is used for; every field is validated. */
export interface RunState {
  readonly id: string;
  readonly status:
    "admitted" | "streaming" | "completed" | "cancelled" | "failed";
  readonly cancelRequested: boolean;
  readonly terminalCode: string | null;
  /** The model of the run's decision, if the server recorded one. */
  readonly modelKey: string | null;
  /** The saved assistant message: final, or partial (`incomplete`). */
  readonly message: {
    readonly content: string;
    readonly status: "complete" | "incomplete";
  } | null;
}

function isStatus(value: unknown): value is RunState["status"] {
  return (
    value === "admitted" ||
    value === "streaming" ||
    value === "completed" ||
    value === "cancelled" ||
    value === "failed"
  );
}

/**
 * The run state the status endpoint returned, or `null` if the body is not a
 * valid description of run `runId` (not an object, a missing or mistyped field
 * that the interface relies on, an invalid status, or another run's ID). The
 * fields not used by the interface are not read.
 */
export function parseRunState(body: unknown, runId: string): RunState | null {
  if (!isRecord(body)) return null;
  const { id, status, cancel_requested, terminal_code, decision, message } =
    body;
  if (
    id !== runId ||
    !isStatus(status) ||
    typeof cancel_requested !== "boolean"
  ) {
    return null;
  }
  if (terminal_code !== null && typeof terminal_code !== "string") return null;
  let modelKey: string | null = null;
  if (decision !== null) {
    if (!isRecord(decision) || typeof decision.model_key !== "string")
      return null;
    modelKey = decision.model_key;
  }
  let saved: RunState["message"] = null;
  if (message !== null) {
    if (
      !isRecord(message) ||
      typeof message.content !== "string" ||
      (message.status !== "complete" && message.status !== "incomplete")
    ) {
      return null;
    }
    saved = { content: message.content, status: message.status };
  }
  return {
    id,
    status,
    cancelRequested: cancel_requested,
    terminalCode: terminal_code,
    modelKey,
    message: saved,
  };
}

/** The cancel response for run `runId`, or `null` if it is not a valid one. */
export function parseCancelView(
  body: unknown,
  runId: string,
): RunCancelView | null {
  if (!isRecord(body)) return null;
  const { run_id, status, cancel_requested } = body;
  if (
    run_id !== runId ||
    !isStatus(status) ||
    typeof cancel_requested !== "boolean"
  ) {
    return null;
  }
  return { run_id, status, cancel_requested };
}

/** The authoritative persisted state of a run. */
export async function getRunStatus(
  client: ApiClient,
  runId: string,
  signal?: AbortSignal,
): Promise<RunStatusResult> {
  let result;
  try {
    result = await client.GET("/api/v1/chat/runs/{run_id}", {
      params: { path: { run_id: runId } },
      ...(signal === undefined ? {} : { signal }),
    });
  } catch (error) {
    const failure = failureOf(error, signal);
    if (failure.kind === "aborted") return failure;
    return failure.kind === "not_sent"
      ? { kind: "unauthorized" }
      : { kind: "unavailable" };
  }
  const { data, response } = result;
  if (data !== undefined) {
    // A 2xx body is only believed once the fields the interface acts on have
    // been checked: anything else is treated as the status being unavailable.
    const run = parseRunState(data, runId);
    return run === null ? { kind: "unavailable" } : { kind: "ok", run };
  }
  if (response.status === 404) return { kind: "not_found" };
  if (response.status === 401) return { kind: "unauthorized" };
  return { kind: "unavailable" };
}

/**
 * Request the cancellation of a run (idempotent on the server). `accepted`
 * means the request was recorded (HTTP 202), not that the run stopped: the run
 * ends in whatever terminal state the server commits, which may even be
 * `completed`.
 */
export async function cancelRun(
  client: ApiClient,
  runId: string,
  signal?: AbortSignal,
): Promise<RunCancelResult> {
  let result;
  try {
    result = await client.POST("/api/v1/chat/runs/{run_id}/cancel", {
      params: { path: { run_id: runId } },
      ...(signal === undefined ? {} : { signal }),
    });
  } catch (error) {
    const failure = failureOf(error, signal);
    if (failure.kind === "aborted") return failure;
    return failure.kind === "not_sent"
      ? { kind: "unauthorized" }
      : { kind: "unavailable" };
  }
  const { data, response } = result;
  if (data !== undefined) {
    const view = parseCancelView(data, runId);
    return view === null ? { kind: "unavailable" } : { kind: "accepted", view };
  }
  if (response.status === 404) return { kind: "not_found" };
  if (response.status === 401) return { kind: "unauthorized" };
  return { kind: "unavailable" };
}
