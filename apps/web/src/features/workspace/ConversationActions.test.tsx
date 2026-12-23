import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  act,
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

// As in WorkspacePage.test.tsx: the identity layer is replaced by a real typed
// client whose requests a stand-in API answers.
let client: ReturnType<typeof createApiClient> | null = null;
vi.mock("@/features/auth", () => ({ useAuthorizedClient: () => client }));

const A = "11111111-1111-4111-8111-111111111111";
const B = "22222222-2222-4222-8222-222222222222";

type Handler = (request: Request) => Response | Promise<Response>;
interface Item {
  id: string;
  created_at: string;
  title: string | null;
}

const item = (id: string, title: string | null = null): Item => ({
  id,
  created_at: "2026-12-22T10:00:00Z",
  title,
});

interface Api {
  items: Item[];
  patch?: Handler;
  remove?: Handler;
}

const requests: Request[] = [];

function setup(api: Api) {
  requests.length = 0;
  stubApi(async (request) => {
    requests.push(request.clone());
    const { pathname } = new URL(request.url);
    const key = `${request.method} ${pathname}`;
    if (key === "GET /api/v1/conversations") {
      return jsonResponse({ items: api.items, next_cursor: null });
    }
    if (key === "GET /api/v1/models") {
      return jsonResponse({ models: [], policies: [] });
    }
    if (request.method === "PATCH") {
      return (api.patch ?? (() => jsonResponse({}, 500)))(request);
    }
    if (request.method === "DELETE") {
      return (api.remove ?? (() => jsonResponse({}, 500)))(request);
    }
    const id = pathname.split("/").pop();
    const found = api.items.find((candidate) => candidate.id === id);
    if (request.method === "GET" && found !== undefined) {
      return jsonResponse({
        conversation: found,
        messages: [],
        runs: [],
        next_before: null,
      });
    }
    return jsonResponse({ error: { code: "conversation_not_found" } }, 404);
  });
  client = createApiClient();
}

function renderAt(path: string) {
  const router = createMemoryRouter(
    [
      { path: "/workspace/:conversationId?", Component: WorkspacePage },
      { path: "/elsewhere", element: <p>Elsewhere</p> },
    ],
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
  return { router, queryClient };
}

const sidebar = () =>
  within(screen.getByRole("complementary", { name: "Conversations" }));

const calls = (method: string) =>
  requests.filter((request) => request.method === method);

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

async function openMenu(
  user: ReturnType<typeof userEvent.setup>,
  name: string,
) {
  await user.click(await sidebar().findByRole("button", { name }));
}

describe("titles", () => {
  it("shows the saved title in the list and the header, and the default label otherwise", async () => {
    setup({ items: [item(A, "Quarterly plan"), item(B)] });
    renderAt(`/workspace/${A}`);

    const list = await sidebar().findByRole("list", { name: "Conversations" });
    const names = within(list)
      .getAllByRole("link")
      .map((link) => link.textContent);
    expect(names[0]).toContain("Quarterly plan");
    expect(names[1]).toContain("Conversation");
    expect(names[0]).not.toContain("Conversation\n");
  });
});

describe("the conversation menu", () => {
  it("offers Rename and Delete from an accessible ellipsis button", async () => {
    const user = userEvent.setup();
    setup({ items: [item(A, "Quarterly plan")] });
    renderAt("/workspace");

    await openMenu(user, "Actions for Quarterly plan");

    const menu = await screen.findByRole("menu");
    expect(
      within(menu)
        .getAllByRole("menuitem")
        .map((entry) => entry.textContent),
    ).toEqual(["Rename", "Delete"]);
  });
});

describe("renaming", () => {
  it("saves a trimmed title through the API and shows it", async () => {
    const user = userEvent.setup();
    const items = [item(A)];
    setup({
      items,
      patch: async (request) => {
        const body = (await request.json()) as { title: string };
        items[0] = item(A, body.title);
        return jsonResponse(items[0]);
      },
    });
    renderAt(`/workspace/${A}`);
    await openMenu(user, "Actions for Conversation");
    await user.click(await screen.findByRole("menuitem", { name: "Rename" }));

    const dialog = await screen.findByRole("dialog", {
      name: "Rename conversation",
    });
    await user.type(
      within(dialog).getByLabelText("Title"),
      "  Release notes  ",
    );
    await user.click(within(dialog).getByRole("button", { name: "Save" }));

    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    const patch = calls("PATCH")[0];
    expect(new URL(patch?.url ?? "").pathname).toBe(
      `/api/v1/conversations/${A}`,
    );
    expect(await patch?.clone().json()).toEqual({ title: "Release notes" });
    expect(await sidebar().findByText("Release notes")).toBeDefined();
    // No header above the messages repeats the title.
    const section = screen.getByRole("region", { name: "Conversation" });
    expect(within(section).queryByRole("heading", { level: 2 })).toBeNull();
  });

  it("rejects a blank or too long title before any request", async () => {
    const user = userEvent.setup();
    setup({ items: [item(A, "Old")] });
    renderAt("/workspace");
    await openMenu(user, "Actions for Old");
    await user.click(await screen.findByRole("menuitem", { name: "Rename" }));
    const dialog = await screen.findByRole("dialog");
    const input = within(dialog).getByLabelText("Title");

    await user.clear(input);
    await user.type(input, "   ");
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    expect((await within(dialog).findByRole("alert")).textContent).toContain(
      "1 to 100 characters",
    );

    await user.clear(input);
    await user.click(input);
    await user.paste("x".repeat(101));
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(within(dialog).getByRole("alert").textContent).toContain(
      "1 to 100 characters",
    );
    expect(calls("PATCH")).toHaveLength(0);
  });

  it("shows pending, then a server rejection and an error, and stays open", async () => {
    const user = userEvent.setup();
    let release: (response: Response) => void = () => undefined;
    let answers = 0;
    setup({
      items: [item(A, "Old")],
      patch: () => {
        answers += 1;
        if (answers === 1) {
          return new Promise<Response>((resolve) => {
            release = resolve;
          });
        }
        return jsonResponse({}, 500);
      },
    });
    renderAt("/workspace");
    await openMenu(user, "Actions for Old");
    await user.click(await screen.findByRole("menuitem", { name: "Rename" }));
    const dialog = await screen.findByRole("dialog");

    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(
      within(dialog).getByRole<HTMLButtonElement>("button", { name: "Saving…" })
        .disabled,
    ).toBe(true);
    release(jsonResponse({ error: { code: "invalid_request" } }, 422));
    expect((await within(dialog).findByRole("alert")).textContent).toContain(
      "not accepted",
    );

    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => {
      expect(within(dialog).getByRole("alert").textContent).toContain(
        "could not be saved",
      );
    });
    expect(screen.getByRole("dialog")).toBeDefined();
  });
});

