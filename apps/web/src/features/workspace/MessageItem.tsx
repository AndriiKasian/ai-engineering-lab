import { Bot, LoaderCircle } from "lucide-react";

import { formatDateTime } from "./format";
import { Markdown } from "./Markdown";
import {
  modelLabelFromKey,
  policyPresentation,
  routingReasonLabel,
  terminalReason,
} from "./presentation";
import type { MessageView, RunSummary } from "./queries";
import { runTimeText, usageText, type RunUsage } from "./usage";
import type { ChatRunState } from "./useChatRun";

/**
 * One persisted message. The content is untrusted (a user's text or a model's
 * answer). Your own message is shown as the text you wrote; an answer is
 * rendered as safe Markdown (`Markdown`: no HTML, no images, safe links only), so
 * markup in either is shown or neutralized, never run.
 */
export function MessageItem({
  message,
  run,
  usage,
}: {
  message: MessageView;
  run: RunSummary | undefined;
  /** The provider-reported token usage, if this view learned it. */
  usage?: RunUsage | undefined;
}) {
  const assistant = message.role === "assistant";
  const when = formatDateTime(message.created_at);
  return (
    <li
      data-role={message.role}
      className={assistant ? "flex gap-3" : "flex justify-end"}
    >
      {assistant ? (
        <span
          aria-hidden="true"
          className="mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-full bg-primary-strong/20 text-primary-text"
        >
          <Bot className="size-4" />
        </span>
      ) : null}
      <article
        aria-label={`${assistant ? "Assistant" : "You"}, ${when}`}
        className={
          assistant
            ? "min-w-0 flex-1"
            : "max-w-[85%] min-w-0 rounded-2xl bg-surface-elevated px-4 py-2.5"
        }
      >
        <header className="flex items-baseline gap-2 text-xs text-muted-foreground">
          <span className="font-medium text-foreground">
            {assistant ? "Assistant" : "You"}
          </span>
          <time dateTime={message.created_at}>{when}</time>
        </header>
        {assistant ? (
          <div className="mt-1">
            <Markdown text={message.content} />
          </div>
        ) : (
          <p className="mt-1 text-sm leading-relaxed break-words whitespace-pre-wrap">
            {message.content}
          </p>
        )}
        {assistant ? (
          <AnswerDetails message={message} run={run} usage={usage} />
        ) : null}
      </article>
    </li>
  );
}

function AnswerDetails({
  message,
  run,
  usage,
}: {
  message: MessageView;
  run: RunSummary | undefined;
  usage: RunUsage | undefined;
}) {
  const incomplete = message.status === "incomplete";
  const why = run?.terminal_code
    ? terminalReason(run.terminal_code)
    : undefined;
  const reason = run?.routing_reason
    ? routingReasonLabel(run.routing_reason)
    : undefined;
  // Measured, never estimated: the provider's token counts (known for answers
  // received in this view) and the server's own run time. No cost is shown: the
  // API states none.
  const runTime =
    run === undefined ? null : runTimeText(run.admitted_at, run.finished_at);
  const measured = [
    usage === undefined
      ? null
      : `${usageText(usage)} (reported by the provider)`,
    runTime === null ? null : `run time ${runTime}`,
  ].filter((part) => part !== null);
  return (
    <footer className="mt-2 space-y-1 text-xs text-muted-foreground">
      {incomplete ? (
        <p role="note" className="text-warning">
          Incomplete answer:{" "}
          {run?.status === "cancelled" ? "stopped" : "the run failed"}
          {why ? ` (${why})` : ""}. Only the text received before that is shown.
        </p>
      ) : null}
      {run?.model_key ? (
        <p>
          {modelLabelFromKey(run.model_key)}
          {run.requested_model_key !== null &&
          run.requested_model_key !== run.model_key
            ? ` (you asked for ${modelLabelFromKey(run.requested_model_key)})`
            : ""}
          {reason ? ` · ${reason}` : ""}
          {run.requested_policy
            ? ` · ${policyPresentation(run.requested_policy).label}`
            : ""}
        </p>
      ) : null}
      {measured.length > 0 ? <p>{measured.join(" · ")}</p> : null}
    </footer>
  );
}

/** The reader's view of how a run is going (the visible, announced status). */
function progressText(state: ChatRunState): string | null {
  const stopping = state.cancel === "pending";
  switch (state.phase) {
    case "connecting":
      return "Connecting…";
    case "streaming":
      return stopping
        ? "Stopping… The answer may still finish."
        : "Generating…";
    case "disconnected":
    case "reconciling":
      if (state.stalled) {
        return "Still waiting for the saved result. The run may still be going.";
      }
      if (stopping) return "Stopping… The answer may still finish.";
      return state.recovered
        ? "This answer is being prepared. It will appear here when it is ready."
        : "The connection was lost. Checking the saved result…";
    default:
      return null;
  }
}

