// The Workspace layout in real Chromium against the production build (Task
// 3.9.2 visual refinement), at a desktop and a narrow width. The demo and the
// Workspace endpoints are answered by the test (the E2E API has no database);
// these tests check the browser side only: the full-size layout, independent
// scrolling, the composer anchored at the bottom, no horizontal overflow, and
// the model picker staying inside the viewport. Data is synthetic.
import { expect, test, type Page } from "@playwright/test";

const TOKEN = "SyntheticDemoToken_0123456789abcdefghijklmn";
const CONVERSATION = "11111111-1111-4111-8111-111111111111";

const CATALOG = {
  models: [
    {
      key: "openai:gpt-6-luna",
      provider: "openai",
      name: "gpt-6-luna",
      available: true,
      unavailable_reason: null,
      max_output_tokens: 512,
      context_window_tokens: 100000,
    },
    {
      key: "anthropic:claude-haiku-5-5",
      provider: "anthropic",
      name: "claude-haiku-5-5",
      available: false,
      unavailable_reason: "model_not_enabled",
      max_output_tokens: 512,
      context_window_tokens: 100000,
    },
  ],
  policies: ["rule.cost_first", "rule.balanced", "budget.aware"],
};

function history() {
  const messages = Array.from({ length: 40 }, (_, index) => {
    const user = index % 2 === 0;
    return {
      id: `00000000-0000-4000-8000-${String(index).padStart(12, "0")}`,
      run_id: "run-1",
      role: user ? "user" : "assistant",
      status: "complete",
      position: index + 1,
      content: user
        ? `Synthetic question number ${String(index + 1)} with a fairly long line of words to wrap around the narrow screen without breaking the layout at all`
        : `Synthetic answer number ${String(index + 1)}. ${"A long unbroken-looking sentence that keeps going. ".repeat(4)}Averyveryveryverylongwordthatcannotwrapnaturally_${"x".repeat(60)}`,
      created_at: "2026-12-22T10:00:00Z",
    };
  });
  return {
    conversation: { id: CONVERSATION, created_at: "2026-12-22T10:00:00Z" },
    messages,
    runs: [
      {
        id: "run-1",
        status: "completed",
        terminal_code: null,
        selection_mode: "manual",
        requested_model_key: "openai:gpt-6-luna",
        requested_policy: null,
        model_key: "openai:gpt-6-luna",
        routing_reason: "manual_selection",
        admitted_at: "2026-12-22T10:00:00Z",
        finished_at: "2026-12-22T10:00:05Z",
      },
    ],
    next_before: null,
  };
}

async function openWorkspace(page: Page) {
  await page.route("**/api/v1/auth/demo-sessions", (route) =>
    route.fulfill({
      status: 201,
      json: { token: TOKEN, expires_at: "2099-01-01T00:00:00Z" },
    }),
  );
  await page.route("**/api/v1/auth/demo-sessions/current", (route) =>
    route.fulfill({ json: { expires_at: "2099-01-01T00:00:00Z" } }),
  );
  await page.route("**/api/v1/models", (route) =>
    route.fulfill({ json: CATALOG }),
  );
  await page.route(/\/api\/v1\/conversations(\?.*)?$/, (route) =>
    route.fulfill({
      json: {
        items: [{ id: CONVERSATION, created_at: "2026-12-22T10:00:00Z" }],
        next_cursor: null,
      },
    }),
  );
  await page.route(`**/api/v1/conversations/${CONVERSATION}?*`, (route) =>
    route.fulfill({ json: history() }),
  );
  await page.goto(`/workspace/${CONVERSATION}`);
  await page.getByRole("button", { name: "Explore the demo" }).click();
  await expect(
    page.getByRole("heading", { level: 1, name: "Workspace" }),
  ).toBeVisible();
  await expect(page.getByRole("list", { name: "Messages" })).toBeVisible();
}

const sizes = [
  { name: "desktop", width: 1280, height: 800 },
  { name: "narrow", width: 390, height: 780 },
] as const;

