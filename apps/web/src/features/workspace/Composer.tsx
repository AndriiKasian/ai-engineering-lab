import { ArrowUp, Square } from "lucide-react";
import { useState, type KeyboardEvent } from "react";

import type { ApiClient } from "@/shared/api";
import { Button } from "@/shared/ui/button";

import { unavailableLabel } from "./presentation";
import { useResolvedChoice, type Choice } from "./selection";
import {
  isActivePhase,
  selectionFor,
  type ChatRun,
  type Problem,
} from "./useChatRun";

/** What to tell the user about a submission that did not start a run. */
function problemText(problem: Problem): string {
  switch (problem.kind) {
    case "not_sent":
      return "Your session is not ready yet. Try again in a moment.";
    case "sign_in":
      return "Your session has ended. Sign in again to continue.";
    case "uncertain":
      return "We couldn't confirm that your message was sent. Check the conversation, then send the same message again or discard it. Another message can't be sent until then.";
    case "run_missing":
      return "This answer could not be found.";
    case "refresh_failed":
      return "The saved conversation could not be refreshed.";
    case "refused":
      return refusalText(problem.status, problem.code, problem.retryAfter);
  }
}

function wait(seconds: number | null): string {
  return seconds === null
    ? ""
    : ` Try again in ${String(seconds)} ${seconds === 1 ? "second" : "seconds"}.`;
}

function refusalText(
  status: number,
  code: string | null,
  retryAfter: number | null,
): string {
  switch (code) {
    case "conversation_not_found":
      return "This conversation no longer exists.";
    case "message_too_large":
    case "request_too_large":
      return "The message is too long. Shorten it and try again.";
    case "invalid_request":
      return "The message or the model choice was not accepted. Check it and try again.";
    case "idempotency_key_reused":
      return "That request could not be used again. Send the message again.";
    case "run_in_progress":
      return "An answer is still being prepared in this conversation. It will appear here when it is ready.";
    case "run_limit_reached":
      return "Too many answers are being prepared at once. Try again in a moment.";
    case "conversation_changed":
      return "The conversation changed. Review it and send the message again.";
    case "quota_exceeded":
      return `You have reached the limit for messages.${wait(retryAfter) || " Try again later."}`;
    case "budget_exceeded":
      return `The usage budget has been reached.${wait(retryAfter) || " Try again later."}`;
    case "budget_insufficient":
      return "The remaining budget does not cover this request. Choose a less costly option.";
    case "context_exceeded":
      return "This conversation is too long for the selected model.";
    case "no_eligible_model":
    case "policy_not_allowed":
      return "Automatic routing could not find a model for this request. Choose a model yourself.";
    case "model_not_enabled":
    case "model_not_allowed":
    case "provider_not_approved_for_data":
    case "capability_missing":
    case "provider_not_configured":
      return `The selected model can't be used: ${unavailableLabel(code).toLowerCase()}. Choose another.`;
    default:
      return status === 429
        ? `Too many requests.${wait(retryAfter) || " Try again later."}`
        : "The message was not accepted. Try again.";
  }
}

/**
 * The message composer: one unit with the text, the model or routing summary and
 * the send action, which becomes a stop action while a run is in flight.
 *
 * Sending uses the model or policy chosen in the header, exactly as the catalog
 * named it; an unavailable model cannot be sent to. A message is taken out of
 * the box only once the server has accepted it, so a refusal leaves the draft
 * for the user to correct. The text box stays readable during a run (it only
 * refuses edits) so that keyboard focus is not lost.
 */
