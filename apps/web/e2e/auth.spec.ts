// Authentication in real Chromium against the production build (Task 2.4.2).
// The application and the official Auth0 SDK run unchanged; only the synthetic
// tenant on the reserved domain is simulated by the test (support/
// syntheticTenant.ts). No real tenant, credential or network access is used.
// GET /api/v1/me is answered by the test (support/syntheticApi.ts), because the
// real API does not trust synthetic tokens; these tests check the browser side.
import { expect, test } from "@playwright/test";

import {
  simulateCurrentUserApi,
  SYNTHETIC_USER_ID,
} from "./support/syntheticApi";
import { simulateTenant, TENANT_DOMAIN } from "./support/syntheticTenant";

test("signs in through Universal Login, shows the Workspace and signs out", async ({
  page,
}) => {
  const tenant = await simulateTenant(page);
  const api = await simulateCurrentUserApi(page);
  await page.goto("/workspace");
  await expect(
    page.getByRole("heading", {
      level: 1,
      name: "Sign in to open your workspace",
    }),
  ).toBeVisible();

  await page.getByRole("main").getByRole("button", { name: "Sign in" }).click();

  // Back from the tenant: the Workspace, without callback parameters.
  await expect(
    page.getByRole("heading", { level: 1, name: "Workspace" }),
  ).toBeVisible();
  await expect(page).toHaveURL(/\/workspace$/);
  // The application user was loaded with the SDK's access token, on the
  // application's own origin.
  expect(api.requests).toHaveLength(1);
  const [me] = api.requests;
  expect(new URL(me?.url() ?? "").origin).toBe(new URL(page.url()).origin);
  expect(await me?.headerValue("authorization")).toBe(
    "Bearer synthetic-access-token",
  );
  await expect(page.getByText(SYNTHETIC_USER_ID)).toHaveCount(0);
  const [authorize] = tenant.authorize;
  expect(authorize?.get("response_type")).toBe("code");
  expect(authorize?.get("code_challenge_method")).toBe("S256");
  expect(authorize?.get("scope")?.split(" ").sort()).toEqual([
    "offline_access",
    "openid",
  ]);
  // The token request carried the PKCE verifier (checked by the tenant).
  expect(tenant.token).toHaveLength(1);
  expect(tenant.token[0]?.get("grant_type")).toBe("authorization_code");

  // Tokens stay in memory: nothing in web storage after the login.
  const stored = await page.evaluate(() => ({
    local: Object.keys(window.localStorage),
    session: Object.keys(window.sessionStorage),
  }));
  expect(stored).toEqual({ local: [], session: [] });

  await page
    .getByRole("banner")
    .getByRole("button", { name: "Sign out" })
    .click();

  await expect(
    page.getByRole("heading", {
      level: 1,
      name: "Sign in to open your workspace",
    }),
  ).toBeVisible();
  expect(tenant.logout).toHaveLength(1);
  expect(tenant.logout[0]?.get("returnTo")).toBe(new URL(page.url()).origin);
});

test("after a reload without a tenant session, offers sign-in again", async ({
  page,
}) => {
  const tenant = await simulateTenant(page);
  const api = await simulateCurrentUserApi(page);
  await page.goto("/workspace");
  await page.getByRole("main").getByRole("button", { name: "Sign in" }).click();
  await expect(
    page.getByRole("heading", { level: 1, name: "Workspace" }),
  ).toBeVisible();

  await expect(page).toHaveURL(/\/workspace$/);

  // The reload clears the in-memory tokens; the SDK tries silent
  // authentication, and the simulated tenant answers login_required. The
  // consumed code left the address, so it is never exchanged again.
  await page.reload();

  await expect(
    page.getByRole("heading", {
      level: 1,
      name: "Sign in to open your workspace",
    }),
  ).toBeVisible();
  const silent = tenant.authorize.at(-1);
  expect(silent?.get("prompt")).toBe("none");
  expect(silent?.get("response_mode")).toBe("web_message");
  // No automatic redirect to Universal Login: still on the application.
  expect(new URL(page.url()).hostname).not.toBe(TENANT_DOMAIN);
  expect(
    tenant.authorize.filter((p) => p.get("prompt") !== "none"),
  ).toHaveLength(1);
  expect(tenant.token).toHaveLength(1);
  // Without a session no application user is requested.
  expect(api.requests).toHaveLength(1);
});

test("asks for a new sign-in when the API rejects the token, without redirecting", async ({
  page,
}) => {
  const tenant = await simulateTenant(page);
  const api = await simulateCurrentUserApi(page, [401]);
  await page.goto("/workspace");
  await page.getByRole("main").getByRole("button", { name: "Sign in" }).click();

  await expect(
    page.getByRole("heading", { level: 1, name: "Your session has expired" }),
  ).toBeVisible();
  await expect(page.getByText("No conversations yet")).toHaveCount(0);
  // Still on the application: no automatic login redirect, no retry.
  expect(new URL(page.url()).hostname).not.toBe(TENANT_DOMAIN);
  expect(tenant.authorize).toHaveLength(1);
  expect(api.requests).toHaveLength(1);

  // Explicit recovery: one interactive sign-in, then the Workspace.
  await page
    .getByRole("main")
    .getByRole("button", { name: "Sign in again" })
    .click();
  await expect(
    page.getByRole("heading", { level: 1, name: "Workspace" }),
  ).toBeVisible();
  expect(tenant.authorize).toHaveLength(2);
  expect(api.requests).toHaveLength(2);
});
