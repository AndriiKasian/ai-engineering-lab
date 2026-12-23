import { useQueryClient, type QueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useSyncExternalStore } from "react";

import {
  cancelRun,
  getRunStatus,
  submitRun,
  type ApiClient,
  type ChatErrorInfo,
  type RunEvent,
  type RunSelection,
  type RunState,
} from "@/shared/api";

import { workspaceKeys } from "./queries";
import { usageOfCompleted, type RunUsage } from "./usage";
import type { Choice } from "./selection";

/**
 * The lifecycle of one chat run in the Workspace (Task 3.9.3; Architecture §5.3
 * and §6.4, ADR-0009 D14).
 *
 * States (Architecture §5.3):
 *
 *     idle → connecting → streaming → completed | cancelled | failed
 *     connecting | streaming → disconnected → reconciling
 *
 * `disconnected` is a stream that ended without a terminal event (the
 * connection broke, or the stream was not valid); `reconciling` is the bounded
 * reading of the run's authoritative status. A run found in saved data when the
 * conversation is opened is also `reconciling`: there is no replay, so only its
 * state and final result can be shown.
 *
 * Rules the controller keeps:
 * - the server is the authority: deltas are provisional text; a terminal event or
 *   the run status replaces them with the committed message, and the saved
 *   conversation is read again before the provisional content is dropped;
 * - the paid `POST` is sent once. Nothing repeats it. A resend of the same
 *   message and selection after an unknown outcome is the user's act and reuses
 *   the same `client_request_id`, so the server's idempotency answers instead of
 *   running twice;
 * - when the outcome of an admission is unknown (no usable answer, or a stream
 *   that ended before `run.started`) the run is never guessed: the conversation
 *   is read again and the uncertainty is shown;
 * - cancellation is a request. It is pending until the server's final state
 *   arrives, and the run may still complete;
 * - everything the controller started (the stream, status reads, timers) is
 *   owned: it ends when the controller is disposed (the conversation is left,
 *   the component unmounts, the identity changes), and a late callback of an
 *   older submission or a disposed controller changes nothing.
 */

export type RunPhase =
  | "idle"
  | "connecting"
  | "streaming"
  | "completed"
  | "cancelled"
  | "failed"
  | "disconnected"
  | "reconciling";

/** A run is in flight: sending another message is not possible. */
export function isActivePhase(phase: RunPhase): boolean {
  return (
    phase === "connecting" ||
    phase === "streaming" ||
    phase === "disconnected" ||
    phase === "reconciling"
  );
}

export type Problem =
  /** The API refused the submission; nothing was created. */
  | {
      kind: "refused";
      status: number;
      code: string | null;
      retryAfter: number | null;
    }
  /** The request was not sent because no access token was available. */
  | { kind: "not_sent" }
  /** The credential was rejected or a new sign-in is needed. */
  | { kind: "sign_in" }
  /** Whether the message reached the server is not known. */
  | { kind: "uncertain" }
  /** The run to follow does not exist for this user. */
  | { kind: "run_missing" }
  /** The saved conversation could not be read again. */
  | { kind: "refresh_failed" };

export interface RunEnding {
  /** The server's code (a cancellation or failure reason), if it gave one. */
  readonly code: string | null;
  /** The text is a partial answer (the run did not complete). */
  readonly incomplete: boolean;
  /** A stop was requested, and the run ended without honouring it. */
  readonly stopLost: boolean;
}

