/**
 * Type-level tests of the generated contract, checked by `typecheck`
 * (`tsc --noEmit`); nothing here runs. They import the package through its
 * public entry point, as a consumer would. The helpers below are local to this
 * file and are not part of the package's public interface.
 */
import type { components, operations, paths } from "@aiel/api-contract";

type Equal<A, B> =
  (<T>() => T extends A ? 1 : 2) extends <T>() => T extends B ? 1 : 2 ? true : false;
type Expect<T extends true> = T;

type HttpMethod = "get" | "put" | "post" | "delete" | "options" | "head" | "patch" | "trace";

/**
 * Methods that a path actually defines. openapi-typescript lists unsupported
 * methods as optional `never` properties, so property existence alone is not
 * enough: a method counts only if its operation type is not `never`.
 */
type DefinedMethod<P extends keyof paths> = {
  [M in HttpMethod & keyof paths[P]]-?: [NonNullable<paths[P][M]>] extends [never] ? never : M;
}[HttpMethod & keyof paths[P]];

type Operation<P extends keyof paths, M extends DefinedMethod<P>> = NonNullable<paths[P][M]>;

type JsonResponse<
  O extends { responses: object },
  S extends keyof O["responses"],
> = O["responses"][S] extends { content: { "application/json": infer B } } ? B : never;

// Valid usage of the /health contract compiles.
export type HealthMethodsAreExactlyGet = Expect<Equal<DefinedMethod<"/health">, "get">>;
export type HealthGetIsTheNamedOperation = Expect<
  Equal<Operation<"/health", "get">, operations["get_health_health_get"]>
>;
export type HealthOkBody = JsonResponse<Operation<"/health", "get">, 200>;
export type HealthOkBodyIsHealthResponse = Expect<
  Equal<HealthOkBody, components["schemas"]["HealthResponse"]>
>;
export type HealthStatusIsOk = Expect<Equal<HealthOkBody["status"], "ok">>;
export const healthOk: HealthOkBody = { status: "ok" };

// An unknown path is rejected.
// @ts-expect-error -- "/unknown" is not a path of the contract.
export type UnknownPath = Operation<"/unknown", "get">;

// A method not defined for /health is rejected, although `post?: never` exists.
// @ts-expect-error -- /health defines no POST operation.
export type HealthPost = Operation<"/health", "post">;

// An undefined response status is rejected.
// @ts-expect-error -- GET /health defines no 404 response.
export type HealthNotFound = JsonResponse<Operation<"/health", "get">, 404>;

// A wrong response body is rejected.
// @ts-expect-error -- "error" is not a valid HealthResponse status.
export const healthWrongStatus: HealthOkBody = { status: "error" };
