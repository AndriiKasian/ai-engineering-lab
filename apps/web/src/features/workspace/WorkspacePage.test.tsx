import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  cleanup,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import {
  afterAll,
  afterEach,
  beforeAll,
  describe,
  expect,
  it,
  vi,
} from "vitest";

import { createApiClient } from "@/shared/api";
import { jsonResponse, stubApi } from "@/testing/api";

import { WorkspacePage } from "./WorkspacePage";

// The identity layer is not under test here: the workspace gets the API client
// the authenticated session would give it (`useAuthorizedClient`), here a real
// typed client whose requests are answered by a stand-in API.
let client: ReturnType<typeof createApiClient> | null = null;
vi.mock("@/features/auth", () => ({ useAuthorizedClient: () => client }));

const A = "11111111-1111-4111-8111-111111111111";
const B = "22222222-2222-4222-8222-222222222222";
const NEW = "33333333-3333-4333-8333-333333333333";

type Handler = (request: Request) => Response | Promise<Response>;

function conversation(id: string, created = "2026-12-22T10:00:00Z") {
  return { id, created_at: created };
}

function message(
  id: string,
  position: number,
  role: "user" | "assistant",
  content: string,
  extra: Partial<{ status: "complete" | "incomplete"; run_id: string }> = {},
) {
  return {
    id,
    run_id: extra.run_id ?? "run-1",
    role,
    status: extra.status ?? "complete",
    position,
    content,
    created_at: `2026-12-22T10:0${String(position)}:00Z`,
  };
}

function run(overrides: Record<string, unknown> = {}) {
  return {
    id: "run-1",
    status: "completed",
    terminal_code: null,
    selection_mode: "manual",
    requested_model_key: "provider-x:model-a",
    requested_policy: null,
    model_key: "provider-x:model-a",
    routing_reason: "manual_selection",
    admitted_at: "2026-12-22T10:00:00Z",
    finished_at: "2026-12-22T10:00:05Z",
    ...overrides,
  };
}

function detail(
  messages: unknown[],
  runs: unknown[] = [run()],
  nextBefore: number | null = null,
) {
  return {
    conversation: conversation(A),
    messages,
    runs,
    next_before: nextBefore,
  };
}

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
    {
      key: "other:mystery-model-9",
      provider: "other",
      name: "mystery-model-9",
      available: true,
      unavailable_reason: null,
      max_output_tokens: 512,
      context_window_tokens: 100000,
    },
  ],
  policies: [
    "rule.cost_first",
    "rule.balanced",
    "budget.aware",
    "policy.future",
  ],
};

interface Setup {
  list?: Handler;
  create?: Handler;
  detail?: Handler;
  models?: Handler;
}

const requests: Request[] = [];

function setup(handlers: Setup = {}) {
  requests.length = 0;
  const fallback: Handler = () => jsonResponse({}, 500);
  stubApi(async (request) => {
    requests.push(request.clone());
    const { pathname } = new URL(request.url);
    const key = `${request.method} ${pathname}`;
    if (key === "GET /api/v1/conversations") {
      return (handlers.list ?? fallback)(request);
    }
    if (key === "POST /api/v1/conversations") {
      return (handlers.create ?? fallback)(request);
    }
    if (key === "GET /api/v1/models") {
      return (handlers.models ?? (() => jsonResponse(CATALOG)))(request);
    }
    if (key.startsWith("GET /api/v1/conversations/")) {
      return (handlers.detail ?? fallback)(request);
    }
    return fallback(request);
  });
  // After the stand-in is installed: the client takes the global fetch when made.
  client = createApiClient();
}

function renderAt(path: string) {
  const router = createMemoryRouter(
    [{ path: "/workspace/:conversationId?", Component: WorkspacePage }],
    { initialEntries: [path] },
  );
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return router;
}

/** The n-th element, failing the test (not the type system) if it is missing. */
function nth<T>(items: T[], index: number): T {
  const item = items[index];
  if (item === undefined) throw new Error(`no element at ${String(index)}`);
  return item;
}

/** Open the model and routing picker and return its listbox. */
async function openPicker(user: ReturnType<typeof userEvent.setup>) {
  await user.click(
    await screen.findByRole("combobox", { name: "Model and routing" }),
  );
  return screen.findByRole("listbox");
}

const calls = (method: string, pathPart: string) =>
  requests.filter(
    (request) =>
      request.method === method && new URL(request.url).pathname === pathPart,
  );