export function Composer({
  client,
  choice,
  run,
}: {
  client: ApiClient;
  choice: Choice | null;
  run: ChatRun;
}) {
  const { resolved, query } = useResolvedChoice(client, choice);
  const [draft, setDraft] = useState("");
  const { state } = run;
  const busy = isActivePhase(state.phase);

  const chosen = resolved.choice;
  const model =
    chosen?.kind === "model"
      ? query.data?.models.find((m) => m.key === chosen.key)
      : undefined;
  const selection = resolved.available ? selectionFor(chosen) : null;
  const unresolved = state.unresolved;
  const ready =
    !busy && !unresolved && draft.trim() !== "" && selection !== null;

  const blocked =
    chosen === null
      ? query.isPending
        ? "Loading models…"
        : "No model available"
      : !resolved.available
        ? "Choose an available model to send."
        : selection === null
          ? "This routing option can't be used yet. Choose another."
          : null;

  function send() {
    if (selection === null) return;
    run.submit({
      message: draft,
      selection,
      onAdmitted: () => {
        setDraft("");
      },
    });
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (
      event.key === "Enter" &&
      !event.shiftKey &&
      !event.nativeEvent.isComposing
    ) {
      event.preventDefault();
      if (ready) send();
    }
  }

  const stopping = state.cancel === "pending";
  const canStop =
    busy && state.runId !== null && state.phase !== "connecting" && !stopping;
  const note = state.problem
    ? problemText(state.problem)
    : state.cancel === "failed"
      ? "Stopping could not be requested. The answer may still finish."
      : null;

  return (
    <form
      aria-label="Message composer"
      className="rounded-2xl border border-border bg-surface p-3 shadow-sm"
      onSubmit={(event) => {
        event.preventDefault();
        if (ready) send();
      }}
    >
      <textarea
        aria-label="Message"
        rows={2}
        readOnly={busy || unresolved}
        value={draft}
        onChange={(event) => {
          setDraft(event.target.value);
        }}
        onKeyDown={onKeyDown}
        placeholder="Message"
        className="block max-h-40 min-h-12 w-full resize-none bg-transparent px-1 text-sm outline-none placeholder:text-muted-foreground read-only:cursor-default read-only:opacity-70"
      />
      <div className="mt-2 flex items-center justify-between gap-3">
        <p className="min-w-0 truncate text-xs text-muted-foreground">
          {chosen === null
            ? (blocked ?? "")
            : `Using ${resolved.label}${
                resolved.available
                  ? ""
                  : ` · ${unavailableLabel(model?.unavailable_reason ?? null)}`
              }`}
        </p>
        {busy ? (
          <Button
            type="button"
            size="icon"
            variant="outline"
            aria-label={stopping ? "Stopping…" : "Stop"}
            disabled={!canStop}
            className="rounded-full"
            onClick={() => {
              run.cancel();
            }}
          >
            <Square aria-hidden="true" className="fill-current" />
          </Button>
        ) : (
          <Button
            type="submit"
            size="icon"
            aria-label="Send"
            disabled={!ready}
            aria-describedby={blocked === null ? undefined : "send-blocked"}
            className="rounded-full"
          >
            <ArrowUp aria-hidden="true" />
          </Button>
        )}
      </div>
      {blocked !== null && chosen !== null ? (
        <p id="send-blocked" className="mt-2 text-xs text-muted-foreground">
          {blocked}
        </p>
      ) : null}
      {note === null ? null : (
        <p role="alert" className="mt-2 text-xs text-destructive">
          {note}
          {state.problem?.kind === "refresh_failed" ||
          state.problem?.kind === "uncertain" ? (
            <>
              {" "}
              <button
                type="button"
                className="underline underline-offset-2"
                onClick={run.refresh}
              >
                Refresh
              </button>
            </>
          ) : null}
        </p>
      )}
      {unresolved && !busy ? (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <p className="text-xs text-muted-foreground">
            Your earlier message may already have been sent.
          </p>
          <Button
            type="button"
            size="sm"
            onClick={() => {
              run.retryUnresolved(() => {
                setDraft("");
              });
            }}
          >
            Send the same message again
          </Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={() => {
              run.discardUnresolved();
            }}
          >
            Discard it
          </Button>
        </div>
      ) : null}
    </form>
  );
}
