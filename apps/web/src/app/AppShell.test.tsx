import {
  act,
  cleanup,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import {
  createMemoryRouter,
  type DataRouter,
  type RouteObject,
} from "react-router";
import { RouterProvider } from "react-router/dom";
import {
  afterEach,
  beforeEach,
  describe,
  expect,
  it,
  type MockInstance,
  vi,
} from "vitest";

import {
  AuthActionsProvider,
  CurrentUserProvider,
  DemoSessionProvider,
} from "@/features/auth";
import { stubApi } from "@/testing/api";
import { resetAuth0 } from "@/testing/auth0";

import { QueryProvider } from "./QueryProvider";
import { routes } from "./routes";

// The SDK is replaced by the test-owned stand-in: authenticated by default
// (resetAuth0), so these tests cover the shell and routes behind the guard.
vi.mock("@auth0/auth0-react", () => import("@/testing/auth0"));

const routers: DataRouter[] = [];
let consoleError: MockInstance<typeof console.error>;

// Tailwind's lg media condition, which the drawer evaluates with matchMedia.
const DESKTOP_MEDIA_QUERY = "(width >= 64rem)";

// jsdom has no matchMedia: a controllable stand-in for the viewport width.
function stubViewport(desktop: boolean) {
  const listeners = new Set<() => void>();
  const queries: string[] = [];
  const list = {
    matches: desktop,
    addEventListener: (_type: "change", listener: () => void) => {
      listeners.add(listener);
    },
    removeEventListener: (_type: "change", listener: () => void) => {
      listeners.delete(listener);
    },
  };
  vi.stubGlobal(
    "matchMedia",
    vi.fn((query: string) => {
      queries.push(query);
      return list;
    }),
  );
  return {
    queries,
    listeners,
    setDesktop(value: boolean) {
      list.matches = value;
      for (const listener of [...listeners]) {
        listener();
      }
    },
  };
}

function renderAt(path: string, routeObjects: RouteObject[] = routes) {
  const router = createMemoryRouter(routeObjects, { initialEntries: [path] });
  routers.push(router);
  render(
    <AuthActionsProvider>
      <CurrentUserProvider>
        <DemoSessionProvider>
          <QueryProvider>
            <RouterProvider router={router} />
          </QueryProvider>
        </DemoSessionProvider>
      </CurrentUserProvider>
    </AuthActionsProvider>,
  );
  return router;
}

// Copies the production routes, applying `change` to every route object.
function mapRoutes(
  routeObjects: RouteObject[],
  change: (route: RouteObject) => RouteObject,
): RouteObject[] {
  return routeObjects.map((route) => {
    const changed = change(route);
    if (changed.index === true || changed.children === undefined) {
      return changed;
    }
    return { ...changed, children: mapRoutes(changed.children, change) };
  });
}

function withRoute(
  id: string | undefined,
  path: string | undefined,
  extra: Partial<RouteObject>,
): RouteObject[] {
  return mapRoutes(routes, (route) =>
    (id !== undefined && route.id === id) ||
    (path !== undefined && route.path === path)
      ? ({ ...route, ...extra } as RouteObject)
      : route,
  );
}

// The Workspace route (Task 3.9.2 selects the conversation in the address).
const WORKSPACE_PATH = "workspace/:conversationId?";

// Synthetic, non-functional marker that must never be rendered (not a credential).
const SECRET = "Synthetic-Failure-Detail-5d21e8"; // gitleaks:allow

function fail(): never {
  throw new Error(SECRET);
}

async function findShell() {
  return screen.findByRole("banner");
}

function primaryNav() {
  return screen.getByRole("navigation", { name: "Primary" });
}

beforeEach(() => {
  resetAuth0();
  stubApi();
  consoleError = vi.spyOn(console, "error");
  stubViewport(false);
});

afterEach(() => {
  cleanup();
  for (const router of routers.splice(0)) {
    router.dispose();
  }
  vi.unstubAllGlobals();
});

describe("application shell", () => {
  it("renders one banner, one main, one h1 and the wordmark once", async () => {
    renderAt("/workspace");

    await findShell();
    expect(screen.getAllByRole("banner")).toHaveLength(1);
    expect(screen.getAllByRole("main")).toHaveLength(1);
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(screen.getAllByText("AI Engineering Lab")).toHaveLength(1);
    expect(
      within(screen.getByRole("main")).getByRole("heading", {
        level: 1,
        name: "Workspace",
      }),
    ).toBeDefined();
    expect(consoleError).not.toHaveBeenCalled();
  });

  it("makes the skip link the first focusable element, targeting main", async () => {
    const user = userEvent.setup();
    renderAt("/workspace");
    await findShell();

    await user.tab();

    const skipLink = screen.getByRole("link", {
      name: "Skip to main content",
    });
    expect(document.activeElement).toBe(skipLink);
    const main = screen.getByRole("main");
    expect(main.id).not.toBe("");
    expect(skipLink.getAttribute("href")).toBe(`#${main.id}`);
  });

  it("shows the shell around Not Found pages", async () => {
    renderAt("/research");

    await findShell();
    expect(
      within(screen.getByRole("main")).getByRole("heading", {
        level: 1,
        name: "Page not found",
      }),
    ).toBeDefined();
    expect(primaryNav()).toBeDefined();
  });
});

describe("primary navigation", () => {
  it("lists exactly the four destinations in order", async () => {
    renderAt("/workspace");
    await findShell();

    const items = within(primaryNav()).getAllByRole("listitem");
    expect(items.map((item) => item.textContent)).toEqual([
      "Workspace",
      "Documents & Collections Coming soon",
      "Agent Research Coming soon",
      "Evaluations Coming soon",
    ]);
  });

  it("marks Workspace as the current page only on /workspace", async () => {
    renderAt("/workspace");
    await findShell();

    const workspace = within(primaryNav()).getByRole("link", {
      name: "Workspace",
    });
    expect(workspace.getAttribute("href")).toBe("/workspace");
    expect(workspace.getAttribute("aria-current")).toBe("page");
  });

  it("does not mark Workspace as current on other pages", async () => {
    renderAt("/does-not-exist");
    await findShell();

    const workspace = within(primaryNav()).getByRole("link", {
      name: "Workspace",
    });
    expect(workspace.hasAttribute("aria-current")).toBe(false);
  });

  it.each(["Documents & Collections", "Agent Research", "Evaluations"])(
    "shows %s as an unavailable entry",
    async (label) => {
      const user = userEvent.setup();
      const router = renderAt("/workspace");
      await findShell();

      const entry = within(primaryNav()).getByRole("link", {
        name: `${label} Coming soon`,
      });
      expect(entry.getAttribute("aria-disabled")).toBe("true");
      expect(entry.hasAttribute("href")).toBe(false);
      expect(entry.hasAttribute("tabindex")).toBe(false);
      expect(entry.tagName).not.toBe("A");
      expect(entry.textContent).toContain("Coming soon");

      await user.click(entry);
      expect(router.state.location.pathname).toBe("/workspace");
    },
  );

  it("never focuses unavailable entries with the keyboard", async () => {
    const user = userEvent.setup();
    renderAt("/workspace");
    await findShell();

    const unavailable = within(primaryNav())
      .getAllByRole("link")
      .filter((link) => link.getAttribute("aria-disabled") === "true");
    expect(unavailable).toHaveLength(3);
    for (let i = 0; i < 10; i += 1) {
      await user.tab();
      expect(unavailable).not.toContain(document.activeElement);
    }
  });

  it.each(["/documents", "/research", "/evaluations"])(
    "registers no route for %s",
    async (path) => {
      renderAt(path);
      expect(
        await screen.findByRole("heading", {
          level: 1,
          name: "Page not found",
        }),
      ).toBeDefined();
    },
  );

  it("navigates to /workspace through the Workspace entry", async () => {
    const user = userEvent.setup();
    const router = renderAt("/does-not-exist");
    await findShell();

    await user.click(
      within(primaryNav()).getByRole("link", { name: "Workspace" }),
    );

    expect(
      await screen.findByRole("heading", { level: 1, name: "Workspace" }),
    ).toBeDefined();
    expect(router.state.location.pathname).toBe("/workspace");
  });
});

describe("desktop sidebar toggle", () => {
  it("collapses and expands the sidebar, keeping labels accessible", async () => {
    const user = userEvent.setup();
    renderAt("/workspace");
    await findShell();

    const toggle = screen.getByRole("button", { name: "Toggle sidebar" });
    const sidebarId = toggle.getAttribute("aria-controls");
    expect(sidebarId).toBeTruthy();
    const sidebar = document.getElementById(sidebarId ?? "");
    expect(sidebar).not.toBeNull();
    expect(sidebar?.contains(primaryNav())).toBe(true);
    expect(toggle.getAttribute("aria-expanded")).toBe("true");

    await user.click(toggle);

    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    const nav = within(primaryNav());
    expect(nav.getByRole("link", { name: "Workspace" })).toBeDefined();
    expect(
      nav.getByRole("link", { name: "Documents & Collections Coming soon" }),
    ).toBeDefined();
    expect(
      nav.getByRole("link", { name: "Agent Research Coming soon" }),
    ).toBeDefined();
    expect(
      nav.getByRole("link", { name: "Evaluations Coming soon" }),
    ).toBeDefined();

    await user.click(toggle);
    expect(toggle.getAttribute("aria-expanded")).toBe("true");
  });

  it("shows destination names as tooltips only while collapsed", async () => {
    const user = userEvent.setup();
    renderAt("/workspace");
    await findShell();
    const nav = within(primaryNav());

    await user.hover(nav.getByRole("link", { name: "Workspace" }));
    expect(screen.queryByRole("tooltip")).toBeNull();

    await user.click(screen.getByRole("button", { name: "Toggle sidebar" }));

    await user.hover(nav.getByRole("link", { name: "Workspace" }));
    expect((await screen.findByRole("tooltip")).textContent).toBe("Workspace");
    // jsdom has no geometry for Radix's hover grace area: dismiss explicitly.
    await user.keyboard("{Escape}");
    await waitFor(() => {
      expect(screen.queryByRole("tooltip")).toBeNull();
    });

    await user.hover(
      nav.getByRole("link", { name: "Agent Research Coming soon" }),
    );
    expect((await screen.findByRole("tooltip")).textContent).toBe(
      "Agent Research — Coming soon",
    );

    // Accessible names are unchanged by the tooltips.
    expect(nav.getByRole("link", { name: "Workspace" })).toBeDefined();
    expect(
      nav.getByRole("link", { name: "Evaluations Coming soon" }),
    ).toBeDefined();
  });

  it("shows the collapsed Workspace tooltip on keyboard focus", async () => {
    const user = userEvent.setup();
    renderAt("/workspace");
    await findShell();
    const toggle = screen.getByRole("button", { name: "Toggle sidebar" });
    await user.click(toggle);
    const workspace = within(primaryNav()).getByRole("link", {
      name: "Workspace",
    });

    for (let i = 0; i < 10 && document.activeElement !== workspace; i += 1) {
      await user.tab();
    }
    expect(document.activeElement).toBe(workspace);

    expect((await screen.findByRole("tooltip")).textContent).toBe("Workspace");

    await user.keyboard("{Escape}");
    await waitFor(() => {
      expect(screen.queryByRole("tooltip")).toBeNull();
    });
    expect(document.activeElement).toBe(workspace);
  });

  it("operates with the keyboard", async () => {
    const user = userEvent.setup();
    renderAt("/workspace");
    await findShell();

    const toggle = screen.getByRole("button", { name: "Toggle sidebar" });
    toggle.focus();
    await user.keyboard("{Enter}");
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    await user.keyboard(" ");
    expect(toggle.getAttribute("aria-expanded")).toBe("true");
  });
});

describe("mobile navigation drawer", () => {
  it("always renders the drawer button and the desktop sidebar", async () => {
    renderAt("/workspace");
    await findShell();

    expect(
      screen.getByRole("button", { name: "Open navigation" }),
    ).toBeDefined();
    expect(
      screen.getByRole("button", { name: "Toggle sidebar" }),
    ).toBeDefined();
    expect(primaryNav()).toBeDefined();
  });

  it("opens, traps focus, closes with Escape and restores focus", async () => {
    const user = userEvent.setup();
    renderAt("/workspace");
    await findShell();
    const trigger = screen.getByRole("button", { name: "Open navigation" });

    await user.click(trigger);

    const dialog = await screen.findByRole("dialog", { name: "Navigation" });
    expect(dialog.contains(document.activeElement)).toBe(true);
    const nav = within(dialog).getByRole("navigation", { name: "Primary" });
    expect(within(nav).getAllByRole("listitem")).toHaveLength(4);
    expect(
      within(nav)
        .getByRole("link", { name: "Workspace" })
        .getAttribute("aria-current"),
    ).toBe("page");

    for (let i = 0; i < 6; i += 1) {
      await user.tab();
      expect(dialog.contains(document.activeElement)).toBe(true);
    }

    await user.keyboard("{Escape}");

    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    expect(document.activeElement).toBe(trigger);
  });

  it("closes when Workspace is chosen", async () => {
    const user = userEvent.setup();
    const router = renderAt("/does-not-exist");
    await findShell();

    await user.click(screen.getByRole("button", { name: "Open navigation" }));
    const dialog = await screen.findByRole("dialog", { name: "Navigation" });
    await user.click(within(dialog).getByRole("link", { name: "Workspace" }));

    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    expect(router.state.location.pathname).toBe("/workspace");
    expect(
      screen.getByRole("heading", { level: 1, name: "Workspace" }),
    ).toBeDefined();
  });

  it("stays open when the viewport stays narrow", async () => {
    const user = userEvent.setup();
    const viewport = stubViewport(false);
    renderAt("/workspace");
    await findShell();
    await user.click(screen.getByRole("button", { name: "Open navigation" }));
    await screen.findByRole("dialog", { name: "Navigation" });

    act(() => {
      viewport.setDesktop(false);
    });

    expect(screen.getByRole("dialog", { name: "Navigation" })).toBeDefined();
  });

  it("opens and closes where matchMedia does not exist", async () => {
    // Real jsdom, without the stand-in from beforeEach.
    vi.unstubAllGlobals();
    expect(typeof window.matchMedia).not.toBe("function");
    const user = userEvent.setup();
    renderAt("/workspace");
    await findShell();

    await user.click(screen.getByRole("button", { name: "Open navigation" }));
    await screen.findByRole("dialog", { name: "Navigation" });
    await user.keyboard("{Escape}");

    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    expect(consoleError).not.toHaveBeenCalled();
  });

  it("uses Tailwind's lg media condition and stops listening when closed", async () => {
    const user = userEvent.setup();
    const viewport = stubViewport(false);
    renderAt("/workspace");
    await findShell();
    expect(viewport.listeners.size).toBe(0);

    await user.click(screen.getByRole("button", { name: "Open navigation" }));
    await screen.findByRole("dialog", { name: "Navigation" });
    expect(viewport.queries).toEqual([DESKTOP_MEDIA_QUERY]);
    expect(viewport.listeners.size).toBe(1);

    await user.keyboard("{Escape}");
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    expect(viewport.listeners.size).toBe(0);
  });

  it("closes without leaving overlay, scroll lock or focus trap when widened", async () => {
    const user = userEvent.setup();
    const viewport = stubViewport(false);
    renderAt("/workspace");
    await findShell();
    await user.click(screen.getByRole("button", { name: "Open navigation" }));
    await screen.findByRole("dialog", { name: "Navigation" });

    act(() => {
      viewport.setDesktop(true);
    });

    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    expect(document.querySelector("[data-slot='sheet-overlay']")).toBeNull();
    expect(document.body.style.pointerEvents).toBe("");
    expect(document.body.hasAttribute("data-scroll-locked")).toBe(false);
    expect(document.querySelector("[aria-hidden='true'] main")).toBeNull();
    expect(document.querySelector("[data-radix-focus-guard]")).toBeNull();
    // The rest of the page is operable again.
    expect(screen.getByRole("banner")).toBeDefined();
    expect(primaryNav()).toBeDefined();
  });
});

describe("states", () => {
  it("shows Loading… in a status element while navigating", async () => {
    const user = userEvent.setup();
    let release: () => void = () => undefined;
    const pending = new Promise<null>((resolve) => {
      release = () => {
        resolve(null);
      };
    });
    renderAt(
      "/does-not-exist",
      withRoute(undefined, WORKSPACE_PATH, { loader: () => pending }),
    );
    await findShell();
    expect(screen.queryByText(/Loading/)).toBeNull();

    await user.click(screen.getByRole("link", { name: "Go to the workspace" }));

    const status = await screen.findByRole("status");
    await waitFor(() => {
      expect(status.textContent).toBe("Loading…");
    });
    expect(screen.getByRole("banner").parentElement?.contains(status)).toBe(
      true,
    );

    await act(async () => {
      release();
      await pending;
    });

    expect(
      await screen.findByRole("heading", { level: 1, name: "Workspace" }),
    ).toBeDefined();
    expect(screen.queryByText(/Loading/)).toBeNull();
  });

  it("shows an honest empty Workspace with only working controls", async () => {
    renderAt("/workspace");
    await findShell();

    const main = within(screen.getByRole("main"));
    expect(
      main.getByRole("heading", { level: 1, name: "Workspace" }),
    ).toBeDefined();
    expect(await main.findByText("No conversations yet")).toBeDefined();
    expect(main.getByText("Select or create a conversation")).toBeDefined();
    // Creating a conversation works; nothing offers to send a message.
    expect(
      main.getByRole("button", { name: "New conversation" }),
    ).toBeDefined();
    expect(main.queryByRole("textbox")).toBeNull();
    expect(main.queryByRole("button", { name: "Send" })).toBeNull();
    expect(screen.queryByText(/Loading/)).toBeNull();
  });

  it.each([
    ["loader", { loader: fail }],
    ["render", { Component: fail }],
  ] as const)(
    "handles a Workspace %s error inside the shell",
    async (_kind, extra) => {
      consoleError.mockImplementation(() => undefined);
      renderAt("/workspace", withRoute(undefined, WORKSPACE_PATH, extra));

      const main = within(await screen.findByRole("main"));
      expect(
        await main.findByRole("heading", {
          level: 1,
          name: "Something went wrong",
        }),
      ).toBeDefined();
      expect(screen.getAllByRole("banner")).toHaveLength(1);
      expect(primaryNav()).toBeDefined();
      expect(
        screen.getByRole("button", { name: "Open navigation" }),
      ).toBeDefined();
      expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
      expect(document.body.textContent).not.toContain(SECRET);
    },
  );

  it.each([
    ["loader", { loader: fail }],
    ["render", { Component: fail }],
  ] as const)(
    "handles a shell %s error without the shell",
    async (_kind, extra) => {
      consoleError.mockImplementation(() => undefined);
      renderAt("/workspace", withRoute("root", undefined, extra));

      expect(
        await screen.findByRole("heading", {
          level: 1,
          name: "Something went wrong",
        }),
      ).toBeDefined();
      expect(screen.queryByRole("banner")).toBeNull();
      expect(screen.queryByRole("navigation")).toBeNull();
      expect(screen.getAllByRole("main")).toHaveLength(1);
      expect(document.body.textContent).not.toContain(SECRET);
    },
  );
});