export interface ChatRunState {
  readonly phase: RunPhase;
  readonly runId: string | null;
  /** The user's message of this submission, until the saved history has it. */
  readonly message: string | null;
  /** Provisional answer text, replaced by the committed text at the end. */
  readonly text: string;
  /** The model that actually runs, once known. */
  readonly modelKey: string | null;
  readonly cancel: "none" | "pending" | "failed";
  readonly ending: RunEnding | null;
  readonly problem: Problem | null;
  /** The saved conversation was read again after the run ended. */
  readonly settled: boolean;
  /** Reading the status ran out its bounded attempts; `refresh` starts again. */
  readonly stalled: boolean;
  /** Found from saved data: there is no live text, only state and result. */
  readonly recovered: boolean;
  /**
   * A submission whose admission outcome is unknown: the message may or may not
   * have reached the server. While this is set no other message can be sent; the
   * user resends the same request (`retryUnresolved`) or discards it
   * (`discardUnresolved`).
   */
  readonly unresolved: boolean;
  /**
   * The provider-reported token usage of runs that completed in this view, by run
   * ID (from the terminal event). Kept across submissions, in memory only.
   */
  readonly usageByRun: Readonly<Record<string, RunUsage>>;
}

const IDLE: ChatRunState = {
  phase: "idle",
  runId: null,
  message: null,
  text: "",
  modelKey: null,
  cancel: "none",
  ending: null,
  problem: null,
  settled: false,
  stalled: false,
  recovered: false,
  unresolved: false,
  usageByRun: {},
};

/**
 * Waits before each read of a run's status, in milliseconds: at most twenty
 * reads over about fifty seconds. After that the interface offers a manual
 * check instead of polling forever.
 */
export const DEFAULT_POLL_DELAYS_MS: readonly number[] = [
  0,
  500,
  1000,
  1500,
  2000,
  ...Array.from({ length: 15 }, () => 3000),
];

/**
 * How long one reading of a run's status may take in all, requests in flight
 * included. When it is over, the interface says the result is not available
 * yet; that is not a statement about the run, which the server may still be
 * executing. A manual refresh opens a new window.
 */
export const DEFAULT_RECONCILE_DEADLINE_MS = 60_000;

// --- selection -------------------------------------------------------------------------

type AutomaticPolicy = Extract<RunSelection, { mode: "automatic" }>["policy"];

/** The automatic policies the request contract accepts. */
const AUTOMATIC_POLICIES = [
  "rule.cost_first",
  "rule.balanced",
  "budget.aware",
] as const satisfies readonly AutomaticPolicy[];

type Assert<T extends true> = T;
/** Compile-time: adding a policy to the contract fails here until it is listed above. */
export type EveryPolicyListed = Assert<
  [Exclude<AutomaticPolicy, (typeof AUTOMATIC_POLICIES)[number]>] extends [
    never,
  ]
    ? true
    : false
>;

const MAX_MODEL_KEY = 96;

/**
 * The request's selection for a choice made in the picker: the chosen model
 * exactly as the catalog named it, or the chosen policy. `null` when the
 * contract cannot express it (an identifier it does not define), so nothing is
 * ever sent for something the interface cannot name.
 */
export function selectionFor(choice: Choice | null): RunSelection | null {
  if (choice === null) return null;
  if (choice.kind === "model") {
    return choice.key.length > 0 && choice.key.length <= MAX_MODEL_KEY
      ? { mode: "manual", model_key: choice.key }
      : null;
  }
  const policy = AUTOMATIC_POLICIES.find((known) => known === choice.id);
  return policy === undefined ? null : { mode: "automatic", policy };
}

// --- controller ------------------------------------------------------------------------

interface Submission {
  readonly message: string;
  readonly selection: RunSelection;
  /** Called once when the server has taken the message (the draft may go). */
  readonly onAdmitted?: () => void;
}

interface PendingRequest {
  readonly id: string;
  readonly message: string;
  readonly selection: RunSelection;
}

/** Wait; `false` if the owner ended first. */
function pause(ms: number, signal: AbortSignal): Promise<boolean> {
  if (signal.aborted) return Promise.resolve(false);
  if (ms <= 0) return Promise.resolve(true);
  return new Promise((resolve) => {
    const onAbort = () => {
      clearTimeout(timer);
      resolve(false);
    };
    const timer = setTimeout(() => {
      signal.removeEventListener("abort", onAbort);
      resolve(true);
    }, ms);
    signal.addEventListener("abort", onAbort, { once: true });
  });
}

