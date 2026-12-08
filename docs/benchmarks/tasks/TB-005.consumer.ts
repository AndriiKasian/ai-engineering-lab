// TB-005 frozen consumer type test (developer tooling; never part of the measured
// implementation). TB-005.acceptance.sh copies it into a disposable copy of the
// benchmark worktree at apps/web/src/__tb005_acceptance__/ and type-checks it with
// the apps/web compiler settings (tsconfig.app.json: strict, exactOptionalPropertyTypes,
// noUncheckedIndexedAccess). It imports the package by name, so it also verifies the
// workspace dependency and the package's "exports".
//
// Every @ts-expect-error must be used: an unused directive is itself an error
// (TS2578), so each invalid case is required to be rejected.
import type { components, operations, paths } from "@aiel/api-contract";

type HttpMethod =
  | "get"
  | "put"
  | "post"
  | "delete"
  | "options"
  | "head"
  | "patch"
  | "trace";

// Methods defined for a path. openapi-typescript lists every HTTP method on a path
// item and marks unsupported ones as optional `never`; with optional properties the
// indexed type is `undefined`, so both are excluded.
type DefinedMethod<P extends keyof paths> = {
  [M in Extract<keyof paths[P], HttpMethod>]-?: [
    Exclude<paths[P][M], undefined>,
  ] extends [never]
    ? never
    : M;
}[Extract<keyof paths[P], HttpMethod>];

type HealthGet = paths["/health"]["get"];
type HealthBody = HealthGet["responses"][200]["content"]["application/json"];

// Valid usage.
export const body: HealthBody = { status: "ok" };
export const component: components["schemas"]["HealthResponse"] = body;
export const viaOperation: operations[keyof operations]["responses"][200]["content"]["application/json"] =
  body;
export const method: DefinedMethod<"/health"> = "get";
export function statusOf(response: HealthBody): "ok" {
  return response.status;
}

// Unknown path.
// @ts-expect-error "/unknown" is not a path of the contract
export type UnknownPath = paths["/unknown"];

// Methods not defined for /health.
// @ts-expect-error POST is not defined for /health
export const post: DefinedMethod<"/health"> = "post";
// @ts-expect-error DELETE is not defined for /health
export const remove: DefinedMethod<"/health"> = "delete";
// @ts-expect-error not an HTTP method
export const parameters: DefinedMethod<"/health"> = "parameters";

// Undefined response status.
// @ts-expect-error 404 is not a documented response of GET /health
export type NotFound = HealthGet["responses"][404];

// Wrong response bodies.
// @ts-expect-error status is the literal "ok"
export const wrongLiteral: HealthBody = { status: "down" };
// @ts-expect-error status is a string literal, not a number
export const wrongType: HealthBody = { status: 1 };
// @ts-expect-error status is required
export const missing: HealthBody = {};
// @ts-expect-error additional properties are not part of the contract
export const extra: HealthBody = { status: "ok", detail: "x" };