for (const size of sizes) {
  test(`${size.name}: the Workspace fills the window, scrolls its history alone and keeps the composer at the bottom`, async ({
    page,
  }) => {
    await page.setViewportSize({ width: size.width, height: size.height });
    await openWorkspace(page);

    // No horizontal overflow anywhere, and the page itself does not scroll.
    const metrics = await page.evaluate(() => ({
      overflowX:
        document.documentElement.scrollWidth -
        document.documentElement.clientWidth,
      pageScrollable:
        document.documentElement.scrollHeight -
        document.documentElement.clientHeight,
    }));
    expect(metrics.overflowX).toBeLessThanOrEqual(0);
    expect(metrics.pageScrollable).toBeLessThanOrEqual(0);

    // The history scrolls on its own and opens at the newest message.
    const history = page
      .getByRole("list", { name: "Messages" })
      .locator("xpath=ancestor::div[contains(@class,'overflow-y-auto')][1]");
    const scroll = await history.evaluate((element) => ({
      scrollable: element.scrollHeight > element.clientHeight,
      atEnd:
        Math.abs(
          element.scrollHeight - element.clientHeight - element.scrollTop,
        ) < 2,
      overflowX: element.scrollWidth - element.clientWidth,
    }));
    expect(scroll.scrollable).toBe(true);
    expect(scroll.atEnd).toBe(true);
    expect(scroll.overflowX).toBeLessThanOrEqual(0);

    // The composer sits below the history, inside the window.
    const composer = await page
      .getByRole("form", { name: "Message composer" })
      .boundingBox();
    const historyBox = await history.boundingBox();
    expect(composer).not.toBeNull();
    expect(historyBox).not.toBeNull();
    expect((composer?.y ?? 0) + (composer?.height ?? 0)).toBeLessThanOrEqual(
      size.height + 1,
    );
    expect(composer?.y ?? 0).toBeGreaterThanOrEqual(
      (historyBox?.y ?? 0) + (historyBox?.height ?? 0) - 1,
    );

    // The window is used: on desktop the chat is wider than the old 6xl page.
    if (size.name === "desktop") {
      const panel = await page
        .getByRole("complementary", { name: "Conversations" })
        .boundingBox();
      expect(panel?.x ?? 1).toBeLessThanOrEqual(260); // beside the navigation
      const chat = await page
        .getByRole("region", { name: "Conversation" })
        .boundingBox();
      expect((chat?.x ?? 0) + (chat?.width ?? 0)).toBeGreaterThan(
        size.width - 4,
      );
    }
  });

  test(`${size.name}: the model picker opens inside the window and lists the catalog readably`, async ({
    page,
  }) => {
    await page.setViewportSize({ width: size.width, height: size.height });
    await openWorkspace(page);

    await page.getByRole("combobox", { name: "Model and routing" }).click();

    const listbox = page.getByRole("listbox");
    await expect(listbox).toBeVisible();
    const box = await listbox.boundingBox();
    expect(box?.x ?? -1).toBeGreaterThanOrEqual(0);
    expect((box?.x ?? 0) + (box?.width ?? 0)).toBeLessThanOrEqual(
      size.width + 1,
    );
    expect((box?.y ?? 0) + (box?.height ?? 0)).toBeLessThanOrEqual(
      size.height + 1,
    );
    await expect(
      listbox.getByRole("option", { name: /GPT-6 Luna/ }),
    ).toBeVisible();
    const haiku = listbox.getByRole("option", { name: "Claude Haiku 5.5" });
    await expect(haiku).toBeVisible();
    await expect(haiku).toContainText("Not available yet");
    await expect(haiku).toBeDisabled();
    await expect(
      listbox.getByRole("option", { name: /Cost optimized/ }),
    ).toBeVisible();
    await expect(listbox).not.toContainText(/rule\.|openai:|_/);

    await page.keyboard.press("Escape");
    await expect(listbox).toBeHidden();
  });
}

test("narrow: the conversations drawer opens from the header and selects a conversation", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 780 });
  await openWorkspace(page);

  await expect(
    page.getByRole("complementary", { name: "Conversations" }),
  ).toBeHidden();
  await page.getByRole("button", { name: "Conversations" }).click();
  const drawer = page.getByRole("dialog", { name: "Conversations" });
  await expect(drawer).toBeVisible();
  await drawer.getByRole("link").click();
  await expect(drawer).toBeHidden();
  await expect(page).toHaveURL(new RegExp(`/workspace/${CONVERSATION}$`));
});
