import type { components } from "@aiel/api-contract";
import {
  infiniteQueryOptions,
  queryOptions,
  type QueryClient,
} from "@tanstack/react-query";

import type { ApiClient } from "@/shared/api";

// Server state of the Workspace (Task 3.9.2). The cache belongs to one session
// identity (`QueryProvider`), so no key carries the user; every function takes
// the client of the current identity.

type Schemas = components["schemas"];
export type ConversationView = Schemas["ConversationView"];
export type ConversationDetail = Schemas["ConversationDetail"];
export type MessageView = Schemas["MessageView"];
export type RunSummary = Schemas["RunSummary"];
export type CatalogModel = Schemas["CatalogModel"];
export type ModelCatalog = Schemas["ModelCatalog"];

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Whether an address segment can name a conversation (the API's IDs are UUIDs). */
export function isConversationId(value: string): boolean {
  return UUID.test(value);
}

export const CONVERSATION_PAGE_SIZE = 20;
export const MESSAGE_PAGE_SIZE = 50;

/** A request the API answered with an error status. */
export class ApiRequestError extends Error {
  readonly status: number;
  /** Seconds the API asks the caller to wait (`Retry-After`), if it said so. */
  readonly retryAfter: number | null;

  constructor(status: number, retryAfter: number | null = null) {
    super(`The API answered ${String(status)}`);
    this.name = "ApiRequestError";
    this.status = status;
    this.retryAfter = retryAfter;
  }
}

function retryAfterSeconds(response: Response): number | null {
  const value = Number(response.headers.get("Retry-After"));
  return Number.isInteger(value) && value > 0 ? value : null;
}

function failure(response: Response): ApiRequestError {
  return new ApiRequestError(response.status, retryAfterSeconds(response));
}

export const workspaceKeys = {
  all: ["workspace"] as const,
  conversations: ["workspace", "conversations"] as const,
  conversation: (id: string) => ["workspace", "conversation", id] as const,
  models: ["workspace", "models"] as const,
};

/** The caller's conversations, newest first, in keyset pages. */
export function conversationsQuery(client: ApiClient) {
  return infiniteQueryOptions({
    queryKey: workspaceKeys.conversations,
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ pageParam, signal }) => {
      const { data, response } = await client.GET("/api/v1/conversations", {
        params: {
          query: {
            limit: CONVERSATION_PAGE_SIZE,
            ...(pageParam === undefined ? {} : { cursor: pageParam }),
          },
        },
        signal,
      });
      if (data === undefined) throw failure(response);
      return data;
    },
    getNextPageParam: (page) => page.next_cursor ?? undefined,
  });
}

/**
 * One conversation with its messages: the newest page first, older pages on
 * request (`before` is a message position; each page is oldest first).
 */
export function conversationQuery(client: ApiClient, conversationId: string) {
  return infiniteQueryOptions({
    queryKey: workspaceKeys.conversation(conversationId),
    initialPageParam: undefined as number | undefined,
    queryFn: async ({ pageParam, signal }) => {
      const { data, response } = await client.GET(
        "/api/v1/conversations/{conversation_id}",
        {
          params: {
            path: { conversation_id: conversationId },
            query: {
              limit: MESSAGE_PAGE_SIZE,
              ...(pageParam === undefined ? {} : { before: pageParam }),
            },
          },
          signal,
        },
      );
      if (data === undefined) throw failure(response);
      return data;
    },
    getNextPageParam: (page) => page.next_before ?? undefined,
  });
}

/** The models and routing policies the caller may select, with availability. */
export function modelsQuery(client: ApiClient) {
  return queryOptions({
    queryKey: workspaceKeys.models,
    queryFn: async ({ signal }) => {
      const { data, response } = await client.GET("/api/v1/models", {
        signal,
      });
      if (data === undefined) throw failure(response);
      return data;
    },
  });
}

/** Create a conversation (consumes one unit of the caller's creation quota). */
export async function createConversation(
  client: ApiClient,
): Promise<ConversationView> {
  const { data, response } = await client.POST("/api/v1/conversations");
  if (data === undefined) throw failure(response);
  return data;
}

/** The label of a conversation that has no saved title. */
export const DEFAULT_CONVERSATION_TITLE = "Conversation";
/** The longest title the API accepts, in characters. */
export const MAX_TITLE_LENGTH = 100;

/** The title to show: the saved one, or the default label. */
export function conversationTitle(title: string | null | undefined): string {
  return title ?? DEFAULT_CONVERSATION_TITLE;
}

/** Save a title (the API trims it and rejects a blank or too long one). */
export async function renameConversation(
  client: ApiClient,
  conversationId: string,
  title: string,
): Promise<ConversationView> {
  const { data, response } = await client.PATCH(
    "/api/v1/conversations/{conversation_id}",
    { params: { path: { conversation_id: conversationId } }, body: { title } },
  );
  if (data === undefined) throw failure(response);
  return data;
}

/**
 * Remove a conversation from the workspace (logical deletion; `409` while a run
 * is active). `404` means it is already gone, which is the state wanted.
 */
export async function deleteConversation(
  client: ApiClient,
  conversationId: string,
): Promise<void> {
  const { response } = await client.DELETE(
    "/api/v1/conversations/{conversation_id}",
    { params: { path: { conversation_id: conversationId } } },
  );
  if (!response.ok && response.status !== 404) throw failure(response);
}

export function invalidateConversations(queryClient: QueryClient) {
  return queryClient.invalidateQueries({
    queryKey: workspaceKeys.conversations,
  });
}

/** The pages of a conversation as one history, oldest message first. */
export function historyOf(pages: readonly ConversationDetail[]): {
  messages: MessageView[];
  runs: Map<string, RunSummary>;
} {
  // `pages[0]` is the newest page; later pages are older.
  const messages = [...pages].reverse().flatMap((page) => page.messages);
  const runs = new Map<string, RunSummary>();
  for (const page of pages) {
    for (const run of page.runs) runs.set(run.id, run);
  }
  return { messages, runs };
}
