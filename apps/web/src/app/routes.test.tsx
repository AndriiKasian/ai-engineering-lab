import { cleanup, fireEvent, render, screen } from "@testing-library/react";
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

// The production routes with one extra child that fails while rendering, so the
// real root error boundary handles it.
function withFailingRoute(): RouteObject[] {
  const [root, ...rest] = routes;
  if (root === undefined || root.index === true) {
    throw new Error("expected a non-index root route");
  }
  const failing: RouteObject = {
    path: "failing",
    Component: () => {
      throw new Error("Synthetic-Render-Failure-7f3a9c");
    },
  };
  return [{ ...root, children: [...(root.children ?? []), failing] }, ...rest];
}

beforeEach(() => {
  resetAuth0();
  stubApi();
  consoleError = vi.spyOn(console, "error");
});

afterEach(() => {
  vi.unstubAllGlobals();
  // Unmount first, then dispose the routers the unmounted trees used. File-level
  // hooks run before the global cleanup in vitest.setup.ts, so call it here.
  cleanup();
  for (const router of routers.splice(0)) {
    router.dispose();
  }
});

describe("routes", () => {
  it("redirects the root path to /workspace", async () => {
    const router = renderAt("/");

    expect(
      await screen.findByRole("heading", { level: 1, name: "Workspace" }),
    ).toBeDefined();
    expect(router.state.location.pathname).toBe("/workspace");
    expect(consoleError).not.toHaveBeenCalled();
  });

  it("renders /workspace when navigated to directly", async () => {
    const router = renderAt("/workspace");

    expect(
      await screen.findByRole("heading", { level: 1, name: "Workspace" }),
    ).toBeDefined();
    expect(router.state.location.pathname).toBe("/workspace");
    expect(consoleError).not.toHaveBeenCalled();
  });

  it("renders child routes inside the root layout's main landmark", async () => {
    renderAt("/workspace");

    const main = await screen.findByRole("main");
    await screen.findByRole("heading", { level: 1, name: "Workspace" });
    expect(main.querySelector("h1")?.textContent).toBe("Workspace");
  });

  it.each(["/does-not-exist", "/workspace/unknown/extra", "/documents"])(
    "shows Not Found for %s inside the root layout",
    async (path) => {
      const router = renderAt(path);

      const main = await screen.findByRole("main");
      expect(
        screen.getByRole("heading", { level: 1, name: "Page not found" }),
      ).toBeDefined();
      expect(main.textContent).toContain("Page not found");
      expect(
        screen
          .getByRole("link", { name: "Go to the workspace" })
          .getAttribute("href"),
      ).toBe("/workspace");
      expect(router.state.location.pathname).toBe(path);
      expect(consoleError).not.toHaveBeenCalled();
    },
  );

  it("navigates from Not Found to /workspace through the link", async () => {
    const router = renderAt("/does-not-exist");
    const link = await screen.findByRole("link", {
      name: "Go to the workspace",
    });

    fireEvent.click(link);

    expect(
      await screen.findByRole("heading", { level: 1, name: "Workspace" }),
    ).toBeDefined();
    expect(router.state.location.pathname).toBe("/workspace");
    expect(screen.queryByText("Page not found")).toBeNull();
    expect(consoleError).not.toHaveBeenCalled();
  });

  it("handles a failing route with the root error boundary", async () => {
    // React and React Router report the caught error; keep the output quiet.
    consoleError.mockImplementation(() => undefined);

    renderAt("/failing", withFailingRoute());

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "Something went wrong",
      }),
    ).toBeDefined();
    // The error message is reported to the console, never rendered.
    expect(document.body.textContent).not.toContain("Synthetic-Render-Failure");
    expect(consoleError).toHaveBeenCalled();
  });
});