/** The result of `work`, or `{ kind: "aborted" }` as soon as the signal aborts. */
function untilAborted<T extends { kind: string }>(
  work: Promise<T>,
  signal: AbortSignal,
): Promise<T | { kind: "aborted" }> {
  if (signal.aborted) return Promise.resolve({ kind: "aborted" });
  return new Promise((resolve, reject) => {
    const onAbort = () => {
      resolve({ kind: "aborted" });
    };
    signal.addEventListener("abort", onAbort, { once: true });
    work.then(
      (value) => {
        signal.removeEventListener("abort", onAbort);
        resolve(value);
      },
      (error: unknown) => {
        signal.removeEventListener("abort", onAbort);
        reject(
          error instanceof Error ? error : new Error("status read failed"),
        );
      },
    );
  });
}

/** Exported for the tests; the application uses {@link useChatRun}. */
export class ChatRunController {
  readonly #client: ApiClient;
  readonly #conversationId: string;
  readonly #queryClient: QueryClient;
  readonly #delays: readonly number[];
  readonly #deadlineMs: number;
  readonly #listeners = new Set<() => void>();
  #state: ChatRunState = IDLE;
  #owner: AbortController | null = null;
  #disposed = false;
  /** Bumped by every submission, recovery and disposal: older callbacks stop. */
  #generation = 0;
  #pending: PendingRequest | null = null;
  #onAdmitted: (() => void) | null = null;

  constructor(
    client: ApiClient,
    conversationId: string,
    queryClient: QueryClient,
    delays: readonly number[],
    deadlineMs: number = DEFAULT_RECONCILE_DEADLINE_MS,
  ) {
    this.#client = client;
    this.#conversationId = conversationId;
    this.#queryClient = queryClient;
    this.#delays = delays;
    this.#deadlineMs = deadlineMs;
  }

  subscribe = (listener: () => void): (() => void) => {
    this.#listeners.add(listener);
    return () => {
      this.#listeners.delete(listener);
    };
  };

  getSnapshot = (): ChatRunState => this.#state;

  /** Take the controller (again, under React's development remount) into use. */
  attach(): void {
    this.#disposed = false;
  }

  /** End everything this controller started. Nothing it started changes anything later. */
  dispose(): void {
    this.#disposed = true;
    this.#generation++;
    this.#owner?.abort();
    this.#owner = null;
    this.#onAdmitted = null;
    this.#state = IDLE; // no notification: nobody is left to see it
  }

  /**
   * Start a run. Returns whether this call took it: `false` while another run is
   * in flight (decided synchronously, so a second click or key press in the same
   * moment cannot start a second request), while an earlier submission's
   * admission is unresolved, for an empty message and after disposal.
   */
  submit = (input: Submission): boolean => {
    if (
      this.#disposed ||
      isActivePhase(this.#state.phase) ||
      this.#pending !== null
    ) {
      return false;
    }
    const message = input.message.trim();
    if (message === "") return false;
    this.#start(
      { id: crypto.randomUUID(), message, selection: input.selection },
      input.onAdmitted,
    );
    return true;
  };

