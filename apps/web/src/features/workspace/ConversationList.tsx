import { useInfiniteQuery } from "@tanstack/react-query";
import { LoaderCircle, MessagesSquare } from "lucide-react";
import { NavLink } from "react-router";

import type { ApiClient } from "@/shared/api";
import { Button } from "@/shared/ui/button";

import { formatDateTime } from "./format";
import { ConversationActions } from "./ConversationActions";
import { conversationsQuery, conversationTitle } from "./queries";
import { focusRing } from "./styles";

/** The caller's conversations, newest first, with keyset pagination. */
export function ConversationList({
  client,
  onNavigate,
}: {
  client: ApiClient;
  onNavigate?: () => void;
}) {
  const query = useInfiniteQuery(conversationsQuery(client));

  if (query.isPending) {
    return (
      <p
        role="status"
        className="flex items-center gap-2 px-1 text-sm text-muted-foreground"
      >
        <LoaderCircle
          aria-hidden="true"
          className="size-4 animate-spin text-primary"
        />
        Loading conversations…
      </p>
    );
  }
  if (query.data === undefined) {
    return (
      <div
        role="alert"
        className="rounded-lg border border-destructive/50 p-3 text-sm"
      >
        <p>The conversations could not be loaded.</p>
        <Button
          variant="outline"
          size="sm"
          className="mt-2"
          onClick={() => void query.refetch()}
        >
          Try again
        </Button>
      </div>
    );
  }

  const items = query.data.pages.flatMap((page) => page.items);
  if (items.length === 0) {
    return (
      <div className="flex flex-col items-center px-4 py-10 text-center">
        <MessagesSquare aria-hidden="true" className="size-6 text-primary" />
        <p className="mt-3 text-sm font-medium">No conversations yet</p>
        <p className="mt-1 text-xs text-muted-foreground">
          Create one to start. Conversations are private to you.
        </p>
      </div>
    );
  }
  return (
    <div>
      <ul aria-label="Conversations" className="space-y-0.5">
        {items.map((conversation) => (
          <li key={conversation.id} className="relative">
            <NavLink
              to={`/workspace/${conversation.id}`}
              onClick={onNavigate}
              className={({ isActive }) =>
                `flex items-center gap-3 rounded-lg py-2 pr-11 pl-3 text-sm transition-colors ${focusRing} ${
                  isActive
                    ? "bg-surface-elevated text-foreground"
                    : "text-muted-foreground hover:bg-surface hover:text-foreground"
                }`
              }
            >
              <MessagesSquare
                aria-hidden="true"
                className="size-4 shrink-0 text-primary-text"
              />
              <span className="min-w-0">
                <span className="block truncate font-medium">
                  {conversationTitle(conversation.title)}
                </span>
                <time
                  dateTime={conversation.created_at}
                  className="block truncate text-xs text-muted-foreground"
                >
                  {formatDateTime(conversation.created_at)}
                </time>
              </span>
            </NavLink>
            <div className="absolute inset-y-0 right-1 flex items-center">
              <ConversationActions
                client={client}
                conversationId={conversation.id}
                title={conversation.title}
              />
            </div>
          </li>
        ))}
      </ul>
      {query.hasNextPage ? (
        <Button
          variant="ghost"
          size="sm"
          className="mt-2 w-full text-muted-foreground"
          disabled={query.isFetchingNextPage}
          onClick={() => void query.fetchNextPage()}
        >
          {query.isFetchingNextPage ? "Loading…" : "Load more"}
        </Button>
      ) : null}
      {query.isFetchNextPageError ? (
        <p role="alert" className="mt-2 text-xs text-destructive">
          More conversations could not be loaded.
        </p>
      ) : null}
    </div>
  );
}
