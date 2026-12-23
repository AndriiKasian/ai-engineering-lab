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

interface Opened {
  /** Replace what the conversation read answers (as after a run is saved). */
  setDetail: (detail: unknown) => void;
  /** Requests that reached the (test-owned) cancel endpoint. */
  cancelRequests: () => number;
  /** The title the test-owned API holds, and whether it was deleted. */
  state: () => { title: string | null; deleted: boolean };
}

async function openWorkspace(
  page: Page,
  options: { detail?: unknown; messages?: boolean } = {},
): Promise<Opened> {
  let detail: unknown = options.detail ?? history();
  let cancels = 0;
  // Conversation management: the test-owned API keeps one title and one flag.
  const managed = { title: null as string | null, deleted: false };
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
        items: managed.deleted
          ? []
          : [
              {
                id: CONVERSATION,
                created_at: "2026-12-22T10:00:00Z",
                title: managed.title,
              },
            ],
        next_cursor: null,
      },
    }),
  );
  await page.route(`**/api/v1/conversations/${CONVERSATION}?*`, (route) => {
    const body = detail as { conversation: object };
    return route.fulfill({
      json: {
        ...body,
        conversation: { ...body.conversation, title: managed.title },
      },
    });
  });
  await page.route(
    `**/api/v1/conversations/${CONVERSATION}`,
    (route, request) => {
      if (request.method() === "PATCH") {
        managed.title = (request.postDataJSON() as { title: string }).title;
        return route.fulfill({
          json: {
            id: CONVERSATION,
            created_at: "2026-12-22T10:00:00Z",
            title: managed.title,
          },
        });
      }
      if (request.method() === "DELETE") {
        managed.deleted = true;
        return route.fulfill({ status: 204 });
      }
      return route.fallback();
    },
  );
  await page.route("**/api/v1/chat/runs/*/cancel", (route) => {
    cancels++;
    return route.fulfill({
      status: 202,
      json: { run_id: RUN_ID, status: "streaming", cancel_requested: true },
    });
  });
  await page.goto(`/workspace/${CONVERSATION}`);
  await page.getByRole("button", { name: "Explore the demo" }).click();
  await expect(
    page.getByRole("heading", { level: 1, name: "Workspace" }),
  ).toBeVisible();
  if (options.messages ?? true) {
    await expect(page.getByRole("list", { name: "Messages" })).toBeVisible();
  }
  return {
    setDetail: (next) => {
      detail = next;
    },
    cancelRequests: () => cancels,
    state: () => ({ ...managed }),
  };
}

const RUN_ID = "44444444-4444-4444-8444-444444444444";
const WHEN = "2026-12-23T10:00:00Z";

/** The conversation as the API saves it after a run. */
function saved(user: string, answer: string, answerStatus = "complete") {
  return {
    conversation: { id: CONVERSATION, created_at: WHEN },
    messages: [
      {
        id: "66666666-6666-4666-8666-666666666666",
        run_id: RUN_ID,
        role: "user",
        status: "complete",
        position: 1,
        content: user,
        created_at: WHEN,
      },
      {
        id: "55555555-5555-4555-8555-555555555555",
        run_id: RUN_ID,
        role: "assistant",
        status: answerStatus,
        position: 2,
        content: answer,
        created_at: WHEN,
      },
    ],
    runs: [
      {
        id: RUN_ID,
        status: answerStatus === "complete" ? "completed" : "cancelled",
        terminal_code: answerStatus === "complete" ? null : "cancel_requested",
        selection_mode: "manual",
        requested_model_key: "openai:gpt-6-luna",
        requested_policy: null,
        model_key: "openai:gpt-6-luna",
        routing_reason: "manual_selection",
        admitted_at: WHEN,
        finished_at: WHEN,
      },
    ],
    next_before: null,
  };
}

/**
 * Replace the run response with a stream the test feeds by hand, in the page.
 * Everything else still goes through the page's routes. The response body is a
 * real `ReadableStream` read by the application's real parser in Chromium, so
 * text can be seen before the stream ends; it is not a network stream (a
 * Playwright route cannot stream), so it says nothing about proxies or
 * buffering between the browser and the API.
 */
