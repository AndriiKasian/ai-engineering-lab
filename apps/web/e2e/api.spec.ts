// Browser-to-API vertical slice (Task 1.7.2):
// real Chromium → the application's typed API client (src/shared/api, built on
// @aiel/api-contract and openapi-fetch) → Vite's same-origin development proxy →
// the real FastAPI application → the actual HTTP response. Nothing is mocked
// or intercepted. The servers are owned by playwright.config.ts.
//
// The browser imports the client module from the Vite development server, which
// compiles it from source on request. No test code or test route is added to
// the application, and nothing of this test is part of the production build.
import type { components } from "@aiel/api-contract";
import { expect, test } from "@playwright/test";

import type * as SharedApi from "../src/shared/api";

// The test-owned Vite development server (DEV_PORT in playwright.config.ts).
const DEV_URL = "http://127.0.0.1:4784";
// The public entry point of the shared API layer, as the browser requests it.
const SHARED_API_MODULE = "/src/shared/api/index.ts";

const EXPECTED: components["schemas"]["HealthResponse"] = { status: "ok" };

test("the typed client in the browser reaches the real API through the Vite proxy", async ({
  page,
}) => {
  await page.goto(`${DEV_URL}/`);

  const result = await page.evaluate(async (modulePath) => {
    const api = (await import(modulePath)) as typeof SharedApi;
    // Default configuration: the page's own origin, as in the application.
    const client = api.createApiClient();
    const { data, error, response } = await client.GET("/health");
    return {
      origin: window.location.origin,
      url: response.url,
      status: response.status,
      contentType: response.headers.get("content-type"),
      data: data ?? null,
      // Typed `never` for /health, but an undeclared error body can still occur.
      error: (error as unknown) ?? null,
    };
  }, SHARED_API_MODULE);

  expect(result).toEqual({
    origin: DEV_URL,
    url: `${DEV_URL}/health`,
    status: 200,
    contentType: "application/json",
    data: EXPECTED,
    error: null,
  });
});