// jsdom lacks what Radix Select uses (ResizeObserver is shimmed globally).
beforeAll(() => {
  Object.assign(Element.prototype, {
    hasPointerCapture: () => false,
    setPointerCapture: () => undefined,
    releasePointerCapture: () => undefined,
    scrollIntoView: () => undefined,
  });
});

afterEach(() => {
  cleanup();
  client = null;
});

afterAll(() => {
  vi.unstubAllGlobals();
});

// The sidebar and the drawer's content share one list component; the sidebar is
// the one visible without opening the drawer.
const sidebar = () =>
  within(screen.getByRole("complementary", { name: "Conversations" }));

describe("conversation list", () => {
  it("shows the caller's conversations from the API, as links", async () => {
    setup({
      list: () =>
        jsonResponse({
          items: [conversation(A, "2026-12-22T10:00:00Z"), conversation(B)],
          next_cursor: null,
        }),
    });
    renderAt("/workspace");

    const list = await sidebar().findByRole("list", { name: "Conversations" });
    const links = within(list).getAllByRole("link");
    expect(links.map((link) => link.getAttribute("href"))).toEqual([
      `/workspace/${A}`,
      `/workspace/${B}`,
    ]);
    expect(calls("GET", "/api/v1/conversations")[0]?.url).toContain("limit=20");
  });

  it("says so while loading, when empty and when it fails, and recovers", async () => {
    const user = userEvent.setup();
    let attempt = 0;
    setup({
      list: () => {
        attempt += 1;
        return attempt === 1
          ? jsonResponse({}, 500)
          : jsonResponse({ items: [], next_cursor: null });
      },
    });
    renderAt("/workspace");

    expect(sidebar().getByRole("status").textContent).toContain(
      "Loading conversations",
    );
    expect(await sidebar().findByRole("alert")).toBeDefined();
    await user.click(sidebar().getByRole("button", { name: "Try again" }));
    expect(await sidebar().findByText("No conversations yet")).toBeDefined();
    expect(sidebar().queryByRole("alert")).toBeNull();
  });

  it("pages with the API's cursor and stops when there is no next page", async () => {
    const user = userEvent.setup();
    setup({
      list: (request) => {
        const cursor = new URL(request.url).searchParams.get("cursor");
        return cursor === null
          ? jsonResponse({ items: [conversation(A)], next_cursor: "CURSOR-2" })
          : jsonResponse({ items: [conversation(B)], next_cursor: null });
      },
    });
    renderAt("/workspace");
    await sidebar().findByRole("list", { name: "Conversations" });

    await user.click(sidebar().getByRole("button", { name: "Load more" }));

    await waitFor(() => {
      expect(sidebar().getAllByRole("link")).toHaveLength(2);
    });
    expect(calls("GET", "/api/v1/conversations")[1]?.url).toContain(
      "cursor=CURSOR-2",
    );
    expect(sidebar().queryByRole("button", { name: "Load more" })).toBeNull();
  });
});