async function installRunFeed(page: Page) {
  await page.addInitScript(() => {
    interface Feed {
      push: (text: string) => void;
      close: () => void;
      requests: number;
    }
    const feed: Feed = {
      push: () => undefined,
      close: () => undefined,
      requests: 0,
    };
    Object.defineProperty(window, "__runFeed", { value: feed });
    const original = window.fetch.bind(window);
    window.fetch = (input, init) => {
      const request =
        input instanceof Request ? input : new Request(input, init);
      if (
        request.method === "POST" &&
        new URL(request.url).pathname.endsWith("/runs")
      ) {
        feed.requests++;
        const encoder = new TextEncoder();
        const stream = new ReadableStream<Uint8Array>({
          start(controller) {
            feed.push = (text) => {
              controller.enqueue(encoder.encode(text));
            };
            feed.close = () => {
              controller.close();
            };
            request.signal.addEventListener("abort", () => {
              controller.error(new DOMException("aborted", "AbortError"));
            });
          },
        });
        return Promise.resolve(
          new Response(stream, {
            status: 200,
            headers: { "Content-Type": "text/event-stream" },
          }),
        );
      }
      return original(input, init);
    };
  });
}

/** One SSE frame of the run's stream, as the server writes it. */
function frame(sequence: number, type: string, data: unknown): string {
  return `event: ${type}\ndata: ${JSON.stringify({
    run_id: RUN_ID,
    sequence,
    timestamp: WHEN,
    type,
    data,
  })}\n\n`;
}

const STARTED = frame(1, "run.started", {
  model_key: "openai:gpt-6-luna",
  decision: {
    mode: "manual",
    requested_model_key: "openai:gpt-6-luna",
    policy: null,
    reason: "manual_selection",
  },
});

function push(page: Page, text: string) {
  return page.evaluate((chunk) => {
    (
      window as unknown as { __runFeed: { push: (t: string) => void } }
    ).__runFeed.push(chunk);
  }, text);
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

for (const size of sizes) {
  test(`${size.name}: a conversation is renamed and deleted from its menu`, async ({
    page,
  }) => {
    await page.setViewportSize({ width: size.width, height: size.height });
    const opened = await openWorkspace(page);
    const inWindow = async (locator: ReturnType<Page["locator"]>) => {
      const box = await locator.boundingBox();
      expect(box).not.toBeNull();
      expect(box?.x).toBeGreaterThanOrEqual(0);
      expect((box?.x ?? 0) + (box?.width ?? 0)).toBeLessThanOrEqual(size.width);
      expect((box?.y ?? 0) + (box?.height ?? 0)).toBeLessThanOrEqual(
        size.height,
      );
    };
    // The list is a panel on a wide screen and a drawer on a narrow one.
    const panel =
      size.name === "desktop"
        ? page.getByRole("complementary", { name: "Conversations" })
        : page.getByRole("dialog", { name: "Conversations" });
    // On a narrow screen the drawer is opened and closed explicitly, and each
    // step waits for the drawer's real state (it animates in and out), never for
    // a guess about it.
    const openPanel = async () => {
      if (size.name === "narrow") {
        await page.getByRole("button", { name: "Conversations" }).click();
      }
      await expect(panel).toBeVisible();
    };
    const closePanel = async () => {
      if (size.name === "narrow") {
        await page.keyboard.press("Escape");
        await expect(panel).toBeHidden();
      }
    };

    // Rename from the list's menu.
    await openPanel();
    await panel
      .getByRole("button", { name: "Actions for Conversation" })
      .click();
    await inWindow(page.getByRole("menu"));
    await page.getByRole("menuitem", { name: "Rename" }).click();
    const rename = page.getByRole("dialog", { name: "Rename conversation" });
    await expect(rename).toBeVisible();
    await inWindow(rename);
    await rename.getByLabel("Title").fill("Release notes");
    await rename.getByRole("button", { name: "Save" }).click();
    await expect(rename).toBeHidden();
    expect(opened.state().title).toBe("Release notes");
    // The saved title is in the list, and no header repeats it.
    await expect(panel.getByText("Release notes")).toBeVisible();
    await expect(
      page
        .getByRole("region", { name: "Conversation" })
        .getByRole("heading", { level: 2 }),
    ).toHaveCount(0);
    await closePanel();

    // Delete from the list's menu after a confirmation.
    await openPanel();
    const entry = panel.getByRole("button", {
      name: "Actions for Release notes",
    });
    await expect(entry).toBeVisible();
    await entry.click();
    await page.getByRole("menuitem", { name: "Delete" }).click();
    const confirm = page.getByRole("alertdialog");
    await expect(confirm).toContainText("does not erase the records");
    await inWindow(confirm);
    await confirm.getByRole("button", { name: "Delete" }).click();
    await expect(confirm).toBeHidden();
    await expect(page).toHaveURL(/\/workspace$/);
    expect(opened.state().deleted).toBe(true);
    // Deleting from the drawer leaves the drawer open on the emptied list.
    await expect(panel).toBeVisible();
    await expect(panel.getByText("No conversations yet")).toBeVisible();
    // No horizontal overflow after either dialog.
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth,
    );
    expect(overflow).toBe(false);
  });
}