  /**
   * Send the unresolved submission again, exactly as it was: the same request ID
   * and payload, so the server answers `run_exists` for a run it already has
   * instead of running twice. Always the user's explicit act.
   */
  retryUnresolved = (onAdmitted?: () => void): boolean => {
    const pending = this.#pending;
    if (
      this.#disposed ||
      isActivePhase(this.#state.phase) ||
      pending === null ||
      !this.#state.unresolved
    ) {
      return false;
    }
    this.#start(pending, onAdmitted, true);
    return true;
  };

  /**
   * Give up the unresolved submission. The message may already have been
   * accepted; the next message is a new request.
   */
  discardUnresolved = (): boolean => {
    if (
      this.#disposed ||
      isActivePhase(this.#state.phase) ||
      this.#pending === null ||
      !this.#state.unresolved
    ) {
      return false;
    }
    this.#pending = null;
    this.#patch({ unresolved: false, problem: null });
    return true;
  };

  /**
   * Request cancellation of the active run, once. The run is not stopped by this
   * call: it is `pending` until the server's final state arrives.
   */
  cancel = (): boolean => {
    const state = this.#state;
    if (
      this.#disposed ||
      state.runId === null ||
      state.cancel === "pending" ||
      (state.phase !== "streaming" &&
        state.phase !== "disconnected" &&
        state.phase !== "reconciling")
    ) {
      return false;
    }
    const runId = state.runId;
    const generation = this.#generation;
    const signal = this.#signal();
    this.#patch({ cancel: "pending" });
    void (async () => {
      const result = await cancelRun(this.#client, runId, signal).catch(
        (): { kind: "unavailable" } => ({ kind: "unavailable" }),
      );
      // The answer of a request made earlier changes nothing once the run is
      // over or the request is no longer this run's pending stop.
      const now = this.#state;
      if (
        !this.#live(generation) ||
        now.runId !== runId ||
        now.cancel !== "pending" ||
        !isActivePhase(now.phase)
      ) {
        return;
      }
      if (result.kind === "accepted") return; // the final state decides
      if (result.kind === "not_found") {
        this.#patch({ cancel: "failed", problem: { kind: "run_missing" } });
      } else if (result.kind === "unauthorized") {
        this.#patch({ cancel: "failed", problem: { kind: "sign_in" } });
      } else if (result.kind === "unavailable") {
        this.#patch({ cancel: "failed" });
      }
    })();
    return true;
  };

  /**
   * Follow a run that the saved conversation shows as active (after a reload or
   * on opening the conversation). Does nothing unless the controller is idle.
   */
  recover = (runId: string): void => {
    if (this.#disposed || this.#state.phase !== "idle") return;
    const generation = this.#begin();
    this.#replace({
      ...IDLE,
      phase: "reconciling",
      runId,
      recovered: true,
      unresolved: this.#state.unresolved,
    });
    void this.#reconcile(generation, runId);
  };

  /**
   * Safe manual refresh: read the run's status again after the bounded reading
   * gave up, or read the saved conversation again after it could not be read.
   */
  refresh = (): void => {
    if (this.#disposed) return;
    const state = this.#state;
    const generation = this.#generation;
    if (state.stalled && state.runId !== null) {
      void this.#reconcile(generation, state.runId);
    } else if (!isActivePhase(state.phase)) {
      void this.#reread(generation, true);
    }
  };

  // -- internals --

  #start(
    request: PendingRequest,
    onAdmitted: (() => void) | undefined,
    resend = false,
  ): void {
    this.#pending = request;
    const generation = this.#begin();
    this.#onAdmitted = onAdmitted ?? null;
    this.#replace({ ...IDLE, phase: "connecting", message: request.message });
    void this.#send(
      generation,
      {
        client_request_id: request.id,
        message: request.message,
        selection: request.selection,
      },
      resend,
    );
  }

