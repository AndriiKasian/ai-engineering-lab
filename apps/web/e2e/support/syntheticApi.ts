// Test-owned stand-in for GET /api/v1/me in the browser tests (Task 2.4.3).
//
// The E2E build's tokens come from the simulated synthetic tenant, which the
// real API (correctly) does not trust, and the test API has no database. So the
// browser tests answer this one endpoint themselves, to check what the
// application does: which request the real SDK and typed client send (bearer
// token, same origin) and how the interface reacts to the answer. This is not
// evidence of backend authentication, which the API's own unit and PostgreSQL
// integration tests cover with locally signed tokens.
import type { Page, Request } from "@playwright/test";

export const SYNTHETIC_USER_ID = "00000000-0000-4000-8000-0000000000e2";

export interface ApiLog {
  readonly requests: Request[];
}

/** Answer GET /api/v1/me with `status` (200: a synthetic user). */
export async function simulateCurrentUserApi(
  page: Page,
  statuses: number[] = [200],
): Promise<ApiLog> {
  const log: ApiLog = { requests: [] };
  await page.route("**/api/v1/me", async (route, request) => {
    log.requests.push(request);
    const status = statuses.shift() ?? 200;
    await route.fulfill(
      status === 200
        ? { json: { user_id: SYNTHETIC_USER_ID } }
        : { status, json: { detail: "Synthetic failure" } },
    );
  });
  return log;
}
