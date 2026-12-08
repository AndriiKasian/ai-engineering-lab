// Browser smoke tests of the application shell (Task 1.6.2) in real Chromium,
// against the production build. The detailed behavior is covered by the
// component tests (src/app/*.test.tsx); these confirm that the built
// application routes, renders and responds in a browser.
import { expect, test } from "@playwright/test";

const UNAVAILABLE = [
  "Documents & Collections",
  "Agent Research",
  "Evaluations",
];

test("redirects / to the Workspace inside the application shell", async ({
  page,
}) => {
  await page.goto("/");

  await expect(page).toHaveURL(/\/workspace$/);
  await expect(page.getByRole("banner")).toBeVisible();
  await expect(page.getByRole("main")).toBeVisible();
  await expect(
    page.getByRole("heading", { level: 1, name: "Workspace" }),
  ).toBeVisible();

  const nav = page.getByRole("navigation", { name: "Primary" });
  await expect(nav.getByRole("link", { name: "Workspace" })).toHaveAttribute(
    "aria-current",
    "page",
  );
});

test("keeps unavailable sections non-interactive", async ({ page }) => {
  await page.goto("/workspace");
  const nav = page.getByRole("navigation", { name: "Primary" });

  for (const label of UNAVAILABLE) {
    const entry = nav.getByRole("link", { name: `${label} Coming soon` });
    await expect(entry).toHaveAttribute("aria-disabled", "true");
    await expect(entry).not.toHaveAttribute("href");
    // A real mouse click does not navigate. `force` skips Playwright's wait
    // for an enabled element, which an aria-disabled entry never becomes.
    await entry.click({ force: true });
    await expect(page).toHaveURL(/\/workspace$/);
  }

  // Fresh page, so that keyboard focus starts at the top of the document.
  await page.goto("/workspace");
  // Keyboard: Tab reaches the skip link, the sidebar toggle and the Workspace
  // link, then leaves the page; it never focuses an unavailable entry.
  const focused: string[] = [];
  for (let step = 0; step < 4; step += 1) {
    await page.keyboard.press("Tab");
    focused.push(
      await page.evaluate(() => {
        const element = document.activeElement;
        if (element === null || element === document.body) return "(page)";
        if (element.getAttribute("aria-disabled") === "true")
          return "(unavailable)";
        return element.getAttribute("aria-label") ?? element.textContent.trim();
      }),
    );
  }
  expect(focused).toEqual([
    "Skip to main content",
    "Toggle sidebar",
    "Workspace",
    "(page)",
  ]);
});

test("shows Not Found inside the shell and links back to the Workspace", async ({
  page,
}) => {
  await page.goto("/no/such/page");

  await expect(
    page.getByRole("heading", { level: 1, name: "Page not found" }),
  ).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Primary" })).toBeVisible();

  await page.getByRole("link", { name: "Go to the workspace" }).click();
  await expect(page).toHaveURL(/\/workspace$/);
  await expect(
    page.getByRole("heading", { level: 1, name: "Workspace" }),
  ).toBeVisible();
});

test.describe("mobile viewport", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("opens and closes the navigation drawer", async ({ page }) => {
    await page.goto("/workspace");
    const trigger = page.getByRole("button", { name: "Open navigation" });
    await expect(trigger).toBeVisible();

    await trigger.click();
    const drawer = page.getByRole("dialog", { name: "Navigation" });
    await expect(drawer).toBeVisible();
    await expect(drawer.getByRole("link", { name: "Workspace" })).toBeVisible();

    await page.keyboard.press("Escape");
    await expect(drawer).toBeHidden();
    await expect(trigger).toBeFocused();
  });
});
