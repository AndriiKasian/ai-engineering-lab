/**
 * Type-level tests of the generated conversation contract (Task 3.8.1), checked
 * by `typecheck` (`tsc --noEmit`); nothing here runs. They import the package
 * through its public entry point, as a consumer would.
 */
import type { components, operations, paths } from "@aiel/api-contract";

type Equal<A, B> =
  (<T>() => T extends A ? 1 : 2) extends <T>() => T extends B ? 1 : 2 ? true : false;
type Expect<T extends true> = T;

type JsonResponse<
  O extends { responses: object },
  S extends keyof O["responses"],
> = O["responses"][S] extends { content: { "application/json": infer B } } ? B : never;

type Schemas = components["schemas"];
type ListConversations = operations["list_own_conversations_api_v1_conversations_get"];
type CreateConversation = operations["create_conversation_api_v1_conversations_post"];
type GetConversation =
  operations["get_own_conversation_api_v1_conversations__conversation_id__get"];

// The two conversation paths expose exactly the approved methods.
export type ConversationsPathOperations = Expect<
  Equal<
    NonNullable<paths["/api/v1/conversations"]["get"]> |
      NonNullable<paths["/api/v1/conversations"]["post"]>,
    ListConversations | CreateConversation
  >
>;
export type ConversationPathOperation = Expect<
  Equal<NonNullable<paths["/api/v1/conversations/{conversation_id}"]["get"]>, GetConversation>
>;

// Successful bodies are the published models.
export type CreatedBody = Expect<
  Equal<JsonResponse<CreateConversation, 201>, Schemas["ConversationView"]>
>;
export type PageBody = Expect<
  Equal<JsonResponse<ListConversations, 200>, Schemas["ConversationPage"]>
>;
export type DetailBody = Expect<
  Equal<JsonResponse<GetConversation, 200>, Schemas["ConversationDetail"]>
>;

// Chat errors use the envelope; not-found and rate limits are typed.
export type NotFoundBody = Expect<
  Equal<JsonResponse<GetConversation, 404>, Schemas["ChatErrorResponse"]>
>;
export type RateLimitedBody = Expect<
  Equal<JsonResponse<CreateConversation, 429>, Schemas["ChatErrorResponse"]>
>;

// Paging parameters are optional query parameters; the cursor is a string.
type ListQuery = NonNullable<ListConversations["parameters"]["query"]>;
export type ListQueryKeys = Expect<Equal<keyof ListQuery, "limit" | "cursor">>;
type DetailQuery = NonNullable<GetConversation["parameters"]["query"]>;
export type DetailQueryKeys = Expect<Equal<keyof DetailQuery, "limit" | "before">>;

// Message roles and statuses are closed sets.
export type MessageRole = Expect<Equal<Schemas["MessageView"]["role"], "user" | "assistant">>;
export type MessageStatus = Expect<
  Equal<Schemas["MessageView"]["status"], "complete" | "incomplete">
>;

// Creating a conversation takes no request body.
export type CreateHasNoBody = Expect<
  Equal<CreateConversation["requestBody"], never | undefined>
>;