describe("creating and selecting a conversation", () => {
  it("creates through the API, selects the new conversation in the address and refreshes the list", async () => {
    const user = userEvent.setup();
    let created = false;
    setup({
      list: () =>
        jsonResponse({
          items: created ? [conversation(NEW)] : [],
          next_cursor: null,
        }),
      create: () => {
        created = true;
        return jsonResponse(conversation(NEW), 201);
      },
      detail: () => jsonResponse(detail([])),
    });
    const router = renderAt("/workspace");
    await sidebar().findByText("No conversations yet");

    await user.click(
      sidebar().getByRole("button", { name: "New conversation" }),
    );

    await waitFor(() => {
      expect(router.state.location.pathname).toBe(`/workspace/${NEW}`);
    });
    expect(calls("POST", "/api/v1/conversations")).toHaveLength(1);
    const link = await sidebar().findByRole("link");
    expect(link.getAttribute("href")).toBe(`/workspace/${NEW}`);
    expect(link.getAttribute("aria-current")).toBe("page");
    expect(calls("GET", `/api/v1/conversations/${NEW}`)).toHaveLength(1);
  });

  it("reports the creation limit and other failures without navigating", async () => {
    const user = userEvent.setup();
    let status = 429;
    setup({
      list: () => jsonResponse({ items: [], next_cursor: null }),
      create: () =>
        status === 429
          ? new Response("{}", {
              status,
              headers: {
                "Content-Type": "application/json",
                "Retry-After": "90",
              },
            })
          : jsonResponse({}, status),
    });
    const router = renderAt("/workspace");
    await sidebar().findByText("No conversations yet");
    const button = sidebar().getByRole("button", { name: "New conversation" });

    await user.click(button);
    expect((await sidebar().findByRole("alert")).textContent).toContain(
      "try again in 90 seconds",
    );
    status = 500;
    await user.click(button);
    await waitFor(() => {
      expect(sidebar().getByRole("alert").textContent).toContain(
        "could not be created",
      );
    });
    expect(router.state.location.pathname).toBe("/workspace");
  });

  it("does not create twice while a creation is pending", async () => {
    const user = userEvent.setup();
    let release: (response: Response) => void = () => undefined;
    setup({
      list: () => jsonResponse({ items: [], next_cursor: null }),
      create: () =>
        new Promise<Response>((resolve) => {
          release = resolve;
        }),
      detail: () => jsonResponse(detail([])),
    });
    renderAt("/workspace");
    await sidebar().findByText("No conversations yet");

    await user.click(
      sidebar().getByRole("button", { name: "New conversation" }),
    );
    const pending = await sidebar().findByRole("button", { name: "Creating…" });
    expect(pending).toHaveProperty("disabled", true);
    release(jsonResponse(conversation(NEW), 201));
    await waitFor(() => {
      expect(calls("POST", "/api/v1/conversations")).toHaveLength(1);
    });
  });

  it("selects through the address and marks the selection", async () => {
    setup({
      list: () =>
        jsonResponse({
          items: [conversation(A), conversation(B)],
          next_cursor: null,
        }),
      detail: () => jsonResponse(detail([])),
    });
    renderAt(`/workspace/${B}`);

    const links = await sidebar().findAllByRole("link");
    expect(links.map((l) => l.getAttribute("aria-current"))).toEqual([
      null,
      "page",
    ]);
    expect(calls("GET", `/api/v1/conversations/${B}`)).toHaveLength(1);
  });

  it("shows no selection, and no composer, at /workspace", async () => {
    setup({ list: () => jsonResponse({ items: [], next_cursor: null }) });
    renderAt("/workspace");

    expect(
      await screen.findByText("Select or create a conversation"),
    ).toBeDefined();
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.queryByRole("form", { name: "Message composer" })).toBeNull();
  });

  it("treats an address that is not a conversation ID as not found, sending nothing", async () => {
    setup({ list: () => jsonResponse({ items: [], next_cursor: null }) });
    renderAt("/workspace/not-a-conversation");

    expect((await screen.findByText("Conversation not found")).tagName).toBe(
      "P",
    );
    expect(requests.some((r) => r.url.includes("not-a-conversation"))).toBe(
      false,
    );
  });
});

