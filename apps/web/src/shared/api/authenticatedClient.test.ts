// The authenticated API client (Task 2.4.3) with a controlled fetch double and
// token provider; no network, no identity provider.
import type { components } from "@aiel/api-contract";
import { describe, expect, expectTypeOf, it, vi } from "vitest";

import {
  AccessTokenError,
  createApiClient,
  createAuthenticatedApiClient,
  UnexpectedDestinationError,
  type ApiFetch,
} from "@/shared/api";

type CurrentUserResponse = components["schemas"]["CurrentUserResponse"];

const API_ORIGIN = "http://api.test";
const TOKEN = "synthetic-access-token";
const USER = { user_id: "00000000-0000-4000-8000-0000000000e2" };
// Synthetic marker in a provider error; it must never surface.
const MARKER = "Synthetic-Provider-Detail-8c41";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function setup(
  getAccessToken: () => Promise<string> = () => Promise.resolve(TOKEN),
  response: () => Response = () => jsonResponse(USER),
) {
  const fetchMock = vi.fn<ApiFetch>(() => Promise.resolve(response()));
  const tokenMock = vi.fn(getAccessToken);
  const client = createAuthenticatedApiClient({
    baseUrl: API_ORIGIN,
    fetch: fetchMock,
    getAccessToken: tokenMock,
  });
  return { client, fetchMock, tokenMock };
}

function onlyRequest(fetchMock: ReturnType<typeof vi.fn<ApiFetch>>): Request {
  expect(fetchMock).toHaveBeenCalledTimes(1);
  const request = fetchMock.mock.calls[0]?.[0];
  if (request === undefined) {
    throw new Error("fetch was not called with a request");
  }
  return request;
}

describe("public client", () => {
  it("never sends credentials", async () => {
    const fetchMock = vi.fn<ApiFetch>(() =>
      Promise.resolve(jsonResponse({ status: "ok" })),
    );
    const client = createApiClient({ baseUrl: API_ORIGIN, fetch: fetchMock });

    await client.GET("/health");

    expect(onlyRequest(fetchMock).headers.has("Authorization")).toBe(false);
  });
});

