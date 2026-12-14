/**
 * Type-level tests of the generated demo session contract (Block 2.5), checked
 * by `typecheck` (`tsc --noEmit`); nothing here runs. Helpers are local to this
 * file, as in `health.contract.test.ts`.
 */
import type { components, paths } from "@aiel/api-contract";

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

type Create = Operation<"/api/v1/auth/demo-sessions", "post">;
type Current = Operation<"/api/v1/auth/demo-sessions/current", "get">;

// Creation is POST only, current session GET only.
export type CreateMethods = Expect<Equal<DefinedMethod<"/api/v1/auth/demo-sessions">, "post">>;
export type CurrentMethods = Expect<
  Equal<DefinedMethod<"/api/v1/auth/demo-sessions/current">, "get">
>;

// Creation answers 201 with the token (once) and its expiry; no request body.
export type CreateStatuses = Expect<Equal<keyof Create["responses"], 201 | 400 | 429 | 500>>;
// Shared issuance limit reached (Block 2.6): Retry-After in whole seconds, never stored.
export type LimitedRetryAfter = Expect<
  Equal<Create["responses"][429]["headers"]["Retry-After"], number>
>;
export type LimitedIsNeverStored = Expect<
  Equal<Create["responses"][429]["headers"]["Cache-Control"], "no-store">
>;
export type CreatedBody = Expect<
  Equal<JsonResponse<Create, 201>, components["schemas"]["DemoSessionCreatedResponse"]>
>;
export type CreatedFields = Expect<
  Equal<JsonResponse<Create, 201>, { token: string; expires_at: string }>
>;
export type CreateTakesNoBody = Expect<Equal<Create["requestBody"], undefined>>;

// The current session exposes only its expiry, never the token.
export type CurrentStatuses = Expect<Equal<keyof Current["responses"], 200 | 401 | 500>>;
export type CurrentBody = Expect<Equal<JsonResponse<Current, 200>, { expires_at: string }>>;
export type CurrentNeverStored = Expect<
  Equal<Current["responses"][200]["headers"]["Cache-Control"], "no-store">
>;

// @ts-expect-error -- the current session has no token field.
export const currentWithToken: JsonResponse<Current, 200> = { expires_at: "x", token: "y" };