describe("conversation history", () => {
  const list = () =>
    jsonResponse({ items: [conversation(A)], next_cursor: null });

  it("shows the persisted messages, oldest first, with who wrote them", async () => {
    setup({
      list,
      detail: () =>
        jsonResponse(
          detail([
            message("m1", 1, "user", "What is a lock?"),
            message("m2", 2, "assistant", "A lock serializes access."),
          ]),
        ),
    });
    renderAt(`/workspace/${A}`);

    const messages = await screen.findByRole("list", { name: "Messages" });
    const items = within(messages).getAllByRole("listitem");
    expect(items.map((item) => item.getAttribute("data-role"))).toEqual([
      "user",
      "assistant",
    ]);
    expect(items[0]?.textContent).toContain("What is a lock?");
    expect(items[1]?.textContent).toContain("A lock serializes access.");
    expect(within(nth(items, 0)).getByText("You")).toBeDefined();
    expect(within(nth(items, 1)).getByText("Assistant")).toBeDefined();
  });

  it("shows the requested and actual model and the safe routing reason", async () => {
    setup({
      list,
      detail: () =>
        jsonResponse(
          detail(
            [message("m1", 1, "user", "q"), message("m2", 2, "assistant", "a")],
            [
              run({
                selection_mode: "automatic",
                requested_model_key: null,
                requested_policy: "rule.cost_first",
                model_key: "openai:gpt-6-luna",
                routing_reason: "cheapest_eligible",
              }),
            ],
          ),
        ),
    });
    renderAt(`/workspace/${A}`);

    const answer = nth(await screen.findAllByRole("article"), 1);
    expect(answer.textContent).toContain("GPT-6 Luna");
    expect(answer.textContent).toContain(
      "Lowest cost among the available models",
    );
    expect(answer.textContent).toContain("Cost optimized");
    // No raw identifier is shown as a label.
    expect(answer.textContent).not.toMatch(/openai:|rule\.|cheapest_eligible/);
    // Nothing is invented: no usage, cost or confidence.
    expect(answer.textContent).not.toMatch(/tokens?\b|\$|confidence|usage/i);
  });

  it("labels a differing requested model and an incomplete answer honestly", async () => {
    setup({
      list,
      detail: () =>
        jsonResponse(
          detail(
            [
              message("m1", 1, "user", "q"),
              message("m2", 2, "assistant", "partial te", {
                status: "incomplete",
              }),
            ],
            [
              run({
                status: "failed",
                terminal_code: "provider_timeout",
                requested_model_key: "provider-y:model-b",
              }),
            ],
          ),
        ),
    });
    renderAt(`/workspace/${A}`);

    const answer = nth(await screen.findAllByRole("article"), 1);
    const note = within(answer).getByRole("note");
    expect(note.textContent).toContain("Incomplete answer");
    expect(note.textContent).toContain(
      "the run failed (the provider did not answer in time)",
    );
    expect(answer.textContent).toContain("you asked for model-b");
    expect(answer.textContent).not.toContain("provider_timeout");
  });

  it("loads older messages on request and keeps the order", async () => {
    const user = userEvent.setup();
    setup({
      list,
      detail: (request) => {
        const before = new URL(request.url).searchParams.get("before");
        return before === null
          ? jsonResponse(
              detail(
                [
                  message("m3", 3, "user", "third"),
                  message("m4", 4, "assistant", "fourth"),
                ],
                [run()],
                3,
              ),
            )
          : jsonResponse(
              detail([
                message("m1", 1, "user", "first"),
                message("m2", 2, "assistant", "second"),
              ]),
            );
      },
    });
    renderAt(`/workspace/${A}`);
    await screen.findByText("third");

    await user.click(
      screen.getByRole("button", { name: "Load older messages" }),
    );

    await waitFor(() => {
      expect(
        within(screen.getByRole("list", { name: "Messages" }))
          .getAllByRole("listitem")
          .map(
            (item) => /first|second|third|fourth/.exec(item.textContent)?.[0],
          ),
      ).toEqual(["first", "second", "third", "fourth"]);
    });
    expect(calls("GET", `/api/v1/conversations/${A}`)[1]?.url).toContain(
      "before=3",
    );
    expect(
      screen.queryByRole("button", { name: "Load older messages" }),
    ).toBeNull();
  });

  it("explains an empty conversation, a missing one and a failure", async () => {
    const user = userEvent.setup();
    let mode: "empty" | "missing" | "error" = "empty";
    setup({
      list,
      detail: () =>
        mode === "empty"
          ? jsonResponse(detail([]))
          : jsonResponse({}, mode === "missing" ? 404 : 500),
    });
    renderAt(`/workspace/${A}`);
    expect(
      await screen.findByText("This conversation has no messages yet"),
    ).toBeDefined();
    cleanup();

    mode = "missing";
    renderAt(`/workspace/${A}`);
    expect(await screen.findByText("Conversation not found")).toBeDefined();
    cleanup();

    mode = "error";
    renderAt(`/workspace/${A}`);
    expect(
      await screen.findByText("The conversation could not be loaded."),
    ).toBeDefined();
    mode = "empty";
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(
      await screen.findByText("This conversation has no messages yet"),
    ).toBeDefined();
  });

  it("renders untrusted content as text, never as markup", async () => {
    const hostile =
      '<img src="x" onerror="alert(1)"><script>alert(2)</script>**bold**';
    setup({
      list,
      detail: () =>
        jsonResponse(
          detail([
            message("m1", 1, "user", hostile),
            message("m2", 2, "assistant", hostile),
          ]),
        ),
    });
    renderAt(`/workspace/${A}`);

    const messages = await screen.findByRole("list", { name: "Messages" });
    expect(within(messages).getAllByText(hostile)).toHaveLength(2);
    expect(messages.querySelector("img, script, strong")).toBeNull();
  });
});