  #live(generation: number): boolean {
    return !this.#disposed && generation === this.#generation;
  }

  #signal(): AbortSignal {
    this.#owner ??= new AbortController();
    return this.#owner.signal;
  }

  /** A new operation: whatever the previous one still owns ends. */
  #begin(): number {
    this.#owner?.abort();
    this.#owner = new AbortController();
    return ++this.#generation;
  }

  #notify(): void {
    for (const listener of this.#listeners) listener();
  }

  #replace(state: ChatRunState): void {
    // What was learned about earlier runs of this view outlives one submission.
    this.#state = { ...state, usageByRun: this.#state.usageByRun };
    this.#notify();
  }

  #patch(change: Partial<ChatRunState>): void {
    this.#state = { ...this.#state, ...change };
    this.#notify();
  }

  #admitted(): void {
    this.#pending = null;
    const callback = this.#onAdmitted;
    this.#onAdmitted = null;
    callback?.();
  }

  async #send(
    generation: number,
    request: Parameters<typeof submitRun>[2],
    resend: boolean,
  ): Promise<void> {
    const signal = this.#signal();
    const result = await submitRun(
      this.#client,
      this.#conversationId,
      request,
      signal,
    );
    if (!this.#live(generation)) return;
    switch (result.kind) {
      case "stream":
        await this.#read(generation, result.events);
        return;
      case "refused":
        this.#refused(
          generation,
          result.status,
          result.definitive,
          result.error,
          resend,
        );
        return;
      case "not_sent":
        // A request that never left proves nothing about an earlier one: a
        // resend that could not be sent leaves the submission unresolved.
        if (!resend) this.#pending = null;
        this.#problem(
          { kind: result.interactionRequired ? "sign_in" : "not_sent" },
          resend,
        );
        return;
      case "unknown":
        this.#uncertain(generation);
        return;
      case "aborted":
        return;
    }
  }

  /** The admission did not start a run: the draft stays with the user. */
  #problem(problem: Problem, unresolved = false): void {
    this.#onAdmitted = null;
    this.#replace({ ...IDLE, problem, unresolved });
  }

  #refused(
    generation: number,
    status: number,
    definitive: boolean,
    error: ChatErrorInfo | null,
    resend: boolean,
  ): void {
    if (!definitive) {
      this.#uncertain(generation);
      return;
    }
    if (error?.code === "run_exists" && error.runId === null) {
      // The run exists but cannot be named: never guess it, and do not treat
      // the request as refused.
      this.#uncertain(generation);
      return;
    }
    if (error?.code === "run_exists" && error.runId !== null) {
      // This request was admitted before: follow that run, never start another.
      this.#admitted();
      const runId = error.runId;
      this.#patch({ phase: "reconciling", runId });
      void this.#reconcile(generation, runId);
      return;
    }
    // A refusal answers *this* request. For a first submission nothing else can
    // be pending, so it settles the matter. For a resend it settles nothing about
    // the original: the original may have been admitted and its answer lost, or
    // may still be in flight and be admitted after this refusal. Even the
    // server's structured refusals do not prove otherwise: routing, model and
    // provider refusals are decided before the request ID is looked up under the
    // owner's lock, and the others (quota, budget, active-run limits) are decided
    // for this request, not for the earlier one. Only an admission that names its
    // run (above) or the user's discard resolves an unresolved submission.
    const keep = resend;
    if (!keep) this.#pending = null;
    if (status === 401) {
      this.#problem({ kind: "sign_in" }, keep);
      return;
    }
    this.#problem(
      {
        kind: "refused",
        status,
        code: error?.code ?? null,
        retryAfter: error?.retryAfter ?? null,
      },
      keep,
    );
    if (
      error?.code === "run_in_progress" ||
      error?.code === "conversation_changed"
    ) {
      // The saved conversation shows what is running; the view recovers it.
      void this.#reread(generation);
    }
  }

  async #read(
    generation: number,
    events: AsyncGenerator<RunEvent, void>,
  ): Promise<void> {
    let ended = false;
    try {
      for await (const event of events) {
        if (!this.#live(generation)) return;
        if (this.#apply(generation, event)) {
          ended = true;
          break;
        }
      }
    } catch {
      // A broken or invalid stream is treated like one that ended early; if the
      // controller was disposed, the abort is what threw.
    }
    if (!this.#live(generation) || ended) return;
    this.#lost(generation);
  }

  /** Apply one validated event; `true` when it was terminal. */
  #apply(generation: number, event: RunEvent): boolean {
    switch (event.type) {
      case "run.started":
        this.#patch({
          phase: "streaming",
          runId: event.run_id,
          modelKey: event.data.model_key,
        });
        this.#admitted();
        return false;
      case "message.delta":
        this.#patch({ text: this.#state.text + event.data.text });
        return false;
      case "usage.updated":
        return false; // provisional and not shown
      case "run.completed": {
        const usage = usageOfCompleted(event.data.usage);
        if (usage !== null) {
          this.#patch({
            usageByRun: { ...this.#state.usageByRun, [event.run_id]: usage },
          });
        }
        this.#end(generation, "completed", null, event.data.message);
        return true;
      }
      case "run.cancelled":
        this.#end(generation, "cancelled", event.data.code, event.data.message);
        return true;
      case "run.failed":
        this.#end(generation, "failed", event.data.code, event.data.message);
        return true;
    }
  }

  /** The stream ended without a terminal event. */
  #lost(generation: number): void {
    const runId = this.#state.runId;
    if (runId === null) {
      this.#uncertain(generation);
      return;
    }
    this.#patch({ phase: "disconnected" });
    void this.#reconcile(generation, runId);
  }

  /**
   * The admission's outcome is unknown. Do not guess a run and do not send
   * again: read the saved conversation (an admitted run will be found there) and
   * say so.
   */
  #uncertain(generation: number): void {
    this.#onAdmitted = null;
    this.#replace({
      ...IDLE,
      problem: { kind: "uncertain" },
      unresolved: true,
    });
    void this.#reread(generation);
  }

  #end(
    generation: number,
    phase: "completed" | "cancelled" | "failed",
    code: string | null,
    message: { content: string; status: "complete" | "incomplete" } | null,
  ): void {
    const state = this.#state;
    // A terminal state of our own run means the message was taken. A run that was
    // only followed (found in the saved conversation) says nothing about an
    // unresolved submission.
    if (!state.recovered) this.#admitted();
    this.#patch({
      phase,
      // The committed result is the record: with no message, there is no answer,
      // and the provisional text is not kept in its place.
      text: message === null ? "" : message.content,
      cancel: "none",
      stalled: false,
      ending: {
        code,
        incomplete: phase !== "completed" || message?.status === "incomplete",
        stopLost: state.cancel === "pending" && phase !== "cancelled",
      },
    });
    void this.#settle(generation);
  }

  #endFromStatus(generation: number, run: RunState): void {
    if (
      run.status !== "completed" &&
      run.status !== "cancelled" &&
      run.status !== "failed"
    ) {
      return;
    }
    this.#patch({ modelKey: run.modelKey ?? this.#state.modelKey });
    this.#end(generation, run.status, run.terminalCode, run.message);
  }

  /**
   * Read the run's status until it is terminal, at most as many times as there
   * are delays. Stops on a terminal state, on disposal and when superseded.
   */
  async #reconcile(generation: number, runId: string): Promise<void> {
    const owner = this.#signal();
    // One window of reading with its own deadline. It ends with the owner, and
    // also when the deadline passes, which abandons a status request that is
    // still in flight (even one that ignores its signal).
    const reading = new AbortController();
    const deadline = { passed: false };
    const onOwnerAbort = () => {
      reading.abort();
    };
    owner.addEventListener("abort", onOwnerAbort, { once: true });
    const timer = setTimeout(() => {
      deadline.passed = true;
      reading.abort();
    }, this.#deadlineMs);
    this.#patch({ phase: "reconciling", stalled: false });
    try {
      for (const delay of this.#delays) {
        if (!(await pause(delay, reading.signal)) || !this.#live(generation))
          break;
        // A read that fails in an unforeseen way is a status that is not
        // available, never the end of the reading.
        const result = await untilAborted(
          getRunStatus(this.#client, runId, reading.signal).catch(
            (): { kind: "unavailable" } => ({ kind: "unavailable" }),
          ),
          reading.signal,
        );
        if (!this.#live(generation)) return;
        switch (result.kind) {
          case "ok": {
            const run = result.run;
            if (run.status === "admitted" || run.status === "streaming") {
              this.#patch({
                modelKey: run.modelKey ?? this.#state.modelKey,
                ...(run.cancelRequested && this.#state.cancel === "none"
                  ? { cancel: "pending" as const }
                  : {}),
              });
              continue;
            }
            this.#endFromStatus(generation, run);
            return;
          }
          case "not_found":
            this.#replace({
              ...IDLE,
              problem: { kind: "run_missing" },
              unresolved: this.#state.unresolved,
            });
            return;
          case "unauthorized":
            this.#patch({ stalled: true, problem: { kind: "sign_in" } });
            return;
          case "unavailable":
            continue;
          case "aborted":
            break;
        }
        if (reading.signal.aborted) break;
      }
      // Out of attempts or out of time: the result is not available yet. The run
      // itself is not judged: the server may still be executing it.
      if (
        this.#live(generation) &&
        (deadline.passed || !reading.signal.aborted)
      ) {
        this.#patch({ stalled: true });
      }
    } finally {
      clearTimeout(timer);
      owner.removeEventListener("abort", onOwnerAbort);
    }
  }

  /** Read the saved conversation again; `true` if it could be read. */
  async #refetch(): Promise<boolean> {
    try {
      await this.#queryClient.refetchQueries(
        { queryKey: workspaceKeys.conversation(this.#conversationId) },
        { throwOnError: true },
      );
      return true;
    } catch {
      return false;
    }
  }

  /** After a run ended: the saved conversation replaces the provisional content. */
  async #settle(generation: number): Promise<void> {
    const ok = await this.#refetch();
    if (!this.#live(generation)) return;
    this.#patch(
      ok ? { settled: true } : { problem: { kind: "refresh_failed" } },
    );
  }

  /**
   * Read the saved conversation again. A manual refresh (`clear`) also takes away
   * the notice of a failed read. It never resolves an unknown admission: the
   * history carries no request ID, so a message found in it would be a guess.
   */
  async #reread(generation: number, clear = false): Promise<void> {
    const ok = await this.#refetch();
    if (!this.#live(generation)) return;
    const problem = this.#state.problem;
    if (ok) {
      this.#patch({
        settled: true,
        problem: clear && problem?.kind === "refresh_failed" ? null : problem,
      });
    } else if (problem === null) {
      this.#patch({ problem: { kind: "refresh_failed" } });
    }
  }
}

