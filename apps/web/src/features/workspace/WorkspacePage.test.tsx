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
  return { id, created_at: created, title: null };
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
  run?: Handler;
  status?: Handler;
  cancel?: Handler;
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
    if (request.method === "POST" && pathname.endsWith("/runs")) {
      return (handlers.run ?? fallback)(request);
    }
    if (request.method === "POST" && pathname.endsWith("/cancel")) {
      return (handlers.cancel ?? fallback)(request);
    }
    if (key.startsWith("GET /api/v1/chat/runs/")) {
      return (handlers.status ?? fallback)(request);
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

  it("never runs markup: your message is plain text, an answer is safe Markdown", async () => {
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
    const articles = within(messages).getAllByRole("article");
    const mine = nth(articles, 0);
    const answer = nth(articles, 1);
    // your message: exactly what you wrote, no Markdown
    expect(within(mine).getByText(hostile)).toBeDefined();
    expect(mine.querySelector("strong")).toBeNull();
    // the answer: the HTML is text, nothing executable is created, emphasis works
    expect(answer.textContent).toContain(
      '<img src="x" onerror="alert(1)"><script>alert(2)</script>',
    );
    expect(messages.querySelector("img, script, iframe, [onerror]")).toBeNull();
    expect(answer.querySelector("strong")?.textContent).toBe("bold");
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
  it("keeps sending disabled until there is a message and a usable model, and sends nothing meanwhile", async () => {
    const user = userEvent.setup();
    setup({
      list: () => jsonResponse({ items: [conversation(A)], next_cursor: null }),
      detail: () => jsonResponse(detail([])),
    });
    renderAt(`/workspace/${A}`);

    const form = await screen.findByRole("form", { name: "Message composer" });
    const box = within(form).getByRole("textbox", { name: "Message" });
    const send = within(form).getByRole("button", { name: "Send" });
    expect(box).toHaveProperty("disabled", false);
    expect(send).toHaveProperty("disabled", true); // nothing written yet
    await user.type(box, "   ");
    expect(send).toHaveProperty("disabled", true); // only whitespace
    await user.type(box, "Hello");
    expect(send).toHaveProperty("disabled", false);
    // No implementation talk in the interface.
    expect(form.textContent).not.toMatch(/task|3\.9|not available yet/i);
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

// --- sending a message (Task 3.9.3) ------------------------------------------------------

const RUN_ID = "44444444-4444-4444-8444-444444444444";
const ANSWER_ID = "55555555-5555-4555-8555-555555555555";
const USER_ID = "66666666-6666-4666-8666-666666666666";
const WHEN = "2026-12-23T10:00:00Z";
const encoder = new TextEncoder();

/** A hand-fed event stream: the body of the run response. */
class Feed {
  readonly response: Response;
  #controller!: ReadableStreamDefaultController<Uint8Array>;
  #sequence = 0;

  constructor() {
    this.response = new Response(
      new ReadableStream<Uint8Array>({
        start: (controller) => {
          this.#controller = controller;
        },
      }),
      { status: 200, headers: { "Content-Type": "text/event-stream" } },
    );
  }

  bind(signal: AbortSignal): void {
    signal.addEventListener("abort", () => {
      try {
        this.#controller.error(new DOMException("aborted", "AbortError"));
      } catch {
        // already closed
      }
    });
  }

  event(type: string, data: unknown): void {
    const body = {
      run_id: RUN_ID,
      sequence: ++this.#sequence,
      timestamp: WHEN,
      type,
      data,
    };
    this.#controller.enqueue(
      encoder.encode(`event: ${type}\ndata: ${JSON.stringify(body)}\n\n`),
    );
  }

  started(model = "openai:gpt-6-luna"): void {
    this.event("run.started", {
      model_key: model,
      decision: {
        mode: "manual",
        requested_model_key: model,
        policy: null,
        reason: "manual_selection",
      },
    });
  }

  delta(text: string): void {
    this.event("message.delta", { text });
  }

  finalMessage(
    content: string,
    status: "complete" | "incomplete" = "complete",
  ) {
    return {
      id: ANSWER_ID,
      role: "assistant",
      status,
      position: 2,
      content,
      created_at: WHEN,
    };
  }

  completed(content: string, usage: [number, number] | null = null): void {
    this.event("run.completed", {
      message: this.finalMessage(content),
      usage:
        usage === null
          ? null
          : {
              input_tokens: usage[0],
              cached_input_tokens: 0,
              output_tokens: usage[1],
              reasoning_tokens: 0,
            },
    });
  }

  cancelled(content: string | null): void {
    this.event("run.cancelled", {
      code: "cancel_requested",
      message:
        content === null ? null : this.finalMessage(content, "incomplete"),
    });
  }

  failed(content: string | null, code = "provider_error"): void {
    this.event("run.failed", {
      code,
      message:
        content === null ? null : this.finalMessage(content, "incomplete"),
    });
  }

  end(): void {
    this.#controller.close();
  }
}

const viaFeed =
  (feed: Feed): Handler =>
  (request) => {
    feed.bind(request.signal);
    return feed.response;
  };

/** The saved run a conversation read returns after the run ended. */
const savedRun = (overrides: Record<string, unknown> = {}) =>
  run({
    id: RUN_ID,
    model_key: "openai:gpt-6-luna",
    requested_model_key: "openai:gpt-6-luna",
    ...overrides,
  });

const saved = (
  user: string,
  answer: string | null,
  overrides = {},
  answerStatus: "complete" | "incomplete" = "complete",
) =>
  detail(
    [
      message(USER_ID, 1, "user", user, { run_id: RUN_ID }),
      ...(answer === null
        ? []
        : [
            message(ANSWER_ID, 2, "assistant", answer, {
              run_id: RUN_ID,
              status: answerStatus,
            }),
          ]),
    ],
    [savedRun(overrides)],
  );

const posts = (suffix: string) =>
  requests.filter(
    (r) => r.method === "POST" && new URL(r.url).pathname.endsWith(suffix),
  );

async function bodyOf(request: Request | undefined): Promise<unknown> {
  if (request === undefined) throw new Error("no request");
  return (await request.clone().json()) as unknown;
}

async function open(handlers: Setup) {
  const user = userEvent.setup();
  setup({
    list: () =>
      jsonResponse({
        items: [conversation(A), conversation(B)],
        next_cursor: null,
      }),
    detail: () => jsonResponse(detail([], [])),
    ...handlers,
  });
  renderAt(`/workspace/${A}`);
  const form = await screen.findByRole("form", { name: "Message composer" });
  // wait for the catalog: a model is chosen once it has loaded
  await waitFor(() => {
    expect(form.textContent).toMatch(/Using |No model available/);
  });
  return {
    user,
    form,
    box: within(form).getByRole<HTMLTextAreaElement>("textbox", {
      name: "Message",
    }),
    messages: () => screen.getByRole("list", { name: "Messages" }),
    provisional: () => document.querySelector("[data-provisional]"),
  };
}

describe("sending a message", () => {
  it("streams the answer into the conversation and replaces it with the saved one", async () => {
    const feed = new Feed();
    let finished = false;
    const view = await open({
      run: viaFeed(feed),
      detail: () =>
        jsonResponse(
          finished ? saved("Hi there", "Hello, friend.") : detail([], []),
        ),
    });

    await view.user.type(view.box, "Hi there");
    await view.user.click(
      within(view.form).getByRole("button", { name: "Send" }),
    );

    // your message is shown at once, as sending
    const list = view.messages();
    expect(within(list).getByText("Hi there")).toBeDefined();
    expect(
      within(view.form).getByRole("button", { name: "Stop" }),
    ).toHaveProperty(
      "disabled",
      true, // no run to stop yet
    );
    expect(await within(list).findByText("Connecting…")).toBeDefined();

    feed.started();
    expect(await within(list).findByText("Generating…")).toBeDefined();
    // the model that actually runs, by its name
    expect(
      within(list).getByRole("article", { name: "Assistant, in progress" })
        .textContent,
    ).toContain("GPT-6 Luna");
    // the draft left the box once the server took the message
    await waitFor(() => {
      expect(view.box.value).toBe("");
    });

    feed.delta("Hel");
    feed.delta("lo, ");
    expect(await within(list).findByText("Hello,")).toBeDefined();
    // not finished: the text is there before the stream ends
    expect(
      within(view.form).getByRole("button", { name: "Stop" }),
    ).toHaveProperty("disabled", false);

    finished = true;
    feed.completed("Hello, friend.");

    await waitFor(() => {
      expect(list.querySelector("[data-provisional]")).toBeNull();
    });
    // the saved answer, once, and your message, once
    expect(within(list).getAllByText("Hello, friend.")).toHaveLength(1);
    expect(within(list).getAllByText("Hi there")).toHaveLength(1);
    expect(
      within(view.form).getByRole("button", { name: "Send" }),
    ).toBeDefined();
    expect(posts("/runs")).toHaveLength(1);
  });

  it("sends the message, a fresh request ID and the chosen model, nothing else", async () => {
    const feed = new Feed();
    const view = await open({ run: viaFeed(feed) });

    await view.user.type(view.box, "  Hello  ");
    await view.user.click(
      within(view.form).getByRole("button", { name: "Send" }),
    );

    await waitFor(() => {
      expect(posts("/runs")).toHaveLength(1);
    });
    const request = posts("/runs")[0];
    expect(new URL(request?.url ?? "http://x").pathname).toBe(
      `/api/v1/conversations/${A}/runs`,
    );
    const body = (await bodyOf(request)) as Record<string, unknown>;
    expect(Object.keys(body).sort()).toEqual([
      "client_request_id",
      "message",
      "selection",
    ]);
    expect(body.message).toBe("Hello");
    expect(body.client_request_id).toMatch(/^[0-9a-f-]{36}$/);
    expect(body.selection).toEqual({
      mode: "manual",
      model_key: "openai:gpt-6-luna",
    });
  });

  it("sends the chosen automatic policy under its identifier", async () => {
    const feed = new Feed();
    const view = await open({ run: viaFeed(feed) });
    const listbox = await openPicker(view.user);
    await view.user.click(
      within(listbox).getByRole("option", { name: /Balanced/ }),
    );

    await view.user.type(view.box, "Route me");
    await view.user.click(
      within(view.form).getByRole("button", { name: "Send" }),
    );

    await waitFor(() => {
      expect(posts("/runs")).toHaveLength(1);
    });
    expect(
      ((await bodyOf(posts("/runs")[0])) as { selection: unknown }).selection,
    ).toEqual({
      mode: "automatic",
      policy: "rule.balanced",
    });
  });

  it("sends once however the submission is repeated", async () => {
    const feed = new Feed();
    const view = await open({ run: viaFeed(feed) });
    await view.user.type(view.box, "Only once");
    const send = within(view.form).getByRole("button", { name: "Send" });

    // the same instant: two clicks and two Enter presses, no re-render between them
    send.click();
    send.click();
    view.box.dispatchEvent(
      new KeyboardEvent("keydown", { key: "Enter", bubbles: true }),
    );
    await view.user.keyboard("{Enter}");

    await waitFor(() => {
      expect(posts("/runs")).toHaveLength(1);
    });
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(posts("/runs")).toHaveLength(1);
  });

  it("sends with Enter, keeps a new line for Shift+Enter, and ignores composition", async () => {
    const feed = new Feed();
    const view = await open({ run: viaFeed(feed) });
    await view.user.type(view.box, "line one{Shift>}{Enter}{/Shift}line two");
    expect(view.box.value).toBe("line one\nline two");
    expect(posts("/runs")).toHaveLength(0);

    await view.user.keyboard("{Enter}");
    await waitFor(() => {
      expect(posts("/runs")).toHaveLength(1);
    });
    expect(
      ((await bodyOf(posts("/runs")[0])) as { message: string }).message,
    ).toBe("line one\nline two");
  });

  it("cannot send to an unavailable model, or without a message", async () => {
    const view = await open({
      models: () =>
        jsonResponse({
          ...CATALOG,
          models: CATALOG.models.map((m) => ({
            ...m,
            available: false,
            unavailable_reason: "model_not_enabled",
          })),
        }),
    });
    await view.user.type(view.box, "Hello");
    expect(
      within(view.form).getByRole("button", { name: "Send" }),
    ).toHaveProperty("disabled", true);
    await view.user.keyboard("{Enter}");
    expect(posts("/runs")).toHaveLength(0);
  });

  it("renders an answer's Markdown as it arrives, and never its HTML", async () => {
    const feed = new Feed();
    const view = await open({ run: viaFeed(feed) });
    await view.user.type(view.box, "Hi");
    await view.user.click(
      within(view.form).getByRole("button", { name: "Send" }),
    );
    feed.started();
    feed.delta('<img src=x onerror="alert(1)"> **not');

    const list = view.messages();
    // an unfinished construct is shown as far as it parses, and the HTML as text
    expect(
      await within(list).findByText(/<img src=x onerror="alert\(1\)">/),
    ).toBeDefined();
    expect(list.querySelector("img, script, [onerror]")).toBeNull();
    feed.delta(" bold**, `code` and a [link](https://example.com/x).");

    expect(await within(list).findByText("not bold")).toBeDefined();
    expect(list.querySelector("strong")?.textContent).toBe("not bold");
    expect(list.querySelector("code")?.textContent).toBe("code");
    const link = list.querySelector("a");
    expect(link?.getAttribute("href")).toBe("https://example.com/x");
    expect(link?.getAttribute("rel")).toContain("noopener");
  });
});

describe("usage shown with an answer", () => {
  it("shows the provider-reported tokens and the run time, and no cost", async () => {
    const feed = new Feed();
    const view = await open({
      run: viaFeed(feed),
      detail: () =>
        jsonResponse(
          posts("/runs").length > 0
            ? saved("Hi", "Hello there")
            : detail([], []),
        ),
    });
    await view.user.type(view.box, "Hi");
    await view.user.click(
      within(view.form).getByRole("button", { name: "Send" }),
    );
    feed.started();
    feed.delta("Hello");

    feed.completed("Hello there", [1234, 56]);

    const footer = await screen.findByText(
      "1,234 input · 56 output tokens (reported by the provider) · run time 5.0 s",
    );
    expect(footer).toBeDefined();
    // nothing the API did not state: no cost, no estimate
    expect(view.messages().textContent).not.toMatch(/\$|usd|cost|estimat/i);
  });

  it("shows only the run time when the tokens are not known, and nothing when the run has not finished", async () => {
    setup({
      list: () => jsonResponse({ items: [conversation(A)], next_cursor: null }),
      detail: () =>
        jsonResponse(
          detail(
            [
              message("m1", 1, "user", "Q1", { run_id: "run-1" }),
              message("m2", 2, "assistant", "A1", { run_id: "run-1" }),
              message("m3", 3, "user", "Q2", { run_id: "run-2" }),
              message("m4", 4, "assistant", "A2", { run_id: "run-2" }),
            ],
            [run(), run({ id: "run-2", finished_at: null })],
          ),
        ),
    });
    renderAt(`/workspace/${A}`);

    const list = await screen.findByRole("list", { name: "Messages" });
    expect(within(list).getAllByText("run time 5.0 s")).toHaveLength(1);
    expect(list.textContent).not.toMatch(/tokens|\$|cost/i);
  });

  it("shows no usage line for an answer without usable data", async () => {
    setup({
      list: () => jsonResponse({ items: [conversation(A)], next_cursor: null }),
      detail: () =>
        jsonResponse(
          detail(
            [message("m1", 1, "assistant", "A1", { run_id: "run-1" })],
            [run({ finished_at: "garbage" })],
          ),
        ),
    });
    renderAt(`/workspace/${A}`);
    const list = await screen.findByRole("list", { name: "Messages" });
    expect(list.textContent).not.toMatch(/run time|tokens/);
  });
});

describe("a submission that is refused or unconfirmed", () => {
  it("keeps the draft and says why when the API refuses", async () => {
    const view = await open({
      run: () =>
        new Response(
          JSON.stringify({
            error: { code: "quota_exceeded", message: "x", retry_after: 30 },
          }),
          {
            status: 429,
            headers: {
              "Content-Type": "application/json",
              "Retry-After": "30",
            },
          },
        ),
    });
    await view.user.type(view.box, "Keep me");
    await view.user.click(
      within(view.form).getByRole("button", { name: "Send" }),
    );

    const alert = await within(view.form).findByRole("alert");
    expect(alert.textContent).toContain(
      "You have reached the limit for messages",
    );
    expect(alert.textContent).toContain("30 seconds");
    expect(view.box.value).toBe("Keep me");
    expect(view.provisional()).toBeNull();
    expect(
      within(view.form).getByRole("button", { name: "Send" }),
    ).toHaveProperty("disabled", false);
  });

  it("shows the reason for a refused model, in words", async () => {
    const view = await open({
      run: () =>
        new Response(
          JSON.stringify({
            error: { code: "provider_not_configured", message: "x" },
          }),
          {
            status: 503,
            headers: { "Content-Type": "application/json" },
          },
        ),
    });
    await view.user.type(view.box, "Hi");
    await view.user.click(
      within(view.form).getByRole("button", { name: "Send" }),
    );
    const alert = await within(view.form).findByRole("alert");
    expect(alert.textContent).toMatch(
      /selected model can't be used.*temporarily unavailable/i,
    );
    expect(alert.textContent).not.toContain("provider_not_configured");
  });

  it("says the outcome is unknown after a network failure, reads the conversation and does not resend", async () => {
    let reads = 0;
    const view = await open({
      run: () => {
        throw new TypeError("network error");
      },
      detail: () => {
        reads++;
        return jsonResponse(detail([], []));
      },
    });
    await view.user.type(view.box, "Did it go?");
    const before = reads;
    await view.user.click(
      within(view.form).getByRole("button", { name: "Send" }),
    );

    const alert = await within(view.form).findByRole("alert");
    expect(alert.textContent).toContain(
      "couldn't confirm that your message was sent",
    );
    await waitFor(() => {
      expect(reads).toBeGreaterThan(before);
    });
    expect(posts("/runs")).toHaveLength(1);
    expect(view.box.value).toBe("Did it go?");
  });

  it("follows the run of an earlier attempt instead of starting a second one", async () => {
    let attempt = 0;
    const view = await open({
      run: () => {
        attempt++;
        return attempt === 1
          ? new Response("bad gateway", { status: 502 })
          : new Response(
              JSON.stringify({
                error: { code: "run_exists", message: "x", run_id: RUN_ID },
              }),
              { status: 409, headers: { "Content-Type": "application/json" } },
            );
      },
      status: () =>
        jsonResponse({
          id: RUN_ID,
          conversation_id: A,
          status: "completed",
          terminal_code: null,
          selection_mode: "manual",
          requested_model_key: "openai:gpt-6-luna",
          requested_policy: null,
          decision: null,
          message: message(ANSWER_ID, 2, "assistant", "It did go through.", {
            run_id: RUN_ID,
          }),
          usage: null,
          cost_exceeded_reservation: false,
          cancel_requested: false,
          admitted_at: WHEN,
          finished_at: WHEN,
        }),
    });
    await view.user.type(view.box, "Hello?");
    await view.user.click(
      within(view.form).getByRole("button", { name: "Send" }),
    );
    await within(view.form).findByRole("alert");
    // sending anything else is not possible until the user decides
    expect(
      within(view.form).getByRole("button", { name: "Send" }),
    ).toHaveProperty("disabled", true);
    expect(view.box.readOnly).toBe(true);
    await view.user.click(
      within(view.form).getByRole("button", {
        name: "Send the same message again",
      }),
    ); // the user's explicit resend

    expect(await screen.findByText("It did go through.")).toBeDefined();
    const ids = await Promise.all(
      posts("/runs").map(
        async (r) =>
          ((await bodyOf(r)) as { client_request_id: string })
            .client_request_id,
      ),
    );
    expect(ids).toHaveLength(2);
    expect(ids[0]).toBe(ids[1]); // one logical submission
    expect(view.box.value).toBe(""); // the message was taken by the server
  });
});

describe("a run that loses its stream", () => {
  it("reads the saved result from the run status", async () => {
    const feed = new Feed();
    const view = await open({
      run: viaFeed(feed),
      status: () =>
        jsonResponse({
          id: RUN_ID,
          conversation_id: A,
          status: "completed",
          terminal_code: null,
          selection_mode: "manual",
          requested_model_key: "openai:gpt-6-luna",
          requested_policy: null,
          decision: null,
          message: message(ANSWER_ID, 2, "assistant", "Saved answer", {
            run_id: RUN_ID,
          }),
          usage: null,
          cost_exceeded_reservation: false,
          cancel_requested: false,
          admitted_at: WHEN,
          finished_at: WHEN,
        }),
      detail: () =>
        jsonResponse(
          posts("/runs").length > 0
            ? saved("Hi", "Saved answer")
            : detail([], []),
        ),
    });
    await view.user.type(view.box, "Hi");
    await view.user.click(
      within(view.form).getByRole("button", { name: "Send" }),
    );
    feed.started();
    feed.delta("Partial te");
    expect(await screen.findByText("Partial te")).toBeDefined();

    feed.end(); // no terminal event

    expect(await screen.findByText("Saved answer")).toBeDefined();
    expect(screen.queryByText("Partial te")).toBeNull();
    expect(view.provisional()).toBeNull();
    expect(posts("/runs")).toHaveLength(1);
  });

  it("shows when it is checking, and offers a manual check when it gives up", async () => {
    const feed = new Feed();
    const view = await open({
      run: viaFeed(feed),
      status: () => new Response("down", { status: 503 }),
    });
    await view.user.type(view.box, "Hi");
    await view.user.click(
      within(view.form).getByRole("button", { name: "Send" }),
    );
    feed.started();
    await screen.findByText("Generating…");
    feed.end();

    expect(await screen.findByText(/connection was lost/i)).toBeDefined();
    // (the bounded reading is exercised with short delays in the hook's tests)
    expect(
      within(view.form).getByRole("button", { name: "Stop" }),
    ).toBeDefined();
  });
});

describe("stopping a run", () => {
  it("requests it once, stays pending, and shows the stopped answer the server saved", async () => {
    const feed = new Feed();
    let finished = false;
    const view = await open({
      run: viaFeed(feed),
      cancel: () =>
        jsonResponse(
          { run_id: RUN_ID, status: "streaming", cancel_requested: true },
          202,
        ),
      detail: () =>
        jsonResponse(
          finished
            ? saved(
                "Tell me",
                "Partial",
                { status: "cancelled", terminal_code: "cancel_requested" },
                "incomplete",
              )
            : detail([], []),
        ),
    });
    await view.user.type(view.box, "Tell me");
    await view.user.click(
      within(view.form).getByRole("button", { name: "Send" }),
    );
    feed.started();
    feed.delta("Part");
    await screen.findByText("Part");

    const stop = within(view.form).getByRole("button", { name: "Stop" });
    await view.user.click(stop);
    await view.user.click(stop);
    await screen.findByText(/Stopping…/);

    // the request was accepted, which is not the end: the stream is still read
    feed.delta("ial");
    expect(await screen.findByText("Partial")).toBeDefined();
    expect(posts("/cancel")).toHaveLength(1);
    expect(new URL(posts("/cancel")[0]?.url ?? "http://x").pathname).toBe(
      `/api/v1/chat/runs/${RUN_ID}/cancel`,
    );

    finished = true;
    feed.cancelled("Partial");
    await waitFor(() => {
      expect(view.provisional()).toBeNull();
    });
    const note = await screen.findByRole("note");
    expect(note.textContent).toContain("Incomplete answer: stopped");
    expect(screen.queryByText(/Stopping…/)).toBeNull();
    expect(
      within(view.form).getByRole("button", { name: "Send" }),
    ).toBeDefined();
  });

  it("says so when the answer finished before it could be stopped", async () => {
    const feed = new Feed();
    const view = await open({
      run: viaFeed(feed),
      cancel: () =>
        jsonResponse(
          { run_id: RUN_ID, status: "streaming", cancel_requested: true },
          202,
        ),
      detail: () =>
        jsonResponse(
          posts("/runs").length > 0 ? saved("Hi", "Whole") : detail([], []),
        ),
    });
    await view.user.type(view.box, "Hi");
    await view.user.click(
      within(view.form).getByRole("button", { name: "Send" }),
    );
    feed.started();
    await screen.findByText("Generating…");
    await view.user.click(
      within(view.form).getByRole("button", { name: "Stop" }),
    );
    await waitFor(() => {
      expect(posts("/cancel")).toHaveLength(1);
    });

    feed.completed("Whole");

    expect(
      await screen.findByText(
        "The answer finished before it could be stopped.",
      ),
    ).toBeDefined();
  });

  it("says a run that failed first ended before it could be stopped, as the failure it was", async () => {
    const feed = new Feed();
    let finished = false;
    const view = await open({
      run: viaFeed(feed),
      cancel: () =>
        jsonResponse(
          { run_id: RUN_ID, status: "streaming", cancel_requested: true },
          202,
        ),
      detail: () =>
        jsonResponse(
          finished
            ? saved(
                "Hi",
                "Partial text",
                { status: "failed", terminal_code: "incomplete_output" },
                "incomplete",
              )
            : detail([], []),
        ),
    });
    await view.user.type(view.box, "Hi");
    await view.user.click(
      within(view.form).getByRole("button", { name: "Send" }),
    );
    feed.started();
    feed.delta("Partial text");
    await screen.findByText("Partial text");
    await view.user.click(
      within(view.form).getByRole("button", { name: "Stop" }),
    );
    await waitFor(() => {
      expect(posts("/cancel")).toHaveLength(1);
    });

    finished = true;
    feed.failed("Partial text", "provider_timeout");

    // once the saved conversation holds the run: its partial answer keeps the
    // failure label and reason the server committed, and the stop request is
    // explained as having come too late
    await waitFor(() => {
      expect(view.provisional()).toBeNull();
    });
    expect(
      screen.getByText("The run failed before it could be stopped."),
    ).toBeDefined();
    expect(screen.getByText("Partial text")).toBeDefined();
    const notes = screen.getAllByRole("note").map((n) => n.textContent);
    expect(
      notes.some((n) => n.startsWith("Incomplete answer: the run failed")),
    ).toBe(true);
    // nothing presents the failed run as stopped or cancelled
    expect(screen.queryByText(/Stopping…/)).toBeNull();
    expect(notes.filter((n) => /\bstopped\b|\bcancel/i.test(n))).toEqual([
      "The run failed before it could be stopped.",
    ]);
  });

  it("does not claim a stop that failed", async () => {
    const feed = new Feed();
    const view = await open({
      run: viaFeed(feed),
      cancel: () => new Response("down", { status: 500 }),
    });
    await view.user.type(view.box, "Hi");
    await view.user.click(
      within(view.form).getByRole("button", { name: "Send" }),
    );
    feed.started();
    await screen.findByText("Generating…");
    await view.user.click(
      within(view.form).getByRole("button", { name: "Stop" }),
    );

    const alert = await within(view.form).findByRole("alert");
    expect(alert.textContent).toContain("Stopping could not be requested");
    expect(alert.textContent).not.toMatch(/stopped|cancelled/i);
    expect(screen.queryByText(/Stopping…/)).toBeNull();
  });
});

describe("results the server committed", () => {
  it("does not keep provisional text when the stopped run saved no answer", async () => {
    const feed = new Feed();
    const view = await open({
      run: viaFeed(feed),
      cancel: () =>
        jsonResponse(
          { run_id: RUN_ID, status: "streaming", cancel_requested: true },
          202,
        ),
      detail: () =>
        jsonResponse(
          posts("/runs").length > 0
            ? saved("Hi", null, {
                status: "cancelled",
                terminal_code: "cancel_requested",
              })
            : detail([], []),
        ),
    });
    await view.user.type(view.box, "Hi");
    await view.user.click(
      within(view.form).getByRole("button", { name: "Send" }),
    );
    feed.started();
    feed.delta("Words that were never saved");
    await screen.findByText("Words that were never saved");

    feed.cancelled(null);

    await waitFor(() => {
      expect(screen.queryByText("Words that were never saved")).toBeNull();
    });
    const note = await screen.findByRole("note");
    expect(note.textContent).toContain("No text was produced");
    expect(view.provisional()).toBeNull();
  });
});

describe("an unresolved submission", () => {
  it("blocks other messages and offers an explicit resend or discard", async () => {
    const view = await open({
      run: () => {
        throw new TypeError("network error");
      },
    });
    await view.user.type(view.box, "Did it go?");
    await view.user.click(
      within(view.form).getByRole("button", { name: "Send" }),
    );

    const alert = await within(view.form).findByRole("alert");
    expect(alert.textContent).toContain(
      "couldn't confirm that your message was sent",
    );
    expect(view.box.readOnly).toBe(true);
    expect(
      within(view.form).getByRole("button", { name: "Send" }),
    ).toHaveProperty("disabled", true);
    await view.user.keyboard("{Enter}");
    expect(posts("/runs")).toHaveLength(1);

    await view.user.click(
      within(view.form).getByRole("button", { name: "Discard it" }),
    );

    expect(view.box.readOnly).toBe(false);
    expect(view.box.value).toBe("Did it go?"); // the draft stays with the user
    expect(within(view.form).queryByRole("alert")).toBeNull();
    expect(
      within(view.form).getByRole("button", { name: "Send" }),
    ).toHaveProperty("disabled", false);
    expect(posts("/runs")).toHaveLength(1); // nothing was sent again
  });
});

describe("opening and leaving a conversation with a run", () => {
  it("follows a run that is still active in the saved conversation", async () => {
    let reads = 0;
    await open({
      detail: () =>
        jsonResponse(
          reads++ < 1
            ? detail(
                [message(USER_ID, 1, "user", "Question", { run_id: RUN_ID })],
                [savedRun({ status: "streaming", finished_at: null })],
              )
            : saved("Question", "Answer after reload"),
        ),
      status: () =>
        jsonResponse({
          id: RUN_ID,
          conversation_id: A,
          status: "completed",
          terminal_code: null,
          selection_mode: "manual",
          requested_model_key: "openai:gpt-6-luna",
          requested_policy: null,
          decision: null,
          message: message(ANSWER_ID, 2, "assistant", "Answer after reload", {
            run_id: RUN_ID,
          }),
          usage: null,
          cost_exceeded_reservation: false,
          cancel_requested: false,
          admitted_at: WHEN,
          finished_at: WHEN,
        }),
    });

    expect(await screen.findByText("Answer after reload")).toBeDefined();
    expect(screen.getByText("Question")).toBeDefined();
    expect(posts("/runs")).toHaveLength(0); // nothing was sent: the run was only followed
    expect(
      requests.filter(
        (r) =>
          r.method === "GET" &&
          new URL(r.url).pathname === `/api/v1/chat/runs/${RUN_ID}`,
      ).length,
    ).toBeGreaterThan(0);
  });

  it("ends the stream when the conversation is left, and shows nothing of it in the next one", async () => {
    const feed = new Feed();
    const view = await open({ run: viaFeed(feed) });
    await view.user.type(view.box, "Hi");
    await view.user.click(
      within(view.form).getByRole("button", { name: "Send" }),
    );
    feed.started();
    feed.delta("In the first conversation");
    await screen.findByText("In the first conversation");
    const sent = posts("/runs")[0];

    await view.user.click(
      sidebar().getAllByRole("link")[1] ??
        (() => {
          throw new Error("no link");
        })(),
    );

    expect(sent?.signal.aborted).toBe(true);
    await screen.findByRole("form", { name: "Message composer" });
    expect(screen.queryByText("In the first conversation")).toBeNull();
    expect(screen.queryByText("Generating…")).toBeNull();
    expect(
      within(screen.getByRole("form", { name: "Message composer" })).getByRole(
        "button",
        { name: "Send" },
      ),
    ).toBeDefined();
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
      sidebar().getByRole("button", { name: "Actions for Conversation" }),
    );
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
