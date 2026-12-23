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

// Conversation management: rename (PATCH) and logical deletion (DELETE).
type RenameConversation =
  operations["rename_own_conversation_api_v1_conversations__conversation_id__patch"];
type DeleteConversation =
  operations["delete_own_conversation_api_v1_conversations__conversation_id__delete"];
export type ManagementOperations = Expect<
  Equal<
    NonNullable<paths["/api/v1/conversations/{conversation_id}"]["patch"]> |
      NonNullable<paths["/api/v1/conversations/{conversation_id}"]["delete"]>,
    RenameConversation | DeleteConversation
  >
>;
export type RenameBodyIsTheTitleOnly = Expect<
  Equal<Schemas["ConversationRename"], { title: string }>
>;
export type RenamedBody = Expect<
  Equal<JsonResponse<RenameConversation, 200>, Schemas["ConversationView"]>
>;
export type TitleIsNullableString = Expect<
  Equal<Schemas["ConversationView"]["title"], string | null>
>;
// Deletion answers 204 without a body, 404 for an unknown, foreign or deleted
// conversation and 409 while a run is active.
export type DeletedHasNoBody = Expect<
  Equal<keyof DeleteConversation["responses"] & (204 | 404 | 409), 204 | 404 | 409>
>;
export type DeleteNotFoundBody = Expect<
  Equal<JsonResponse<DeleteConversation, 404>, Schemas["ChatErrorResponse"]>
>;
export type DeleteConflictBody = Expect<
  Equal<JsonResponse<DeleteConversation, 409>, Schemas["ChatErrorResponse"]>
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

// --- run status and cancellation (Task 3.8.4) ----------------------------------

type GetRun = operations["get_own_run_api_v1_chat_runs__run_id__get"];
type CancelRun = operations["cancel_own_run_api_v1_chat_runs__run_id__cancel_post"];

export type RunStatusPathOperation = Expect<
  Equal<NonNullable<paths["/api/v1/chat/runs/{run_id}"]["get"]>, GetRun>
>;
export type RunCancelPathOperation = Expect<
  Equal<NonNullable<paths["/api/v1/chat/runs/{run_id}/cancel"]["post"]>, CancelRun>
>;
export type RunStatusBody = Expect<Equal<JsonResponse<GetRun, 200>, Schemas["RunStatusView"]>>;
// Cancellation is accepted, never created: 202, with the state it leaves.
export type RunCancelBody = Expect<Equal<JsonResponse<CancelRun, 202>, Schemas["RunCancelView"]>>;
export type RunCancelStatuses = Expect<
  Equal<keyof CancelRun["responses"] & number, 202 | 401 | 404 | 422 | 500 | 503>
>;
// Unknown and foreign runs are one and the same refusal.
export type RunNotFound = Expect<
  Equal<JsonResponse<GetRun, 404>, Schemas["ChatErrorResponse"]>
>;
// Usage may be unknown: null counts, never zero; the indicator is a plain boolean.
export type UsageIsNullable = Expect<
  Equal<Schemas["RunStatusView"]["usage"], Schemas["RunUsageView"] | null>
>;
export type UsageCountsAreNullable = Expect<
  Equal<Schemas["RunUsageView"]["input_tokens"], number | null>
>;
export type CostIndicator = Expect<
  Equal<Schemas["RunStatusView"]["cost_exceeded_reservation"], boolean>
>;
export type RunStatuses = Expect<
  Equal<
    Schemas["RunStatusView"]["status"],
    "admitted" | "streaming" | "completed" | "cancelled" | "failed"
  >
>;
// The assistant message is final or partial, never the user's.
export type RunMessage = Expect<
  Equal<Schemas["RunStatusView"]["message"], Schemas["MessageView"] | null>
>;

// --- the model catalog (Task 3.9.2 prerequisite) ----------------------------------

type ListModels = operations["list_models_api_v1_models_get"];

export type ModelsPathOperation = Expect<
  Equal<NonNullable<paths["/api/v1/models"]["get"]>, ListModels>
>;
export type ModelsPathHasOnlyGet = Expect<
  Equal<
    | NonNullable<paths["/api/v1/models"]["post"]>
    | NonNullable<paths["/api/v1/models"]["put"]>
    | NonNullable<paths["/api/v1/models"]["delete"]>,
    never
  >
>;
export type ModelsBody = Expect<Equal<JsonResponse<ListModels, 200>, Schemas["ModelCatalog"]>>;
// Availability is explicit, with a closed set of safe reasons.
export type ModelAvailability = Expect<Equal<Schemas["CatalogModel"]["available"], boolean>>;
export type ModelUnavailableReasons = Expect<
  Equal<
    Schemas["CatalogModel"]["unavailable_reason"],
    | "model_not_enabled"
    | "model_not_allowed"
    | "provider_not_approved_for_data"
    | "capability_missing"
    | "provider_not_configured"
    | null
  >
>;
export type ModelProviders = Expect<
  Equal<Schemas["CatalogModel"]["provider"], "openai" | "anthropic">
>;
// Only the safe, frontend-facing fields: no price, version or configuration.
export type ModelFields = Expect<
  Equal<
    keyof Schemas["CatalogModel"],
    | "key"
    | "provider"
    | "name"
    | "available"
    | "unavailable_reason"
    | "max_output_tokens"
    | "context_window_tokens"
  >
>;
export type CatalogFields = Expect<Equal<keyof Schemas["ModelCatalog"], "models" | "policies">>;
export type CatalogPolicies = Expect<
  Equal<
    Schemas["ModelCatalog"]["policies"][number],
    "rule.cost_first" | "rule.balanced" | "budget.aware"
  >
>;