for (const size of sizes) {
  test(`${size.name}: a message streams in before the stream ends, then the saved answer replaces it`, async ({
    page,
  }) => {
    await page.setViewportSize({ width: size.width, height: size.height });
    await installRunFeed(page);
    const opened = await openWorkspace(page, {
      detail: { ...saved("", ""), messages: [], runs: [] },
      messages: false,
    });

    await page.getByRole("textbox", { name: "Message" }).fill("Say hello");
    await page.getByRole("button", { name: "Send" }).click();
    const list = page.getByRole("list", { name: "Messages" });
    await expect(list.getByText("Say hello")).toBeVisible();

    await push(page, STARTED);
    await expect(page.getByText("Generating…")).toBeVisible();
    await expect(
      page.getByRole("article", { name: "Assistant, in progress" }),
    ).toContainText("GPT-6 Luna");

    // text is on screen while the stream is still open
    await push(page, frame(2, "message.delta", { text: "Hel" }));
    await expect(page.getByText("Hel", { exact: true })).toBeVisible();
    await push(
      page,
      frame(3, "message.delta", { text: "lo " + "word ".repeat(80) }),
    );
    await expect(page.getByText(/^Hello word/)).toBeVisible();
    await expect(page.getByRole("button", { name: "Stop" })).toBeEnabled();

    // the narrow layout holds while text arrives
    const overflow = await page.evaluate(
      () =>
        document.documentElement.scrollWidth -
        document.documentElement.clientWidth,
    );
    expect(overflow).toBeLessThanOrEqual(0);
    const composer = await page
      .getByRole("form", { name: "Message composer" })
      .boundingBox();
    expect((composer?.y ?? 0) + (composer?.height ?? 0)).toBeLessThanOrEqual(
      size.height + 1,
    );

    opened.setDetail(saved("Say hello", "Hello, saved."));
    await push(
      page,
      frame(4, "run.completed", {
        message: {
          id: "55555555-5555-4555-8555-555555555555",
          role: "assistant",
          status: "complete",
          position: 2,
          content: "Hello, saved.",
          created_at: WHEN,
        },
        usage: null,
      }),
    );

    await expect(page.getByText("Hello, saved.")).toHaveCount(1);
    await expect(list.getByText("Say hello")).toHaveCount(1);
    await expect(page.locator("[data-provisional]")).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Send" })).toBeVisible();
    expect(
      await page.evaluate(
        () =>
          (window as unknown as { __runFeed: { requests: number } }).__runFeed
            .requests,
      ),
    ).toBe(1);
  });
}