// --- hook ------------------------------------------------------------------------------

export interface ChatRun {
  readonly state: ChatRunState;
  readonly submit: (input: Submission) => boolean;
  readonly cancel: () => boolean;
  readonly retryUnresolved: (onAdmitted?: () => void) => boolean;
  readonly discardUnresolved: () => boolean;
  readonly recover: (runId: string) => void;
  readonly refresh: () => void;
}

/**
 * The run of one conversation, for one identity. Changing the client (the
 * identity) or the conversation ends the previous controller's streams, reads and
 * timers; so does unmounting.
 */
export function useChatRun(
  client: ApiClient,
  conversationId: string,
  pollDelaysMs: readonly number[] = DEFAULT_POLL_DELAYS_MS,
  deadlineMs: number = DEFAULT_RECONCILE_DEADLINE_MS,
): ChatRun {
  const queryClient = useQueryClient();
  const controller = useMemo(
    () =>
      new ChatRunController(
        client,
        conversationId,
        queryClient,
        pollDelaysMs,
        deadlineMs,
      ),
    [client, conversationId, queryClient, pollDelaysMs, deadlineMs],
  );
  useEffect(() => {
    controller.attach();
    return () => {
      controller.dispose();
    };
  }, [controller]);
  const state = useSyncExternalStore(
    controller.subscribe,
    controller.getSnapshot,
  );
  return {
    state,
    submit: controller.submit,
    cancel: controller.cancel,
    retryUnresolved: controller.retryUnresolved,
    discardUnresolved: controller.discardUnresolved,
    recover: controller.recover,
    refresh: controller.refresh,
  };
}
