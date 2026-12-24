import type { components } from "@aiel/api-contract";
import type { ClientPathsWithMethod } from "openapi-fetch";
import { describe, expect, expectTypeOf, it, vi } from "vitest";

import {
  createApiClient,
  defaultApiBaseUrl,
  type ApiClient,
  type ApiFetch,
} from "@/shared/api";

type HealthResponse = components["schemas"]["HealthResponse"];
type CurrentUserResponse = components["schemas"]["CurrentUserResponse"];

const API_ORIGIN = "http://api.test";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

/** A controlled fetch double that records the requests it receives. */
function fetchReturning(response: Response) {
  return vi.fn<ApiFetch>(() => Promise.resolve(response));
}

function onlyRequest(fetchMock: ReturnType<typeof vi.fn<ApiFetch>>): Request {
  expect(fetchMock).toHaveBeenCalledTimes(1);
  const request = fetchMock.mock.calls[0]?.[0];
  if (request === undefined) {
    throw new Error("fetch was not called with a request");
  }
  return request;
}

describe("createApiClient", () => {
  it("uses the page's origin by default (same-origin API access)", async () => {
    const fetchMock = fetchReturning(jsonResponse({ status: "ok" }));
    const client = createApiClient({ fetch: fetchMock });

    await client.GET("/health");

    expect(defaultApiBaseUrl()).toBe(window.location.origin);
    expect(onlyRequest(fetchMock).url).toBe(`${window.location.origin}/health`);
  });

  it("appends the contract path to a configured origin without adding a prefix", async () => {
    const fetchMock = fetchReturning(jsonResponse({ status: "ok" }));
    const client = createApiClient({
      baseUrl: `${API_ORIGIN}/`,
      fetch: fetchMock,
    });

    await client.GET("/health");

    expect(onlyRequest(fetchMock).url).toBe(`${API_ORIGIN}/health`);
  });

  it.each([
    ["a relative URL", "/api"],
    ["a URL without a scheme", "api.test"],
    ["a non-HTTP scheme", "ftp://api.test"],
    [
      "a path (the API namespace belongs to the contract paths)",
      `${API_ORIGIN}/api/v1`,
    ],
    ["a query", `${API_ORIGIN}/?debug=1`],
    ["a fragment", `${API_ORIGIN}/#x`],
    ["a user name", "http://user@api.test"],
    ["a user name and password", "http://user:s3cret-pw@api.test"],
    ["a password only", "http://:s3cret-pw@api.test"],
  ])("rejects a base URL with %s", (_case, baseUrl) => {
    expect(() => createApiClient({ baseUrl })).toThrow(TypeError);
  });

  it.each([
    "not a url s3cret-pw",
    "ftp://user:s3cret-pw@api.test",
    "http://user:s3cret-pw@api.test",
    "http://api.test/s3cret-pw?token=s3cret-pw",
  ])("never repeats the rejected base URL in the error: %s", (baseUrl) => {
    let message = "";
    try {
      createApiClient({ baseUrl });
    } catch (error) {
      message = error instanceof Error ? error.message : String(error);
    }
    expect(message).toMatch(/^API base URL must /);
    expect(message).not.toContain("s3cret-pw");
    expect(message).not.toContain("user");
    expect(message).not.toContain("api.test");
  });
});

describe("GET /health", () => {
  it("sends GET to /health with no body", async () => {
    const fetchMock = fetchReturning(jsonResponse({ status: "ok" }));
    const client = createApiClient({ baseUrl: API_ORIGIN, fetch: fetchMock });

    await client.GET("/health");

    const request = onlyRequest(fetchMock);
    expect(request.method).toBe("GET");
    expect(new URL(request.url).pathname).toBe("/health");
    expect(request.body).toBeNull();
  });

  it("returns the typed body of a successful response", async () => {
    const client = createApiClient({
      baseUrl: API_ORIGIN,
      fetch: fetchReturning(jsonResponse({ status: "ok" })),
    });

    const result = await client.GET("/health");

    expectTypeOf(result.data).toEqualTypeOf<HealthResponse | undefined>();
    expect(result.data).toEqual({ status: "ok" });
    expect(result.error).toBeUndefined();
    expect(result.response.status).toBe(200);
  });

  it("returns an unsuccessful HTTP response as error, without data", async () => {
    const client = createApiClient({
      baseUrl: API_ORIGIN,
      fetch: fetchReturning(
        jsonResponse({ detail: "Service Unavailable" }, 503),
      ),
    });

    const result = await client.GET("/health");

    expect(result.data).toBeUndefined();
    expect(result.error).toEqual({ detail: "Service Unavailable" });
    expect(result.response.ok).toBe(false);
    expect(result.response.status).toBe(503);
  });

  it("keeps a non-JSON error body as text", async () => {
    const client = createApiClient({
      baseUrl: API_ORIGIN,
      fetch: fetchReturning(new Response("Bad Gateway", { status: 502 })),
    });

    const result = await client.GET("/health");

    expect(result.data).toBeUndefined();
    expect(result.error).toBe("Bad Gateway");
    expect(result.response.status).toBe(502);
  });

  it("rejects with the transport error when fetch fails", async () => {
    const failure = new TypeError("Failed to fetch");
    const client = createApiClient({
      baseUrl: API_ORIGIN,
      fetch: vi.fn<ApiFetch>(() => Promise.reject(failure)),
    });

    await expect(client.GET("/health")).rejects.toBe(failure);
  });

  it("passes the AbortSignal to the request and rejects when aborted", async () => {
    const controller = new AbortController();
    // Behaves like fetch: settles only when the request's signal aborts.
    const fetchMock = vi.fn<ApiFetch>(
      (request) =>
        new Promise<Response>((_resolve, reject) => {
          request.signal.addEventListener("abort", () => {
            reject(request.signal.reason as Error);
          });
        }),
    );
    const client = createApiClient({ baseUrl: API_ORIGIN, fetch: fetchMock });

    const pending = client.GET("/health", { signal: controller.signal });
    await vi.waitFor(() => {
      expect(fetchMock).toHaveBeenCalledTimes(1);
    });
    expect(onlyRequest(fetchMock).signal.aborted).toBe(false);
    controller.abort();

    await expect(pending).rejects.toMatchObject({ name: "AbortError" });
    expect(onlyRequest(fetchMock).signal.aborted).toBe(true);
  });
});