describe("model and routing selection", () => {
  const list = () =>
    jsonResponse({ items: [conversation(A)], next_cursor: null });
  const open = (models?: Handler) => {
    setup({
      list,
      detail: () => jsonResponse(detail([])),
      ...(models ? { models } : {}),
    });
    renderAt(`/workspace/${A}`);
  };

  it("lists exactly the catalog, with readable names, providers and reasons", async () => {
    const user = userEvent.setup();
    open();

    const listbox = await openPicker(user);

    const options = within(listbox).getAllByRole("option");
    const text = options.map((o) => o.textContent);
    expect(text[0]).toContain("GPT-6 Luna");
    expect(text[0]).toContain("OpenAI");
    expect(text[1]).toContain("Claude Haiku 5.5");
    expect(text[1]).toContain("Anthropic · Not available yet");
    // An unknown model and provider get neutral names, not guesses.
    expect(text[2]).toContain("mystery-model-9");
    expect(text[2]).toContain("other");
    expect(
      options.slice(0, 3).map((o) => o.getAttribute("aria-disabled")),
    ).toEqual([null, "true", null]);
    // Nothing the catalog did not return.
    expect(options).toHaveLength(3 + 4);
    expect(listbox.textContent).not.toMatch(/gpt-6\.2|sonnet/i);
  });

  it("describes each routing policy, and treats an unknown one neutrally", async () => {
    const user = userEvent.setup();
    open();

    const listbox = await openPicker(user);

    const options = within(listbox).getAllByRole("option").slice(3);
    expect(options.map((o) => o.textContent)).toEqual([
      "Cost optimizedUses the lowest-cost model that can answer your request.",
      "BalancedUses the preferred model when it is available, otherwise the lowest-cost one.",
      "Budget awarePrefers the balanced choice, and switches to a cheaper model that fits your remaining budget.",
      "Other routing policyA routing policy offered by the service.",
    ]);
    // The raw identifiers are not shown as labels anywhere.
    expect(listbox.textContent).not.toMatch(
      /rule\.|budget\.aware|policy\.future/,
    );
  });

  it("selects a model by its identifier and shows its name; the choice persists", async () => {
    const user = userEvent.setup();
    open();
    const trigger = await screen.findByRole("combobox", {
      name: "Model and routing",
    });
    expect(trigger.textContent).toContain("GPT-6 Luna"); // the first available

    const listbox = await openPicker(user);
    await user.click(
      within(listbox).getByRole("option", { name: /mystery-model-9/ }),
    );

    expect(trigger.textContent).toContain("mystery-model-9");
    expect(screen.getByText(/Using mystery-model-9/)).toBeDefined();
  });

  it("cannot choose an unavailable model", async () => {
    const user = userEvent.setup();
    open();
    const trigger = await screen.findByRole("combobox", {
      name: "Model and routing",
    });
    const listbox = await openPicker(user);

    await user.click(
      within(listbox).getByRole("option", { name: /Claude Haiku 5.5/ }),
    );

    expect(trigger.textContent).toContain("GPT-6 Luna");
    expect(trigger.textContent).not.toContain("Claude");
  });

  it("selects automatic routing by policy and says so", async () => {
    const user = userEvent.setup();
    open();
    const listbox = await openPicker(user);

    await user.click(within(listbox).getByRole("option", { name: /Balanced/ }));

    const trigger = screen.getByRole("combobox", { name: "Model and routing" });
    expect(trigger.textContent).toContain("Balanced");
    expect(screen.getByText("Using Balanced")).toBeDefined();
  });

  it("says so when no model is available, and offers none as chosen", async () => {
    open(() =>
      jsonResponse({
        ...CATALOG,
        models: CATALOG.models.map((m) => ({
          ...m,
          available: false,
          unavailable_reason: "provider_not_configured",
        })),
      }),
    );

    const trigger = await screen.findByRole("combobox", {
      name: "Model and routing",
    });
    expect(trigger.textContent).toContain("No model available");
    expect(
      await screen.findByText("No model available", { selector: "p" }),
    ).toBeDefined();
  });

  it("does not invent models: none offered, or the catalog fails", async () => {
    open(() => jsonResponse({ models: [], policies: [] }));
    expect(
      await screen.findByText("No models are offered to you."),
    ).toBeDefined();
    cleanup();

    open(() => jsonResponse({}, 500));
    expect(await screen.findByText(/Models could not be loaded/)).toBeDefined();
  });

  it("is usable with the keyboard alone", async () => {
    const user = userEvent.setup();
    open();
    const trigger = await screen.findByRole("combobox", {
      name: "Model and routing",
    });
    trigger.focus();

    await user.keyboard("{Enter}");
    const listbox = await screen.findByRole("listbox");
    expect(listbox).toBeDefined();
    await user.keyboard("{Escape}");

    await waitFor(() => {
      expect(screen.queryByRole("listbox")).toBeNull();
    });
    expect(document.activeElement).toBe(trigger);
  });
});

