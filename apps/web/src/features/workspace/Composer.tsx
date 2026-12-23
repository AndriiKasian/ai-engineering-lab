import { ArrowUp } from "lucide-react";

import type { ApiClient } from "@/shared/api";
import { Button } from "@/shared/ui/button";

import { unavailableLabel } from "./presentation";
import { useResolvedChoice, type Choice } from "./selection";

/**
 * The message composer. Sending, streaming, stopping and reconciling a run are
 * Task 3.9.3, so the controls that would do those things are disabled and say
 * so: nothing here pretends to send. It shows which model or routing the next
 * message will use, as chosen in the header.
 */
export function Composer({
  client,
  choice,
}: {
  client: ApiClient;
  choice: Choice | null;
}) {
  const { resolved, query } = useResolvedChoice(client, choice);
  const chosen = resolved.choice;
  const model =
    chosen?.kind === "model"
      ? query.data?.models.find((m) => m.key === chosen.key)
      : undefined;
  return (
    <form
      aria-label="Message composer"
      className="rounded-2xl border border-border bg-surface p-3 shadow-sm"
      onSubmit={(event) => {
        event.preventDefault();
      }}
    >
      <textarea
        aria-label="Message"
        rows={2}
        disabled
        placeholder="Message (not available yet)"
        className="block max-h-40 min-h-12 w-full resize-none bg-transparent px-1 text-sm outline-none placeholder:text-muted-foreground disabled:cursor-not-allowed"
      />
      <div className="mt-2 flex items-center justify-between gap-3">
        <p className="min-w-0 truncate text-xs text-muted-foreground">
          {resolved.choice === null
            ? query.isPending
              ? "Loading models…"
              : "No model available"
            : `Using ${resolved.label}${
                resolved.available
                  ? ""
                  : ` · ${unavailableLabel(model?.unavailable_reason ?? null)}`
              }`}
        </p>
        <Button
          type="submit"
          size="icon"
          aria-label="Send"
          disabled
          aria-describedby="send-unavailable"
          className="rounded-full"
        >
          <ArrowUp aria-hidden="true" />
        </Button>
      </div>
      <p id="send-unavailable" className="mt-2 text-xs text-muted-foreground">
        Sending isn&apos;t available yet. This conversation shows its saved
        history.
      </p>
    </form>
  );
}