describe("GET /api/v1/me", () => {
  const userId = "5d2f1a0e-7b3c-4e8a-9f61-2c4d8b7a6e10";

  it("sends GET to the namespaced path and returns the typed body", async () => {
    const fetchMock = fetchReturning(jsonResponse({ user_id: userId }));
    const client = createApiClient({ baseUrl: API_ORIGIN, fetch: fetchMock });

    const result = await client.GET("/api/v1/me");

    const request = onlyRequest(fetchMock);
    expect(request.method).toBe("GET");
    expect(request.url).toBe(`${API_ORIGIN}/api/v1/me`);
    expectTypeOf(result.data).toEqualTypeOf<CurrentUserResponse | undefined>();
    expectTypeOf<CurrentUserResponse>().toEqualTypeOf<{ user_id: string }>();
    expect(result.data).toEqual({ user_id: userId });
  });

  it("returns 401 as an error without data", async () => {
    const client = createApiClient({
      baseUrl: API_ORIGIN,
      fetch: fetchReturning(jsonResponse({ detail: "Not authenticated" }, 401)),
    });

    const result = await client.GET("/api/v1/me");

    expect(result.data).toBeUndefined();
    expect(result.error).toEqual({ detail: "Not authenticated" });
    expect(result.response.status).toBe(401);
  });
});

describe("compile-time contract", () => {
  it("accepts only contract paths and their defined methods", () => {
    const client: ApiClient = createApiClient({
      baseUrl: API_ORIGIN,
      fetch: fetchReturning(jsonResponse({ status: "ok" })),
    });

    // The paths each method accepts (the constraint of openapi-fetch's generic
    // methods; Parameters<> of them collapses once a path has required params).
    expectTypeOf<ClientPathsWithMethod<ApiClient, "get">>().toEqualTypeOf<
      | "/health"
      | "/api/v1/me"
      | "/api/v1/auth/demo-sessions/current"
      | "/api/v1/conversations"
      | "/api/v1/conversations/{conversation_id}"
      | "/api/v1/chat/runs/{run_id}"
      | "/api/v1/models"
      | "/api/v1/collections"
      | "/api/v1/collections/{collection_id}"
    >();
    expectTypeOf<ClientPathsWithMethod<ApiClient, "post">>().toEqualTypeOf<
      | "/api/v1/auth/demo-sessions"
      | "/api/v1/conversations"
      | "/api/v1/conversations/{conversation_id}/runs"
      | "/api/v1/chat/runs/{run_id}/cancel"
      | "/api/v1/collections"
    >();

    // Never called: these lines exist for the type checker only.
    const invalidCalls = [
      // @ts-expect-error "/unknown" is not a path of the contract.
      () => client.GET("/unknown"),
      // @ts-expect-error the namespace is part of the contract paths, not added by the client.
      () => client.GET("/api/v1/health"),
      // @ts-expect-error /health defines no POST operation.
      () => client.POST("/health"),
      // @ts-expect-error /health defines no DELETE operation.
      () => client.DELETE("/health"),
      // @ts-expect-error the client adds no namespace: "/me" is not a contract path.
      () => client.GET("/me"),
      // @ts-expect-error /api/v1/me defines no POST operation.
      () => client.POST("/api/v1/me"),
    ];
    expect(invalidCalls).toHaveLength(6);
  });
});