describe("authenticated client", () => {
  it("obtains a token per request and sends it as a bearer token", async () => {
    const { client, fetchMock, tokenMock } = setup();

    const result = await client.GET("/api/v1/me");

    expect(tokenMock).toHaveBeenCalledTimes(1);
    const request = onlyRequest(fetchMock);
    expect(request.url).toBe(`${API_ORIGIN}/api/v1/me`);
    expect(request.method).toBe("GET");
    expect(request.headers.get("Authorization")).toBe(`Bearer ${TOKEN}`);
    expect(request.redirect).toBe("error");
    expect(result.data).toEqual(USER);
    expectTypeOf(result.data).toEqualTypeOf<CurrentUserResponse | undefined>();
  });

  it("sends a demo session token with the Demo scheme when configured", async () => {
    const fetchMock = vi.fn<ApiFetch>(() =>
      Promise.resolve(jsonResponse({ expires_at: "2099-01-01T00:00:00Z" })),
    );
    const client = createAuthenticatedApiClient({
      baseUrl: API_ORIGIN,
      fetch: fetchMock,
      authorizationScheme: "Demo",
      getAccessToken: () => Promise.resolve(TOKEN),
    });

    await client.GET("/api/v1/auth/demo-sessions/current");

    expect(onlyRequest(fetchMock).headers.get("Authorization")).toBe(
      `Demo ${TOKEN}`,
    );
  });

  it("obtains a new token for every request instead of caching one", async () => {
    const tokens = ["token-1", "token-2"];
    const { client, fetchMock } = setup(() =>
      Promise.resolve(tokens.shift() ?? "unexpected"),
    );

    await client.GET("/api/v1/me");
    await client.GET("/api/v1/me");

    const headers = fetchMock.mock.calls.map(([request]) =>
      request.headers.get("Authorization"),
    );
    expect(headers).toEqual(["Bearer token-1", "Bearer token-2"]);
  });

  it("replaces a caller-supplied Authorization header", async () => {
    const { client, fetchMock } = setup();

    await client.GET("/api/v1/me", {
      headers: { Authorization: "Bearer caller-supplied" },
    });

    expect(onlyRequest(fetchMock).headers.get("Authorization")).toBe(
      `Bearer ${TOKEN}`,
    );
  });

  it("sends nothing when no token can be obtained, without provider details", async () => {
    const { client, fetchMock } = setup(() =>
      Promise.reject(new Error(MARKER)),
    );

    const failure = await client
      .GET("/api/v1/me")
      .catch((error: unknown) => error);

    expect(failure).toBeInstanceOf(AccessTokenError);
    expect((failure as AccessTokenError).interactionRequired).toBe(false);
    expect(String(failure)).not.toContain(MARKER);
    expect((failure as Error).cause).toBeUndefined();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("passes an interaction-required classification through", async () => {
    const { client, fetchMock } = setup(() =>
      Promise.reject(new AccessTokenError(true)),
    );

    await expect(client.GET("/api/v1/me")).rejects.toMatchObject({
      name: "AccessTokenError",
      interactionRequired: true,
    });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it.each([
    "https://attacker.example",
    "http://api.test:8080",
    "https://api.test",
  ])(
    "never sends a token to another origin (%s) and requests none",
    async (baseUrl) => {
      const { client, fetchMock, tokenMock } = setup();

      await expect(
        client.GET("/api/v1/me", { baseUrl }),
      ).rejects.toBeInstanceOf(UnexpectedDestinationError);
      expect(tokenMock).not.toHaveBeenCalled();
      expect(fetchMock).not.toHaveBeenCalled();
    },
  );

  it("checks the final request, after middleware changed its destination", async () => {
    const { client, fetchMock, tokenMock } = setup();
    client.use({
      onRequest: ({ request }) =>
        new Request("https://attacker.example/api/v1/me", request),
    });

    await expect(client.GET("/api/v1/me")).rejects.toBeInstanceOf(
      UnexpectedDestinationError,
    );
    expect(tokenMock).not.toHaveBeenCalled();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("validates its API origin like the public client", () => {
    expect(() =>
      createAuthenticatedApiClient({
        baseUrl: "http://api.test/api",
        getAccessToken: () => Promise.resolve(TOKEN),
      }),
    ).toThrow(TypeError);
  });

  it("returns HTTP failures as results and does not retry", async () => {
    const { client, fetchMock, tokenMock } = setup(undefined, () =>
      jsonResponse({ detail: "Invalid access token" }, 401),
    );

    const result = await client.GET("/api/v1/me");

    expect(result.response.status).toBe(401);
    expect(result.data).toBeUndefined();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(tokenMock).toHaveBeenCalledTimes(1);
  });

  it("rejects a network failure with fetch's TypeError", async () => {
    const failure = new TypeError("Failed to fetch");
    const fetchMock = vi.fn<ApiFetch>(() => Promise.reject(failure));
    const client = createAuthenticatedApiClient({
      baseUrl: API_ORIGIN,
      fetch: fetchMock,
      getAccessToken: () => Promise.resolve(TOKEN),
    });

    await expect(client.GET("/api/v1/me")).rejects.toBe(failure);
  });

  it("does not request a token for an already aborted request", async () => {
    const { client, fetchMock, tokenMock } = setup();
    const controller = new AbortController();
    controller.abort();

    await expect(
      client.GET("/api/v1/me", { signal: controller.signal }),
    ).rejects.toMatchObject({ name: "AbortError" });
    expect(tokenMock).not.toHaveBeenCalled();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("sends nothing when aborted while the token is obtained", async () => {
    const controller = new AbortController();
    let resolveToken: (value: string) => void = () => undefined;
    const tokenPromise = new Promise<string>((resolve) => {
      resolveToken = resolve;
    });
    const { client, fetchMock, tokenMock } = setup(() => tokenPromise);

    const pending = client.GET("/api/v1/me", { signal: controller.signal });
    await vi.waitFor(() => {
      expect(tokenMock).toHaveBeenCalledTimes(1);
    });
    controller.abort();
    resolveToken(TOKEN);

    await expect(pending).rejects.toMatchObject({ name: "AbortError" });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("passes the AbortSignal to the request", async () => {
    const { client, fetchMock } = setup();
    const controller = new AbortController();

    await client.GET("/api/v1/me", { signal: controller.signal });
    controller.abort();

    expect(onlyRequest(fetchMock).signal.aborted).toBe(true);
  });
});
