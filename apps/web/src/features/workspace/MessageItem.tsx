import { Bot } from "lucide-react";

import { formatDateTime } from "./format";
import {
  modelLabelFromKey,
  policyPresentation,
  routingReasonLabel,
  terminalReason,
} from "./presentation";
import type { MessageView, RunSummary } from "./queries";

/**
 * One persisted message. The content is untrusted (a user's text or a model's
 * answer): it is rendered as text only, so markup in it is shown, never run.
 * Markdown rendering of validated answers comes with streaming (Task 3.9.3).
 */
export function MessageItem({
  message,
  run,
}: {
  message: MessageView;
  run: RunSummary | undefined;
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
        <p className="mt-1 text-sm leading-relaxed break-words whitespace-pre-wrap">
          {message.content}
        </p>
        {assistant ? <AnswerDetails message={message} run={run} /> : null}
      </article>
    </li>
  );
}

function AnswerDetails({
  message,
  run,
}: {
  message: MessageView;
  run: RunSummary | undefined;
}) {
  const incomplete = message.status === "incomplete";
  const why = run?.terminal_code
    ? terminalReason(run.terminal_code)
    : undefined;
  const reason = run?.routing_reason
    ? routingReasonLabel(run.routing_reason)
    : undefined;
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
    </footer>
  );
}
