// Public demo access in real Chromium against the production build (Block 2.5).
// The demo endpoints are answered by the test (the E2E API has no database);
// these tests check the browser side: an explicit start, the separate Demo
// credential, the demo indicator, ending, and no session after a reload.
// Backend storage and validation are covered by the API's own tests.
import { expect, test, type Request } from "@playwright/test";

const TOKEN = "SyntheticDemoToken_0123456789abcdefghijklmn";

test("enters and ends the public demo explicitly, without keeping it across reloads", async ({
  page,
}) => {
  const created: Request[] = [];
  const confirmed: Request[] = [];
  await page.route("**/api/v1/auth/demo-sessions", async (route, request) => {
    created.push(request);
    await route.fulfill({
      status: 201,
      json: { token: TOKEN, expires_at: "2099-01-01T00:00:00Z" },
    });
  });
  await page.route(
    "**/api/v1/auth/demo-sessions/current",
    async (route, request) => {
      confirmed.push(request);
      await route.fulfill({ json: { expires_at: "2099-01-01T00:00:00Z" } });
    },
  );

  await page.goto("/workspace");
  await expect(
    page.getByRole("heading", {
      level: 1,
      name: "Sign in to open your workspace",
    }),
  ).toBeVisible();
  expect(created).toHaveLength(0);

  await page.getByRole("button", { name: "Explore the demo" }).click();

  await expect(
    page.getByRole("heading", { level: 1, name: "Workspace" }),
  ).toBeVisible();
  const banner = page.getByRole("banner");
  await expect(banner.getByText("Demo", { exact: true })).toBeVisible();
  expect(created).toHaveLength(1);
  expect(await created[0]?.headerValue("authorization")).toBeNull();
  expect(await confirmed[0]?.headerValue("authorization")).toBe(
    `Demo ${TOKEN}`,
  );
  // The token is not kept in web storage, cookies or the address.
  const kept = await page.evaluate(() => ({
    local: Object.keys(window.localStorage),
    session: Object.keys(window.sessionStorage),
    cookie: document.cookie,
    url: window.location.href,
  }));
  expect(kept.local).toEqual([]);
  expect(kept.session).toEqual([]);
  expect(kept.cookie).not.toContain(TOKEN);
  expect(kept.url).not.toContain(TOKEN);

  await banner.getByRole("button", { name: "End demo" }).click();
  await expect(
    page.getByRole("heading", {
      level: 1,
      name: "Sign in to open your workspace",
    }),
  ).toBeVisible();

  // A reload starts signed out and creates no session by itself.
  await page.getByRole("button", { name: "Explore the demo" }).click();
  await expect(
    page.getByRole("heading", { level: 1, name: "Workspace" }),
  ).toBeVisible();
  await page.reload();
  await expect(
    page.getByRole("heading", {
      level: 1,
      name: "Sign in to open your workspace",
    }),
  ).toBeVisible();
  expect(created).toHaveLength(2);
});
