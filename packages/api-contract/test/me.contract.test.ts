/**
 * Type-level tests of the generated `GET /api/v1/me` contract (Task 2.3.3),
 * checked by `typecheck` (`tsc --noEmit`); nothing here runs. They import the
 * package through its public entry point, as a consumer would. The helpers are
 * local to this file, as in `health.contract.test.ts`.
 */
import type { components, operations, paths } from "@aiel/api-contract";

type Equal<A, B> =
  (<T>() => T extends A ? 1 : 2) extends <T>() => T extends B ? 1 : 2 ? true : false;
type Expect<T extends true> = T;

type HttpMethod = "get" | "put" | "post" | "delete" | "options" | "head" | "patch" | "trace";

type DefinedMethod<P extends keyof paths> = {
  [M in HttpMethod & keyof paths[P]]-?: [NonNullable<paths[P][M]>] extends [never] ? never : M;
}[HttpMethod & keyof paths[P]];

type Operation<P extends keyof paths, M extends DefinedMethod<P>> = NonNullable<paths[P][M]>;

type JsonResponse<
  O extends { responses: object },
  S extends keyof O["responses"],
> = O["responses"][S] extends { content: { "application/json": infer B } } ? B : never;

type MeGet = Operation<"/api/v1/me", "get">;
type MeOkBody = JsonResponse<MeGet, 200>;

// The contract's paths: the health check, the current user, the demo
// sessions (Block 2.5), the conversations (Task 3.8.1) and the run stream
// (Task 3.8.3) and the run status and cancel endpoints (Task 3.8.4).
export type ContractPaths = Expect<
  Equal<
    keyof paths,
    | "/api/v1/me"
    | "/health"
    | "/api/v1/auth/demo-sessions"
    | "/api/v1/auth/demo-sessions/current"
    | "/api/v1/collections"
    | "/api/v1/collections/{collection_id}"
    | "/api/v1/conversations"
    | "/api/v1/conversations/{conversation_id}"
    | "/api/v1/conversations/{conversation_id}/runs"
    | "/api/v1/chat/runs/{run_id}"
    | "/api/v1/chat/runs/{run_id}/cancel"
    | "/api/v1/models"
  >
>;

// Valid usage of the /api/v1/me contract compiles.
export type MeMethodsAreExactlyGet = Expect<Equal<DefinedMethod<"/api/v1/me">, "get">>;
export type MeGetIsTheNamedOperation = Expect<
  Equal<MeGet, operations["get_current_user_api_v1_me_get"]>
>;
export type MeOkBodyIsCurrentUserResponse = Expect<
  Equal<MeOkBody, components["schemas"]["CurrentUserResponse"]>
>;
// Only the internal user ID; a UUID is a string on the wire.
export type MeOkBodyHoldsOnlyTheUserId = Expect<Equal<MeOkBody, { user_id: string }>>;
export type MeDocumentedStatuses = Expect<Equal<keyof MeGet["responses"], 200 | 401 | 500 | 503>>;
export type MeOkIsNeverStored = Expect<
  Equal<MeGet["responses"][200]["headers"]["Cache-Control"], "no-store">
>;
export type MeUnauthorizedHasAChallenge = Expect<
  Equal<MeGet["responses"][401]["headers"]["WWW-Authenticate"], string>
>;
// The request takes no caller-supplied identity: no query, header or path fields.
export type MeTakesNoParameters = Expect<Equal<MeGet["parameters"]["query"], undefined>>;
export const meOk: MeOkBody = { user_id: "5d2f1a0e-7b3c-4e8a-9f61-2c4d8b7a6e10" };

// External identity fields are not part of the response.
// @ts-expect-error -- "sub" is not a CurrentUserResponse field.
export const meWithSubject: MeOkBody = { user_id: "x", sub: "auth0|someone" };

// A method not defined for /api/v1/me is rejected.
// @ts-expect-error -- /api/v1/me defines no POST operation.
export type MePost = Operation<"/api/v1/me", "post">;

// An undocumented status is rejected.
// @ts-expect-error -- GET /api/v1/me defines no 404 response.
export type MeNotFound = JsonResponse<MeGet, 404>;

// The namespace is part of the path.
// @ts-expect-error -- "/me" is not a path of the contract.
export type MeWithoutNamespace = Operation<"/me", "get">;
