/**
 * Typed HTTP client for the AI Engineering Lab API (Task 1.5.3, ADR-0004).
 *
 * A thin factory over openapi-fetch, typed with the generated `paths` of
 * `@aiel/api-contract`. Paths, methods, parameters, request bodies and response
 * bodies come from the contract; nothing here repeats them.
 *
 * URL mapping: the base URL is an origin only. The contract's paths are the
 * backend's real paths and already contain the API namespace (`/health` today,
 * `/api/v1/...` for the planned application API), so the final URL is
 * `<origin><contract path>` and the namespace is never added twice. By default
 * the origin is the page's own origin (same-origin API access): in development
 * Vite's proxy forwards exactly those paths to the local backend; in production
 * the hosting must route them to the API (Stage 10).
 *
 * Result semantics are openapi-fetch's own:
 * - HTTP success (2xx): `{ data, response }`;
 * - HTTP failure (any other status): `{ error, response }`, where `error` is the
 *   response body parsed as JSON, or its text when it is not JSON, and is typed
 *   from the error responses the contract declares. Responses the contract
 *   does not declare (a 404, a 500, a proxy's 502) can still occur at runtime:
 *   for `/health`, which declares none, `error` is typed `never` but may hold
 *   a body. Decide on `response.ok` and `response.status`, not on the type;
 * - transport failure (network error, aborted request): the returned promise
 *   rejects with the error from `fetch` (for an abort, the signal's reason).
 *
 * No runtime validation: TypeScript types describe the contract, but response
 * bodies are not validated against it at runtime. A 2xx body that is not valid
 * JSON makes the call reject.
 */
import type { paths } from "@aiel/api-contract";
import createClient, { type Client, type ClientOptions } from "openapi-fetch";

/** The typed API client. */
export type ApiClient = Client<paths>;

/** `fetch` as openapi-fetch calls it: with a prepared `Request`. */
export type ApiFetch = NonNullable<ClientOptions["fetch"]>;

export interface ApiClientOptions {
  /**
   * Absolute `http:` or `https:` origin of the API, for example
   * `http://localhost:5173`. A path, query or fragment is rejected, because
   * the contract's paths already contain the API namespace. Default: the
   * page's origin.
   */
  readonly baseUrl?: string;
  /** Replacement for the global `fetch`, for example a test double. */
  readonly fetch?: ApiFetch;
}

/** The default API origin: the origin of the current page (same-origin access). */
export function defaultApiBaseUrl(): string {
  return window.location.origin;
}

/**
 * Validate an API base URL and return its normalized origin. Error messages
 * never repeat the URL, which may come from untrusted configuration and may
 * contain credentials.
 */
function apiOrigin(baseUrl: string): string {
  let url: URL;
  try {
    url = new URL(baseUrl);
  } catch {
    throw new TypeError("API base URL must be an absolute URL");
  }
  if (url.protocol !== "http:" && url.protocol !== "https:") {
    throw new TypeError("API base URL must use http or https");
  }
  if (url.username !== "" || url.password !== "") {
    throw new TypeError("API base URL must not contain credentials");
  }
  if (url.pathname !== "/" || url.search !== "" || url.hash !== "") {
    throw new TypeError(
      "API base URL must be an origin without path, query or fragment " +
        "(the API paths come from the contract)",
    );
  }
  return url.origin;
}

/** Create a typed API client. */
export function createApiClient(options: ApiClientOptions = {}): ApiClient {
  const baseUrl = apiOrigin(options.baseUrl ?? defaultApiBaseUrl());
  return createClient<paths>(
    options.fetch === undefined
      ? { baseUrl }
      : { baseUrl, fetch: options.fetch },
  );
}