test("a stop request is sent once and the stream decides the end", async ({
  page,
}) => {
  await installRunFeed(page);
  const opened = await openWorkspace(page, {
    detail: { ...saved("", ""), messages: [], runs: [] },
    messages: false,
  });
  await page
    .getByRole("textbox", { name: "Message" })
    .fill("Long answer please");
  await page.getByRole("button", { name: "Send" }).click();
  await push(page, STARTED);
  await push(page, frame(2, "message.delta", { text: "Part" }));
  await expect(page.getByText("Part", { exact: true })).toBeVisible();

  await page.getByRole("button", { name: "Stop" }).click();
  await expect(page.getByText(/Stopping…/).first()).toBeVisible();
  expect(opened.cancelRequests()).toBe(1);

  opened.setDetail(saved("Long answer please", "Partial", "incomplete"));
  await push(
    page,
    frame(3, "run.cancelled", {
      code: "cancel_requested",
      message: {
        id: "55555555-5555-4555-8555-555555555555",
        role: "assistant",
        status: "incomplete",
        position: 2,
        content: "Partial",
        created_at: WHEN,
      },
    }),
  );

  await expect(page.getByText("Partial", { exact: true })).toBeVisible();
  await expect(page.getByRole("note")).toContainText(
    "Incomplete answer: stopped",
  );
  await expect(page.getByRole("button", { name: "Send" })).toBeVisible();
  expect(opened.cancelRequests()).toBe(1);
});

for (const size of sizes) {
  test(`${size.name}: an answer's Markdown renders safely while it streams, and its usage is shown after`, async ({
    page,
  }) => {
    await page.setViewportSize({ width: size.width, height: size.height });
    await installRunFeed(page);
    const opened = await openWorkspace(page, {
      detail: { ...saved("", ""), messages: [], runs: [] },
      messages: false,
    });
    await page
      .getByRole("textbox", { name: "Message" })
      .fill("Show formatting");
    await page.getByRole("button", { name: "Send" }).click();
    await push(page, STARTED);

    const longLine = `const value = "${"x".repeat(240)}";`;
    const answer = [
      "## A title",
      "",
      "- first",
      "- **second**",
      "",
      "```",
      longLine,
      "```",
      "",
      "A [link](https://example.com/docs) and [bad](javascript:alert(1)).",
      "",
      '<script>window.__injected = true</script><img src="https://evil.example/p.png">',
    ].join("\n");
    // in two parts: the second construct is unfinished when the first part shows
    await push(page, frame(2, "message.delta", { text: answer.slice(0, 60) }));
    await expect(page.getByRole("heading", { name: "A title" })).toBeVisible();
    await push(page, frame(3, "message.delta", { text: answer.slice(60) }));

    const list = page.getByRole("list", { name: "Messages" });
    await expect(
      list.locator("li", { hasText: "second" }).first(),
    ).toBeVisible();
    await expect(list.locator("strong")).toHaveText("second");
    await expect(list.getByRole("link", { name: "link" })).toHaveAttribute(
      "href",
      "https://example.com/docs",
    );
    await expect(list.getByRole("link", { name: "link" })).toHaveAttribute(
      "rel",
      /noopener/,
    );
    // an unsafe link keeps its words and loses its destination
    await expect(list.getByText("bad", { exact: true })).toBeVisible();
    await expect(list.locator('a[href^="javascript"]')).toHaveCount(0);
    // the HTML is text: nothing was created or run, and no image was requested
    await expect(list.locator("script, img")).toHaveCount(0);
    await expect(
      list.getByText("<script>window.__injected = true</script>"),
    ).toBeVisible();
    expect(await page.evaluate(() => "__injected" in window)).toBe(false);
    // the page has one h1 still
    await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);

    // a long code line scrolls inside its block; the page does not overflow
    const metrics = await list.locator("pre").evaluate((pre) => ({
      scrolls: pre.scrollWidth > pre.clientWidth,
      page:
        document.documentElement.scrollWidth -
        document.documentElement.clientWidth,
    }));
    expect(metrics.scrolls).toBe(true);
    expect(metrics.page).toBeLessThanOrEqual(0);

    opened.setDetail(saved("Show formatting", "Saved"));
    await push(
      page,
      frame(4, "run.completed", {
        message: {
          id: "55555555-5555-4555-8555-555555555555",
          role: "assistant",
          status: "complete",
          position: 2,
          content: "Saved",
          created_at: WHEN,
        },
        usage: {
          input_tokens: 1234,
          cached_input_tokens: 0,
          output_tokens: 56,
          reasoning_tokens: 0,
        },
      }),
    );

    await expect(
      page.getByText(
        "1,234 input · 56 output tokens (reported by the provider) · run time 0.0 s",
      ),
    ).toBeVisible();
    await expect(list).not.toContainText(/\$|usd|cost/i);
  });
}
