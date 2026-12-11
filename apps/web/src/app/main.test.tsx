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

// Synthetic configuration on a reserved domain; no tenant is contacted.
const AUTH_ENVIRONMENT = {
  VITE_AUTH0_DOMAIN: "aiel-test-tenant.auth.example",
  VITE_AUTH0_CLIENT_ID: "SyntheticSpaClient0001",
  VITE_AUTH0_AUDIENCE: "https://api.ai-engineering-lab.example",
};

describe("bootstrap", () => {
  let consoleError: MockInstance<typeof console.error>;

  beforeEach(() => {
    vi.resetModules();
    for (const [name, value] of Object.entries(AUTH_ENVIRONMENT)) {
      vi.stubEnv(name, value);
    }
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
    vi.unstubAllEnvs();
    // No act() warnings or React errors were logged.
    expect(consoleError).not.toHaveBeenCalled();
  });

  it("mounts the router inside the real Auth0 provider and guards /workspace", async () => {
    const container = document.createElement("div");
    container.id = "root";
    document.body.append(container);

    await act(async () => {
      await import("./main");
    });

    // The real SDK starts without a session: the Workspace stays hidden behind
    // the sign-in prompt, which holds the only sign-in action.
    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "Sign in to open your workspace",
      }),
    ).toBeDefined();
    expect(screen.queryByText("No conversations yet")).toBeNull();
    expect(screen.getAllByRole("button", { name: "Sign in" })).toHaveLength(1);
    expect(window.location.pathname).toBe("/workspace");
    expect(container.querySelector("main")).not.toBeNull();
    expect(roots).toHaveLength(1);
    expect(routers).toHaveLength(1);
  });

  it("shows a configuration error, naming variables but no values", async () => {
    vi.stubEnv("VITE_AUTH0_CLIENT_ID", "invalid client id");
    vi.stubEnv("VITE_AUTH0_AUDIENCE", "");
    const container = document.createElement("div");
    container.id = "root";
    document.body.append(container);

    await act(async () => {
      await import("./main");
    });

    expect(
      screen.getByRole("heading", {
        level: 1,
        name: "Application not configured",
      }),
    ).toBeDefined();
    expect(container.textContent).not.toContain("VITE_");
    expect(routers).toHaveLength(0);
    expect(consoleError).toHaveBeenCalledExactlyOnceWith(
      "Authentication is not configured: missing or invalid " +
        "VITE_AUTH0_CLIENT_ID, VITE_AUTH0_AUDIENCE",
    );
    consoleError.mockClear(); // the expected log, checked above
  });

  it("fails clearly when #root is missing", async () => {
    await expect(import("./main")).rejects.toThrow(
      "Root element #root not found",
    );
    expect(roots).toHaveLength(0);
    expect(routers).toHaveLength(0);
  });
});