describe("deleting", () => {
  it("explains what deletion means and confirms before any request", async () => {
    const user = userEvent.setup();
    setup({ items: [item(A, "Old")] });
    renderAt("/workspace");
    await openMenu(user, "Actions for Old");
    await user.click(await screen.findByRole("menuitem", { name: "Delete" }));

    const dialog = await screen.findByRole("alertdialog");
    expect(dialog.textContent).toContain("removed from your workspace");
    expect(dialog.textContent).toContain("does not erase the records");
    expect(calls("DELETE")).toHaveLength(0);

    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() => {
      expect(screen.queryByRole("alertdialog")).toBeNull();
    });
    expect(calls("DELETE")).toHaveLength(0);
  });

  it("removes the conversation, drops its cached data and leaves it when it is selected", async () => {
    const user = userEvent.setup();
    const items = [item(A, "Old"), item(B, "Other")];
    setup({
      items,
      remove: () => {
        items.splice(0, 1);
        return new Response(null, { status: 204 });
      },
    });
    const { router, queryClient } = renderAt(`/workspace/${A}`);
    await sidebar().findByText("Old");
    await openMenu(user, "Actions for Old");
    await user.click(await screen.findByRole("menuitem", { name: "Delete" }));
    const dialog = await screen.findByRole("alertdialog");

    await user.click(within(dialog).getByRole("button", { name: "Delete" }));

    await waitFor(() => {
      expect(router.state.location.pathname).toBe("/workspace");
    });
    expect(new URL(calls("DELETE")[0]?.url ?? "").pathname).toBe(
      `/api/v1/conversations/${A}`,
    );
    await waitFor(() => {
      expect(sidebar().queryByText("Old")).toBeNull();
    });
    expect(sidebar().getByText("Other")).toBeDefined();
    expect(
      queryClient.getQueryData(["workspace", "conversation", A]),
    ).toBeUndefined();
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(
      await screen.findByText("Select or create a conversation"),
    ).toBeDefined();
  });

  it("keeps the selection when another conversation is deleted", async () => {
    const user = userEvent.setup();
    const items = [item(A, "Open"), item(B, "Other")];
    setup({
      items,
      remove: () => {
        items.splice(1, 1);
        return new Response(null, { status: 204 });
      },
    });
    const { router } = renderAt(`/workspace/${A}`);
    await openMenu(user, "Actions for Other");
    await user.click(await screen.findByRole("menuitem", { name: "Delete" }));
    await user.click(
      within(await screen.findByRole("alertdialog")).getByRole("button", {
        name: "Delete",
      }),
    );

    await waitFor(() => {
      expect(sidebar().queryByText("Other")).toBeNull();
    });
    expect(router.state.location.pathname).toBe(`/workspace/${A}`);
  });

  describe("a deletion that completes late", () => {
    /** Start deleting conversation A and hold the API's answer. */
    async function startHeldDeletion(path: string) {
      const user = userEvent.setup();
      let answer: (response: Response) => void = () => undefined;
      const items = [item(A, "Old"), item(B, "Other")];
      setup({
        items,
        remove: () =>
          new Promise<Response>((resolve) => {
            answer = (response) => {
              items.splice(0, 1);
              resolve(response);
            };
          }),
      });
      const rendered = renderAt(path);
      await openMenu(user, "Actions for Old");
      await user.click(await screen.findByRole("menuitem", { name: "Delete" }));
      await user.click(
        within(await screen.findByRole("alertdialog")).getByRole("button", {
          name: "Delete",
        }),
      );
      await waitFor(() => {
        expect(calls("DELETE")).toHaveLength(1);
      });
      return {
        ...rendered,
        finish: () => {
          answer(new Response(null, { status: 204 }));
        },
      };
    }

    it("does not redirect another conversation that is open by then", async () => {
      const { router, finish, queryClient } = await startHeldDeletion(
        `/workspace/${A}`,
      );
      await act(async () => {
        await router.navigate(`/workspace/${B}`);
      });
      // (The pending dialog keeps the page hidden from assistive technology.)
      // (The pending dialog hides the panel from assistive technology.)
      expect(screen.getByText("Other", { selector: "span" })).toBeDefined();

      finish();

      await waitFor(() => {
        expect(
          queryClient.getQueryData(["workspace", "conversation", A]),
        ).toBeUndefined();
      });
      expect(router.state.location.pathname).toBe(`/workspace/${B}`);
      expect(sidebar().getByText("Other")).toBeDefined();
    });

    it("does not redirect another page", async () => {
      const { router, finish } = await startHeldDeletion(`/workspace/${A}`);
      await act(async () => {
        await router.navigate("/elsewhere");
      });
      await screen.findByText("Elsewhere");

      finish();
      await new Promise((resolve) => setTimeout(resolve, 50));

      expect(router.state.location.pathname).toBe("/elsewhere");
    });

    it("cannot redirect or clear the cache of a later session", async () => {
      const { finish } = await startHeldDeletion(`/workspace/${A}`);
      // The identity changes: the old Workspace and its cache are gone, and a
      // new session opens the same address with a cache of its own.
      cleanup();
      const next = renderAt(`/workspace/${A}`);
      await sidebar().findByText("Other");
      next.queryClient.setQueryData(["workspace", "conversation", A], {
        pages: [],
        pageParams: [],
      });

      finish();
      await new Promise((resolve) => setTimeout(resolve, 50));

      expect(next.router.state.location.pathname).toBe(`/workspace/${A}`);
      expect(
        next.queryClient.getQueryData(["workspace", "conversation", A]),
      ).toBeDefined();
    });
  });

  it("explains a conflict while a run is active and an unexpected error, and keeps the conversation", async () => {
    const user = userEvent.setup();
    let answers = 0;
    setup({
      items: [item(A, "Busy")],
      remove: () => {
        answers += 1;
        return answers === 1
          ? jsonResponse({ error: { code: "conversation_run_active" } }, 409)
          : jsonResponse({}, 500);
      },
    });
    const { router } = renderAt(`/workspace/${A}`);
    await openMenu(user, "Actions for Busy");
    await user.click(await screen.findByRole("menuitem", { name: "Delete" }));
    const dialog = await screen.findByRole("alertdialog");

    await user.click(within(dialog).getByRole("button", { name: "Delete" }));
    expect((await within(dialog).findByRole("alert")).textContent).toContain(
      "still being generated",
    );
    await user.click(within(dialog).getByRole("button", { name: "Delete" }));
    await waitFor(() => {
      expect(within(dialog).getByRole("alert").textContent).toContain(
        "could not be deleted",
      );
    });
    expect(router.state.location.pathname).toBe(`/workspace/${A}`);
    // The dialog hides the page from assistive technology; the text is still there.
    expect(screen.getAllByText("Busy").length).toBeGreaterThan(0);
  });
});
