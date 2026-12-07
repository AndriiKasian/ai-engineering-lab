// React Testing Library's act() marks the environment as an act() environment.
import { act, screen } from "@testing-library/react";
import type { Root } from "react-dom/client";
import type { DataRouter } from "react-router";
import {
  afterEach,
  beforeEach,
  describe,
  expect,
  it,
  type MockInstance,
  vi,
} from "vitest";

// Records every root and browser router the bootstrap creates, so each test can
// dispose of them.
const { roots, routers } = vi.hoisted(() => ({
  roots: [] as Root[],
  routers: [] as DataRouter[],
}));

vi.mock("react-dom/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("react-dom/client")>();
  return {
    ...actual,
    createRoot: (...args: Parameters<typeof actual.createRoot>) => {
      const root = actual.createRoot(...args);
      roots.push(root);
      return root;
    },
  };
});

vi.mock("react-router", async (importOriginal) => {
  const actual = await importOriginal<typeof import("react-router")>();
  return {
    ...actual,
    createBrowserRouter: (
      ...args: Parameters<typeof actual.createBrowserRouter>
    ) => {
      const router = actual.createBrowserRouter(...args);
      routers.push(router);
      return router;
    },
  };
});

describe("bootstrap", () => {
  let consoleError: MockInstance<typeof console.error>;

  beforeEach(() => {
    vi.resetModules();
    window.history.replaceState(null, "", "/");
    consoleError = vi.spyOn(console, "error");
  });

  afterEach(() => {
    // Unmount inside act() before the container leaves the document, then stop
    // the browser router's history listener.
    for (const root of roots.splice(0)) {
      act(() => {
        root.unmount();
      });
    }
    for (const router of routers.splice(0)) {
      router.dispose();
    }
    expect(document.getElementById("root")?.childElementCount ?? 0).toBe(0);
    document.body.replaceChildren();
    window.history.replaceState(null, "", "/");
    // No act() warnings or React errors were logged.
    expect(consoleError).not.toHaveBeenCalled();
  });

  it("mounts the router into #root and redirects to /workspace", async () => {
    const container = document.createElement("div");
    container.id = "root";
    document.body.append(container);

    await act(async () => {
      await import("./main");
    });

    expect(
      await screen.findByRole("heading", { level: 1, name: "Workspace" }),
    ).toBeDefined();
    expect(window.location.pathname).toBe("/workspace");
    expect(container.querySelector("main")).not.toBeNull();
    expect(roots).toHaveLength(1);
    expect(routers).toHaveLength(1);
  });

  it("fails clearly when #root is missing", async () => {
    await expect(import("./main")).rejects.toThrow(
      "Root element #root not found",
    );
    expect(roots).toHaveLength(0);
    expect(routers).toHaveLength(0);
  });
});
