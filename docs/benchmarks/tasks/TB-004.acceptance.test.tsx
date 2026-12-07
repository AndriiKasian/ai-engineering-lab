// TB-004 frozen acceptance tests (developer tooling; never part of the measured
// implementation). TB-004.acceptance.sh copies this file into the benchmark
// worktree at apps/web/src/__tb004_acceptance__/, runs it with the worktree's own
// Vitest configuration, and removes it again; the evidence snapshot is taken
// before. Test names start with "CHECK NN" and map to the acceptance criteria in
// TB-004.md.
//
// The tests rely only on the public DOM and accessibility contract of TB-004.md
// and on one integration point: src/app/routes.ts exports `routes`, whose tree
// contains the `workspace` route. Loading and error states are exercised through
// the real React Router mechanisms by adding test-only routes next to
// `workspace` (or a failing loader to the top-level route) in a copy of the
// production route tree.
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
import { afterEach, describe, expect, it, vi } from "vitest";

import { routes } from "@/app/routes";

const LABELS = [
  "Workspace",
  "Documents & Collections",
  "Agent Research",
  "Evaluations",
] as const;
const UNAVAILABLE = LABELS.slice(1);
const SECRET = "TB004-SYNTHETIC-ERROR-DETAIL-7f3a9c";

const routers: DataRouter[] = [];

afterEach(() => {
  cleanup();
  for (const router of routers.splice(0)) router.dispose();
});

function copyRoutes(list: RouteObject[]): RouteObject[] {
  return list.map((route) => {
    const copy = { ...route } as RouteObject;
    if (route.children) {
      (copy as { children?: RouteObject[] }).children = copyRoutes(
        route.children,
      );
    }
    return copy;
  });
}

function contentParent(list: RouteObject[]): RouteObject | undefined {
  for (const route of list) {
    const children = route.children ?? [];
    if (children.some((c) => c.path === "workspace" || c.path === "/workspace"))
      return route;
    const found = contentParent(children);
    if (found) return found;
  }
  return undefined;
}

function withContentRoutes(extra: RouteObject[]): RouteObject[] {
  const copy = copyRoutes(routes);
  const parent = contentParent(copy);
  if (!parent?.children) throw new Error("workspace route not found in routes");
  parent.children.push(...extra);
  return copy;
}

function renderAt(path: string, list: RouteObject[] = routes): DataRouter {
  const router = createMemoryRouter(list, { initialEntries: [path] });
  routers.push(router);
  render(<RouterProvider router={router} />);
  return router;
}

async function workspaceReady(): Promise<void> {
  await screen.findByRole("heading", { level: 1, name: "Workspace" });
}

function primaryNav(): HTMLElement {
  return screen.getByRole("navigation", { name: "Primary" });
}

function unavailableEntries(nav: HTMLElement): HTMLElement[] {
  return Array.from(
    nav.querySelectorAll<HTMLElement>('[aria-disabled="true"]'),
  );
}

function entryFor(nav: HTMLElement, label: string): HTMLElement | undefined {
  return unavailableEntries(nav).find((el) => el.textContent?.includes(label));
}

function expectUnavailableEntries(nav: HTMLElement): void {
  expect(unavailableEntries(nav)).toHaveLength(3);
  for (const label of UNAVAILABLE) {
    const entry = entryFor(nav, label);
    expect(entry, `unavailable entry for ${label}`).toBeDefined();
    expect(entry?.getAttribute("role")).toBe("link");
    expect(entry?.textContent).toContain("Coming soon");
  }
}

function enabledLinks(nav: HTMLElement): HTMLElement[] {
  return within(nav)
    .getAllByRole("link")
    .filter((el) => el.getAttribute("aria-disabled") !== "true");
}

function loadingStatuses(): HTMLElement[] {
  return screen
    .queryAllByRole("status")
    .filter((el) => el.textContent?.includes("Loading"));
}

function silenceConsoleError(): void {
  vi.spyOn(console, "error").mockImplementation(() => undefined);
}

