/**
 * Type-level tests of the generated conversation contract (Tasks 3.8.1 and
 * 3.8.3: the run stream), checked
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

// --- the run stream (Task 3.8.3) -------------------------------------------------

type CreateRun = operations["create_run_api_v1_conversations__conversation_id__runs_post"];

// The run path exposes exactly one method, with the approved request body.
export type RunPathOperation = Expect<
  Equal<NonNullable<paths["/api/v1/conversations/{conversation_id}/runs"]["post"]>, CreateRun>
>;
export type RunPathHasOnlyPost = Expect<
  Equal<
    | NonNullable<paths["/api/v1/conversations/{conversation_id}/runs"]["get"]>
    | NonNullable<paths["/api/v1/conversations/{conversation_id}/runs"]["put"]>
    | NonNullable<paths["/api/v1/conversations/{conversation_id}/runs"]["delete"]>,
    never
  >
>;
export type RunRequestBody = Expect<
  Equal<
    CreateRun["requestBody"]["content"]["application/json"],
    Schemas["RunCreateRequest"]
  >
>;

// The success response is a server-sent event stream, not JSON.
export type RunStreamMediaType = Expect<
  Equal<keyof CreateRun["responses"][200]["content"], "text/event-stream">
>;
// Its body is the named, typed event union (OpenAPI 3.1 has no itemSchema).
export type RunStreamBody = Expect<
  Equal<CreateRun["responses"][200]["content"]["text/event-stream"], Schemas["RunEventUnion"]>
>;

// Every refusal before the stream starts is a chat error envelope.
export type RunNotFoundBody = Expect<
  Equal<JsonResponse<CreateRun, 404>, Schemas["ChatErrorResponse"]>
>;
export type RunConflictBody = Expect<
  Equal<JsonResponse<CreateRun, 409>, Schemas["ChatErrorResponse"]>
>;
export type RunTooLargeBody = Expect<
  Equal<JsonResponse<CreateRun, 413>, Schemas["ChatErrorResponse"]>
>;
export type RunInvalidBody = Expect<
  Equal<JsonResponse<CreateRun, 422>, Schemas["ChatErrorResponse"]>
>;
export type RunRateLimitedBody = Expect<
  Equal<JsonResponse<CreateRun, 429>, Schemas["ChatErrorResponse"]>
>;

// The event union is closed and discriminated by `type`.
type RunEvent = Schemas["RunEventUnion"];
export type RunEventTypes = Expect<
  Equal<
    RunEvent["type"],
    | "run.started"
    | "message.delta"
    | "usage.updated"
    | "run.completed"
    | "run.cancelled"
    | "run.failed"
  >
>;
export type TerminalEventTypes = Expect<
  Equal<
    Extract<RunEvent, { type: "run.completed" | "run.cancelled" | "run.failed" }>["type"],
    "run.completed" | "run.cancelled" | "run.failed"
  >
>;
// Every event carries the run, its order and a time.
export type EnvelopeFields = Expect<
  Equal<
    Pick<RunEvent, "run_id" | "sequence" | "timestamp">,
    { run_id: string; sequence: number; timestamp: string }
  >
>;
// Deltas are text; their usage is marked provisional.
export type DeltaData = Expect<
  Equal<Extract<RunEvent, { type: "message.delta" }>["data"], { text: string }>
>;
export type UsageIsProvisional = Expect<
  Equal<Extract<RunEvent, { type: "usage.updated" }>["data"]["provisional"], true>
>;
// A cancelled run names why; partial text is an optional persisted message.
export type CancelCodes = Expect<
  Equal<
    Extract<RunEvent, { type: "run.cancelled" }>["data"]["code"],
    "cancel_requested" | "client_disconnected"
  >
>;
export type FinalMessageRole = Expect<Equal<Schemas["FinalMessage"]["role"], "assistant">>;
