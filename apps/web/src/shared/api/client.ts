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

/** Create a typed API client for public requests: no credentials are sent. */
export function createApiClient(options: ApiClientOptions = {}): ApiClient {
  const baseUrl = apiOrigin(options.baseUrl ?? defaultApiBaseUrl());
  return createClient<paths>(
    options.fetch === undefined
      ? { baseUrl }
      : { baseUrl, fetch: options.fetch },
  );
}

/**
 * Supplies an access token for one request (Task 2.4.3). The API layer knows
 * nothing about how it is obtained; the application passes the Auth0 SDK's
 * `getAccessTokenSilently`. It must reject when no token is available, with an
 * `AccessTokenError` when it can say whether interactive sign-in is required.
 */
export type AccessTokenProvider = () => Promise<string>;

/**
 * No access token could be obtained, so the request was not sent. The message
 * is fixed: no provider detail or token is ever included.
 */
export class AccessTokenError extends Error {
  override readonly name = "AccessTokenError";

  /** True when only an interactive sign-in can provide a new token. */
  readonly interactionRequired: boolean;

  constructor(interactionRequired: boolean) {
    super("No access token is available; the request was not sent");
    this.interactionRequired = interactionRequired;
  }
}

/**
 * The request's destination is not the client's API origin, so it was not
 * sent and no token was requested.
 */
export class UnexpectedDestinationError extends Error {
  override readonly name = "UnexpectedDestinationError";

  constructor() {
    super("Authenticated requests go only to the configured API origin");
  }
}

export interface AuthenticatedApiClientOptions extends ApiClientOptions {
  readonly getAccessToken: AccessTokenProvider;
  /**
   * The `Authorization` scheme: `Bearer` (default) for private access tokens,
   * `Demo` for demo session tokens (Block 2.5). The API accepts each scheme
   * only on its own endpoints.
   */
  readonly authorizationScheme?: "Bearer" | "Demo";
}

function throwIfAborted(signal: AbortSignal): void {
  if (signal.aborted) {
    throw signal.reason;
  }
}

/**
 * Create a typed API client for private requests (Task 2.4.3, ADR-0008).
 *
 * Each request obtains a token from `getAccessToken` just before it is sent and
 * carries it as `Authorization: Bearer`; nothing caches or stores the token.
 * Containment, checked on the final request openapi-fetch prepares (after any
 * per-request `baseUrl`, header or middleware):
 * - only requests to the client's API origin are sent; anything else rejects
 *   with `UnexpectedDestinationError` before a token is requested;
 * - redirects are refused (`redirect: "error"`), so the token never follows a
 *   redirect to another URL;
 * - a token-provider failure rejects with `AccessTokenError` and nothing is sent.
 *
 * Cancellation: an aborted signal, before or while the token is obtained,
 * rejects with the signal's reason (an `AbortError`) and nothing is sent; an
 * abort during the request rejects as `fetch` does. Network failures reject
 * with `fetch`'s `TypeError`. HTTP statuses are results, as for public calls.
 */
export function createAuthenticatedApiClient(
  options: AuthenticatedApiClientOptions,
): ApiClient {
  const origin = apiOrigin(options.baseUrl ?? defaultApiBaseUrl());
  const send: ApiFetch = options.fetch ?? ((...args) => fetch(...args));
  const { getAccessToken } = options;
  const scheme = options.authorizationScheme ?? "Bearer";

  const authenticatedFetch: ApiFetch = async (request, ...rest) => {
    if (new URL(request.url).origin !== origin) {
      throw new UnexpectedDestinationError();
    }
    throwIfAborted(request.signal);
    let token: string;
    try {
      token = await getAccessToken();
    } catch (error) {
      throw error instanceof AccessTokenError
        ? error
        : new AccessTokenError(false);
    }
    throwIfAborted(request.signal);
    const headers = new Headers(request.headers);
    headers.set("Authorization", `${scheme} ${token}`);
    return send(new Request(request, { headers, redirect: "error" }), ...rest);
  };

  return createClient<paths>({ baseUrl: origin, fetch: authenticatedFetch });
}
