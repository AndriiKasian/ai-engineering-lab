import { useInfiniteQuery } from "@tanstack/react-query";
import { LoaderCircle, MessageSquareDashed } from "lucide-react";
import { useEffect, useMemo, useRef } from "react";

import type { ApiClient } from "@/shared/api";
import { Button } from "@/shared/ui/button";

import { Composer } from "./Composer";
import { MessageItem, PendingExchange } from "./MessageItem";
import { ApiRequestError, conversationQuery, historyOf } from "./queries";
import type { Choice } from "./selection";
import { useChatRun } from "./useChatRun";

/**
 * One conversation: its stored history in its own scrolling area, and the
 * composer anchored below it.
 */
export function ConversationPane({
  client,
  conversationId,
  choice,
}: {
  client: ApiClient;
  conversationId: string;
  choice: Choice | null;
}) {
  const query = useInfiniteQuery(conversationQuery(client, conversationId));
  const history = useMemo(
    () => (query.data ? historyOf(query.data.pages) : null),
    [query.data],
  );
  const run = useChatRun(client, conversationId);
  const { state } = run;
  const { recover } = run;

  // A run that the saved conversation shows as active (after a reload, or when
  // the conversation is opened) is followed through its status, not replayed.
  const activeRunId = useMemo(() => {
    if (history === null) return null;
    for (const summary of history.runs.values()) {
      if (summary.status === "admitted" || summary.status === "streaming") {
        return summary.id;
      }
    }
    return null;
  }, [history]);
  useEffect(() => {
    if (activeRunId !== null) recover(activeRunId);
  }, [activeRunId, recover]);

  const scroller = useRef<HTMLDivElement>(null);
  const following = useRef(true);
  const newest = history?.messages.at(-1)?.id;
  // Open at the newest message; loading older ones does not move the view.
  useEffect(() => {
    const element = scroller.current;
    if (element !== null) element.scrollTop = element.scrollHeight;
  }, [newest]);
  // While an answer arrives, stay at its end unless the reader scrolled away.
  useEffect(() => {
    const element = scroller.current;
    if (element !== null && following.current) {
      element.scrollTop = element.scrollHeight;
    }
  }, [state.text, state.phase, state.message, state.settled]);

  if (query.isPending) {
    return (
      <Centered>
        <p
          role="status"
          className="flex items-center gap-2 text-sm text-muted-foreground"
        >
          <LoaderCircle
            aria-hidden="true"
            className="size-4 animate-spin text-primary"
          />
          Loading the conversation…
        </p>
      </Centered>
    );
  }
  if (history === null) {
    const missing =
      query.error instanceof ApiRequestError && query.error.status === 404;
    return (
      <Centered>
        <div
          role="alert"
          className="max-w-md rounded-xl border border-destructive/50 p-4 text-sm"
        >
          {missing ? (
            <>
              <p className="font-medium">Conversation not found</p>
              <p className="mt-1 text-muted-foreground">
                It does not exist, or it is not yours. Choose another
                conversation.
              </p>
            </>
          ) : (
            <>
              <p className="font-medium">
                The conversation could not be loaded.
              </p>
              <Button
                variant="outline"
                size="sm"
                className="mt-3"
                onClick={() => void query.refetch()}
              >
                Try again
              </Button>
            </>
          )}
        </div>
      </Centered>
    );
  }

  return (
    <>
      <div
        ref={scroller}
        className="min-h-0 flex-1 overflow-y-auto"
        onScroll={(event) => {
          const element = event.currentTarget;
          following.current =
            element.scrollHeight - element.scrollTop - element.clientHeight <
            80;
        }}
      >
        <div className="mx-auto flex min-h-full w-full max-w-3xl flex-col px-4 py-6">
          {query.hasNextPage ? (
            <Button
              variant="outline"
              size="sm"
              className="mb-4 self-center"
              disabled={query.isFetchingNextPage}
              onClick={() => void query.fetchNextPage()}
            >
              {query.isFetchingNextPage ? "Loading…" : "Load older messages"}
            </Button>
          ) : null}
          {query.isFetchNextPageError ? (
            <p
              role="alert"
              className="mb-4 text-center text-xs text-destructive"
            >
              Older messages could not be loaded.
            </p>
          ) : null}
          {history.messages.length === 0 && state.phase === "idle" ? (
            <div className="flex flex-1 flex-col items-center justify-center text-center">
              <MessageSquareDashed
                aria-hidden="true"
                className="size-8 text-primary"
              />
              <p className="mt-3 font-medium">
                This conversation has no messages yet
              </p>
              <p className="mt-1 text-sm text-muted-foreground">
                Write a message below to start.
              </p>
            </div>
          ) : (
            <ol aria-label="Messages" className="space-y-6">
              {history.messages.map((message) => (
                <MessageItem
                  key={message.id}
                  message={message}
                  run={history.runs.get(message.run_id)}
                  usage={state.usageByRun[message.run_id]}
                />
              ))}
              <PendingExchange
                state={state}
                savedUser={savedFor(history.messages, state.runId, "user")}
                savedAnswer={savedFor(
                  history.messages,
                  state.runId,
                  "assistant",
                )}
                onRefresh={run.refresh}
              />
            </ol>
          )}
        </div>
      </div>
      <div className="shrink-0 px-4 pt-2 pb-4">
        <div className="mx-auto w-full max-w-3xl">
          <Composer client={client} choice={choice} run={run} />
        </div>
      </div>
    </>
  );
}

function Centered({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex min-h-0 flex-1 items-center justify-center overflow-y-auto p-6">
      {children}
    </div>
  );
}

/** Whether the saved history already holds this run's message of that role. */
function savedFor(
  messages: readonly { run_id: string; role: string }[],
  runId: string | null,
  role: "user" | "assistant",
): boolean {
  return (
    runId !== null &&
    messages.some((m) => m.run_id === runId && m.role === role)
  );
}