/** Why a run ended other than by completing, in the reader's words. */
function endingText(state: ChatRunState): string | null {
  const ending = state.ending;
  if (ending === null) return null;
  if (state.phase === "completed") {
    return state.text === "" ? "No answer was saved for this run." : null;
  }
  const why = ending.code === null ? undefined : terminalReason(ending.code);
  const what = state.phase === "cancelled" ? "stopped" : "the run failed";
  const empty = state.text === "" ? " No text was produced." : "";
  return `Incomplete answer: ${what}${why ? ` (${why})` : ""}.${empty}`;
}

/**
 * The user asked to stop and the run reached another end first. It says what the
 * server committed (the run completed or failed), never that it was stopped.
 */
function stopLostText(state: ChatRunState): string | null {
  if (state.ending?.stopLost !== true) return null;
  return state.phase === "completed"
    ? "The answer finished before it could be stopped."
    : "The run failed before it could be stopped.";
}

/**
 * The current submission, shown below the saved history until the saved
 * conversation has been read again and holds it: your message, then the answer
 * as it arrives. This is provisional: the text is only what has been received,
 * and what the server saved replaces it. Nothing is shown twice: a part the saved
 * history already holds for this run is not repeated. Text only: markup in a
 * message or an answer is shown as written.
 */
export function PendingExchange({
  state,
  savedUser,
  savedAnswer,
  onRefresh,
}: {
  state: ChatRunState;
  /** The saved history already holds this run's user message. */
  savedUser: boolean;
  /** The saved history already holds this run's answer. */
  savedAnswer: boolean;
  onRefresh: () => void;
}) {
  if (state.phase === "idle") return null;
  const progress = progressText(state);
  const ending = endingText(state);
  const lostStop = stopLostText(state);
  // Nothing the user sent or received is dropped before the saved history holds
  // it: a part is hidden only because the saved conversation now shows it.
  const showUser = state.message !== null && !savedUser;
  // The answer's place stays while the run is in flight, while its text is all
  // there is, and until the saved history has been read after the end.
  const showAnswer =
    !savedAnswer && (progress !== null || state.text !== "" || !state.settled);
  // A run that left no answer (or an answer that finished despite a stop
  // request) ends with a note, once the saved history is the record.
  const notes = [
    ...(lostStop === null ? [] : [lostStop]),
    ...(ending !== null && !savedAnswer ? [ending] : []),
  ];
  const showNote = !showAnswer && state.settled && notes.length > 0;
  const model =
    state.modelKey === null ? null : modelLabelFromKey(state.modelKey);
  return (
    <>
      {showUser ? (
        <li
          data-role="user"
          data-provisional="true"
          className="flex justify-end"
        >
          <article
            aria-label="You, sending"
            className="max-w-[85%] min-w-0 rounded-2xl bg-surface-elevated px-4 py-2.5"
          >
            <header className="text-xs font-medium text-foreground">You</header>
            <p className="mt-1 text-sm leading-relaxed break-words whitespace-pre-wrap">
              {state.message}
            </p>
          </article>
        </li>
      ) : null}
      {showAnswer ? (
        <li
          data-role="assistant"
          data-provisional="true"
          className="flex gap-3"
        >
          <span
            aria-hidden="true"
            className="mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-full bg-primary-strong/20 text-primary-text"
          >
            <Bot className="size-4" />
          </span>
          <article
            aria-label="Assistant, in progress"
            aria-busy={progress !== null}
            className="min-w-0 flex-1"
          >
            <header className="flex items-baseline gap-2 text-xs text-muted-foreground">
              <span className="font-medium text-foreground">Assistant</span>
              {model === null ? null : <span>{model}</span>}
            </header>
            {state.text === "" ? null : (
              <div className="mt-1">
                <Markdown text={state.text} />
              </div>
            )}
            <div className="mt-2 space-y-1 text-xs text-muted-foreground">
              {progress === null ? null : (
                <p role="status" className="flex items-center gap-2">
                  {state.stalled ? null : (
                    <LoaderCircle
                      aria-hidden="true"
                      className="size-3.5 animate-spin text-primary"
                    />
                  )}
                  {progress}
                  {state.stalled ? (
                    <button
                      type="button"
                      className="underline underline-offset-2"
                      onClick={onRefresh}
                    >
                      Check again
                    </button>
                  ) : null}
                </p>
              )}
              {ending === null ? null : (
                <p role="note" className="text-warning">
                  {ending}
                </p>
              )}
              {lostStop === null ? null : (
                <p role="note" className="text-warning">
                  {lostStop}
                </p>
              )}
            </div>
          </article>
        </li>
      ) : null}
      {showNote ? (
        <li data-role="note" className="space-y-1 text-xs text-warning">
          {notes.map((note) => (
            <p key={note} role="note">
              {note}
            </p>
          ))}
        </li>
      ) : null}
    </>
  );
}
