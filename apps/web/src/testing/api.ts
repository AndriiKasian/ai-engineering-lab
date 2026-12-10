// Test-owned stand-in for the API behind the authenticated client (Task
// 2.4.3). Component tests replace the global fetch with `stubApi`, which
// records each request and answers from a handler; the default handler returns
// a synthetic application user for GET /api/v1/me. Never imported by
// application code; real API behavior is covered by the backend's tests.
import { vi } from "vitest";

export const SYNTHETIC_USER_ID = "00000000-0000-4000-8000-0000000000e2";

export type ApiHandler = (request: Request) => Response | Promise<Response>;

export function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

export const currentUserResponse: ApiHandler = () =>
  jsonResponse({ user_id: SYNTHETIC_USER_ID });

/** Replace the global fetch; returns the mock, which records the requests. */
export function stubApi(handler: ApiHandler = currentUserResponse) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    if (!(input instanceof Request)) {
      throw new TypeError("The API client always passes a Request");
    }
    return handler(input);
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}