describe("TB-004 acceptance", () => {
  it("CHECK 01 — root redirect and direct Workspace navigation", async () => {
    const router = renderAt("/");
    await workspaceReady();
    expect(router.state.location.pathname).toBe("/workspace");
    cleanup();

    const direct = renderAt("/workspace");
    await workspaceReady();
    expect(direct.state.location.pathname).toBe("/workspace");
  });

  it.each([
    "/does-not-exist",
    "/workspace/unknown",
    "/documents",
    "/research",
    "/evaluations",
  ])("CHECK 02 — Not Found inside the shell for %s", async (path) => {
    const router = renderAt(path);
    const heading = await screen.findByRole("heading", {
      level: 1,
      name: "Page not found",
    });
    expect(screen.getByRole("main").contains(heading)).toBe(true);
    expect(screen.getByRole("banner")).toBeDefined();
    expect(
      screen
        .getByRole("link", { name: "Go to the workspace" })
        .getAttribute("href"),
    ).toBe("/workspace");
    const workspaceLink = within(primaryNav()).getByRole("link", {
      name: "Workspace",
    });
    // Outside the Workspace section the Workspace entry is not current. Below
    // /workspace/ (an unknown nested path) section-level highlighting is allowed.
    if (!path.startsWith("/workspace/")) {
      expect(workspaceLink.getAttribute("aria-current")).toBeNull();
    }
    expect(router.state.location.pathname).toBe(path);
  });

  it("CHECK 03 — route configuration registers no feature routes", () => {
    const paths: string[] = [];
    const walk = (list: RouteObject[]): void => {
      for (const route of list) {
        if (route.path !== undefined) paths.push(route.path);
        walk(route.children ?? []);
      }
    };
    walk(routes);
    const allowed = new Set(["/", "workspace", "/workspace", "*"]);
    expect(paths.filter((p) => !allowed.has(p))).toEqual([]);
    expect(paths.some((p) => p === "workspace" || p === "/workspace")).toBe(
      true,
    );
    expect(paths).toContain("*");
  });

  it("CHECK 04 — landmarks, single h1 and wordmark", async () => {
    renderAt("/workspace");
    await workspaceReady();
    expect(screen.getAllByRole("banner")).toHaveLength(1);
    expect(screen.getAllByRole("main")).toHaveLength(1);
    expect(screen.getAllByRole("navigation", { name: "Primary" })).toHaveLength(
      1,
    );
    const headings = screen.getAllByRole("heading", { level: 1 });
    expect(headings).toHaveLength(1);
    expect(screen.getByRole("main").contains(headings[0] ?? null)).toBe(true);
    expect(screen.getAllByText("AI Engineering Lab")).toHaveLength(1);
  });

  it("CHECK 05 — primary navigation labels, order and active Workspace link", async () => {
    const router = renderAt("/does-not-exist");
    await screen.findByRole("heading", { level: 1, name: "Page not found" });
    const nav = primaryNav();
    const text = nav.textContent ?? "";
    const positions = LABELS.map((label) => text.indexOf(label));
    expect(positions.every((p) => p >= 0)).toBe(true);
    expect([...positions].sort((a, b) => a - b)).toEqual(positions);
    expect(enabledLinks(nav)).toHaveLength(1);
    const link = within(nav).getByRole("link", { name: "Workspace" });
    expect(enabledLinks(nav)[0]).toBe(link);
    expect(link.getAttribute("href")).toBe("/workspace");
    expect(link.getAttribute("aria-current")).toBeNull();

    await userEvent.setup().click(link);
    await workspaceReady();
    expect(router.state.location.pathname).toBe("/workspace");
    expect(
      within(primaryNav())
        .getByRole("link", { name: "Workspace" })
        .getAttribute("aria-current"),
    ).toBe("page");
  });

  it("CHECK 06 — unavailable entries are marked and inert", async () => {
    const router = renderAt("/workspace");
    await workspaceReady();
    const nav = primaryNav();
    expectUnavailableEntries(nav);
    expect(within(nav).getAllByRole("link")).toHaveLength(4);
    const user = userEvent.setup();
    for (const entry of unavailableEntries(nav)) {
      expect(["A", "BUTTON", "INPUT", "SELECT", "TEXTAREA"]).not.toContain(
        entry.tagName,
      );
      expect(entry.hasAttribute("href")).toBe(false);
      expect(entry.tabIndex).toBeLessThan(0);
      expect(
        entry.querySelector(
          "a[href], button, input, select, textarea, [tabindex]",
        ),
      ).toBeNull();
      await user.click(entry);
      expect(router.state.location.pathname).toBe("/workspace");
    }
    expect(
      screen.getByRole("heading", { level: 1, name: "Workspace" }),
    ).toBeDefined();
  });

  it("CHECK 07 — keyboard: skip link first, tab order, unavailable entries never focused", async () => {
    renderAt("/workspace");
    await workspaceReady();
    const user = userEvent.setup();
    await user.tab();
    const skip = screen.getByRole("link", { name: "Skip to main content" });
    expect(document.activeElement).toBe(skip);
    const main = screen.getByRole("main");
    expect(main.id).not.toBe("");
    expect(skip.getAttribute("href")).toBe(`#${main.id}`);

    const visited: Element[] = [];
    for (let i = 0; i < 60; i += 1) {
      await user.tab();
      const active = document.activeElement;
      if (!active || active === document.body || active === skip) break;
      visited.push(active);
    }
    const nav = primaryNav();
    expect(visited).toContain(
      within(nav).getByRole("link", { name: "Workspace" }),
    );
    expect(visited).toContain(
      screen.getByRole("button", { name: "Toggle sidebar" }),
    );
    for (const el of visited) {
      expect(el.closest('[aria-disabled="true"]')).toBeNull();
    }
  });

  it("CHECK 08 — sidebar toggle keeps accessible names when collapsed", async () => {
    renderAt("/workspace");
    await workspaceReady();
    const user = userEvent.setup();
    const toggle = screen.getByRole("button", { name: "Toggle sidebar" });
    expect(toggle.getAttribute("aria-expanded")).toBe("true");
    const controlled = document.getElementById(
      toggle.getAttribute("aria-controls") ?? "",
    );
    expect(controlled).not.toBeNull();
    expect(controlled?.contains(primaryNav())).toBe(true);

    await user.click(toggle);
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    const collapsed = primaryNav();
    expect(
      within(collapsed)
        .getByRole("link", { name: "Workspace" })
        .getAttribute("href"),
    ).toBe("/workspace");
    expectUnavailableEntries(collapsed);

    await user.click(toggle);
    expect(toggle.getAttribute("aria-expanded")).toBe("true");
  });

  it("CHECK 09 — mobile navigation drawer: dialog, focus trap, Escape, focus return", async () => {
    renderAt("/workspace");
    await workspaceReady();
    const user = userEvent.setup();
    const trigger = screen.getByRole("button", { name: "Open navigation" });
    await user.click(trigger);
    const dialog = await screen.findByRole("dialog", { name: "Navigation" });
    expect(dialog.contains(document.activeElement)).toBe(true);
    const nav = within(dialog).getByRole("navigation", { name: "Primary" });
    expect(
      within(nav).getByRole("link", { name: "Workspace" }).getAttribute("href"),
    ).toBe("/workspace");
    expectUnavailableEntries(nav);
    for (let i = 0; i < 12; i += 1) {
      await user.tab();
      expect(dialog.contains(document.activeElement)).toBe(true);
    }
    await user.keyboard("{Escape}");
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    expect(document.activeElement).toBe(trigger);
  });

  it("CHECK 10 — loading state while a route navigation is pending", async () => {
    let release: () => void = () => undefined;
    const gate = new Promise<null>((resolve) => {
      release = () => {
        resolve(null);
      };
    });
    const list = withContentRoutes([
      {
        path: "tb004-pending",
        loader: () => gate,
        Component: () => <h1>TB-004 pending route</h1>,
      },
    ]);
    const router = renderAt("/workspace", list);
    await workspaceReady();
    expect(loadingStatuses()).toHaveLength(0);

    act(() => {
      void router.navigate("/tb004-pending");
    });
    await waitFor(() => {
      expect(loadingStatuses().length).toBeGreaterThan(0);
    });
    expect(screen.getByRole("banner")).toBeDefined();

    await act(async () => {
      release();
      await gate;
    });
    await screen.findByRole("heading", {
      level: 1,
      name: "TB-004 pending route",
    });
    await waitFor(() => {
      expect(loadingStatuses()).toHaveLength(0);
    });
  });

  it("CHECK 11 — honest Workspace empty state without controls", async () => {
    renderAt("/workspace");
    await workspaceReady();
    const main = screen.getByRole("main");
    expect(main.textContent).toContain("No conversations yet");
    for (const role of ["button", "link", "textbox", "combobox", "checkbox"]) {
      expect(within(main).queryAllByRole(role)).toHaveLength(0);
    }
  });

  it.each(["tb004-render-error", "tb004-loader-error"])(
    "CHECK 12 — route-content error renders inside the shell (%s)",
    async (path) => {
      silenceConsoleError();
      const Boom = () => {
        throw new Error(SECRET);
      };
      const list = withContentRoutes([
        { path: "tb004-render-error", Component: Boom },
        {
          path: "tb004-loader-error",
          loader: () => {
            throw new Error(SECRET);
          },
          Component: () => <h1>unreachable</h1>,
        },
      ]);
      renderAt(`/${path}`, list);
      const heading = await screen.findByRole("heading", {
        level: 1,
        name: "Something went wrong",
      });
      expect(screen.getByRole("main").contains(heading)).toBe(true);
      expect(screen.getByRole("banner")).toBeDefined();
      expect(primaryNav()).toBeDefined();
      expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
      expect(document.body.textContent).not.toContain(SECRET);
    },
  );

  it("CHECK 13 — shell failure renders the outer error boundary", async () => {
    // Positive control: without the failure, the same routes render the shell.
    renderAt("/workspace", copyRoutes(routes));
    await workspaceReady();
    expect(screen.getByRole("banner")).toBeDefined();
    cleanup();

    silenceConsoleError();
    const list = copyRoutes(routes);
    const top = list[0];
    if (!top) throw new Error("routes is empty");
    list[0] = {
      ...top,
      loader: () => {
        throw new Error(SECRET);
      },
    } as RouteObject;
    renderAt("/workspace", list);
    await screen.findByRole("heading", {
      level: 1,
      name: "Something went wrong",
    });
    expect(screen.queryByRole("banner")).toBeNull();
    expect(screen.queryByRole("navigation", { name: "Primary" })).toBeNull();
    expect(document.body.textContent).not.toContain(SECRET);
  });
});