describe("composer", () => {
  it("does not pretend to send: the controls are disabled and say why, briefly", async () => {
    setup({
      list: () => jsonResponse({ items: [conversation(A)], next_cursor: null }),
      detail: () => jsonResponse(detail([])),
    });
    renderAt(`/workspace/${A}`);

    const form = await screen.findByRole("form", { name: "Message composer" });
    expect(
      within(form).getByRole("textbox", { name: "Message" }),
    ).toHaveProperty("disabled", true);
    const send = within(form).getByRole("button", { name: "Send" });
    expect(send).toHaveProperty("disabled", true);
    expect(send.getAttribute("aria-describedby")).toBe("send-unavailable");
    expect(document.getElementById("send-unavailable")?.textContent).toContain(
      "Sending isn't available yet",
    );
    // No implementation talk in the interface.
    expect(form.textContent).not.toMatch(/task|streaming|3\.9/i);
    expect(
      requests.some((r) => r.method === "POST" && r.url.includes("/runs")),
    ).toBe(false);
  });

  it("shows which model or routing the next message will use", async () => {
    const user = userEvent.setup();
    setup({
      list: () => jsonResponse({ items: [conversation(A)], next_cursor: null }),
      detail: () => jsonResponse(detail([])),
    });
    renderAt(`/workspace/${A}`);
    const form = await screen.findByRole("form", { name: "Message composer" });
    expect(await within(form).findByText("Using GPT-6 Luna")).toBeDefined();

    const listbox = await openPicker(user);
    await user.click(
      within(listbox).getByRole("option", { name: /Cost optimized/ }),
    );

    expect(within(form).getByText("Using Cost optimized")).toBeDefined();
  });
});

describe("layout and keyboard access", () => {
  it("offers the list in a drawer on narrow screens, closing it on selection", async () => {
    const user = userEvent.setup();
    setup({
      list: () => jsonResponse({ items: [conversation(A)], next_cursor: null }),
      detail: () => jsonResponse(detail([])),
    });
    const router = renderAt("/workspace");
    await sidebar().findByRole("list", { name: "Conversations" });

    await user.click(screen.getByRole("button", { name: "Conversations" }));
    const drawer = await screen.findByRole("dialog", { name: "Conversations" });
    await user.click(await within(drawer).findByRole("link"));

    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    expect(router.state.location.pathname).toBe(`/workspace/${A}`);
  });

  it("reaches every control with the keyboard, in reading order", async () => {
    const user = userEvent.setup();
    setup({
      list: () => jsonResponse({ items: [conversation(A)], next_cursor: null }),
      detail: () => jsonResponse(detail([])),
    });
    renderAt("/workspace");
    await sidebar().findByRole("list", { name: "Conversations" });
    // (Layout hides the panel or the drawer button; jsdom has no layout, so both
    // are present: the panel comes first in reading order, then the chat header.)

    await user.tab();
    expect(document.activeElement).toBe(
      sidebar().getByRole("button", { name: "New conversation" }),
    );
    await user.tab();
    expect(document.activeElement).toBe(sidebar().getByRole("link"));
    await user.tab();
    expect(document.activeElement).toBe(
      screen.getByRole("button", { name: "Conversations" }),
    );
    await user.tab();
    expect(document.activeElement).toBe(
      await screen.findByRole("combobox", { name: "Model and routing" }),
    );
  });

  it("keeps the panel and the chat as separate scrolling regions, with the composer outside the history", async () => {
    setup({
      list: () => jsonResponse({ items: [conversation(A)], next_cursor: null }),
      detail: () => jsonResponse(detail([message("m1", 1, "user", "hello")])),
    });
    renderAt(`/workspace/${A}`);

    const messages = await screen.findByRole("list", { name: "Messages" });
    const scroller = messages.closest(".overflow-y-auto");
    expect(scroller).not.toBeNull();
    expect(
      screen
        .getByRole("form", { name: "Message composer" })
        .closest(".overflow-y-auto"),
    ).toBeNull();
    expect(
      sidebar()
        .getByRole("list", { name: "Conversations" })
        .closest(".overflow-y-auto"),
    ).not.toBeNull();
    // The page itself neither limits its width nor adds a card around the chat.
    expect(document.querySelector(".max-w-6xl")).toBeNull();
  });

  it("waits honestly while the session is not ready", () => {
    setup();
    client = null;
    renderAt("/workspace");

    expect(screen.getByRole("status").textContent).toContain(
      "Preparing your session",
    );
    expect(requests).toHaveLength(0);
  });
});
