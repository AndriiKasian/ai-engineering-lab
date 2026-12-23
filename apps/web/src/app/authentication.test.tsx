// Authentication UI and route protection in the real routes (Task 2.4.2), with
// the SDK replaced by the test-owned stand-in (src/testing/auth0.ts). The real
// SDK integration is tested in AuthProvider.test.tsx, the browser flows in
// e2e/auth.spec.ts.
import { act, cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, type DataRouter } from "react-router";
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
import { jsonResponse, stubApi, SYNTHETIC_USER_ID } from "@/testing/api";
import {
  loginWithRedirect,
  logout,
  resetAuth0,
  setAuth0,
} from "@/testing/auth0";

import { QueryProvider } from "./QueryProvider";
import { routes } from "./routes";

vi.mock("@auth0/auth0-react", () => import("@/testing/auth0"));

// Synthetic marker in a simulated SDK error; it must never reach the page.
const ERROR_MARKER = "Synthetic-Auth-Error-5d1e";

const routers: DataRouter[] = [];
let consoleError: MockInstance<typeof console.error>;
let consoleWarn: MockInstance<typeof console.warn>;

function renderAt(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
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

function header() {
  return within(screen.getByRole("banner"));
}

function page() {
  return within(screen.getByRole("main"));
}

function deferred() {
  let reject: (reason: Error) => void = () => undefined;
  const promise = new Promise<void>((_resolve, rejectPromise) => {
    reject = rejectPromise;
  });
  return { promise, reject };
}

beforeEach(() => {
  resetAuth0();
  stubApi();
  consoleError = vi.spyOn(console, "error");
  consoleWarn = vi.spyOn(console, "warn");
});

afterEach(() => {
  vi.unstubAllGlobals();
  cleanup();
  for (const router of routers.splice(0)) {
    router.dispose();
  }
  // Nothing about authentication is logged.
  expect(consoleError).not.toHaveBeenCalled();
  expect(consoleWarn).not.toHaveBeenCalled();
});

describe("initialization", () => {
  it("shows a neutral status, no private content and no account action", async () => {
    resetAuth0({ isLoading: true, isAuthenticated: false });
    renderAt("/workspace");

    expect(await screen.findByText("Checking your session…")).toBeDefined();
    expect(screen.queryByRole("heading", { name: "Workspace" })).toBeNull();
    expect(screen.queryByText("No conversations yet")).toBeNull();
    // No premature signed-out prompt.
    expect(screen.queryByRole("button", { name: /sign in/i })).toBeNull();
    expect(screen.queryByRole("button", { name: /sign out/i })).toBeNull();
  });

  it("goes straight from initializing to the Workspace for a restored session", async () => {
    resetAuth0({ isLoading: true, isAuthenticated: false });
    renderAt("/workspace");
    await screen.findByText("Checking your session…");

    act(() => {
      setAuth0({ isLoading: false, isAuthenticated: true });
    });

    expect(
      await screen.findByRole("heading", { level: 1, name: "Workspace" }),
    ).toBeDefined();
    expect(header().getByRole("button", { name: "Sign out" })).toBeDefined();
  });

  it("offers interactive sign-in after a failed silent restoration, without redirecting", async () => {
    resetAuth0({ isLoading: true, isAuthenticated: false });
    renderAt("/workspace");
    await screen.findByText("Checking your session…");

    // The SDK reports a recoverable `login_required` as "not authenticated".
    act(() => {
      setAuth0({ isLoading: false, isAuthenticated: false });
    });

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "Sign in to open your workspace",
      }),
    ).toBeDefined();
    expect(loginWithRedirect).not.toHaveBeenCalled();
  });
});

describe("signed out", () => {
  beforeEach(() => {
    resetAuth0({ isAuthenticated: false });
  });

  it("hides the Workspace and offers sign-in in the page only", async () => {
    renderAt("/workspace");

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "Sign in to open your workspace",
      }),
    ).toBeDefined();
    expect(screen.queryByText("No conversations yet")).toBeNull();
    expect(page().getByRole("button", { name: "Sign in" })).toBeDefined();
    // One sign-in action: the header has none while signed out.
    expect(screen.getAllByRole("button", { name: /sign in/i })).toHaveLength(1);
    expect(header().queryByRole("button", { name: /sign/i })).toBeNull();
    expect(screen.queryByRole("button", { name: /sign out/i })).toBeNull();
  });

  it("starts Universal Login once, returning to the current page", async () => {
    const user = userEvent.setup();
    renderAt("/workspace");
    const button = await page().findByRole("button", { name: "Sign in" });

    await user.click(button);

    expect(loginWithRedirect).toHaveBeenCalledExactlyOnceWith({
      appState: { returnTo: "/workspace" },
    });
    // The control shows the pending action and cannot start another one.
    const pending = page().getByRole("button", { name: "Signing in…" });
    expect(pending).toHaveProperty("disabled", true);
    await user.click(pending);
    expect(loginWithRedirect).toHaveBeenCalledTimes(1);
  });

  it("ignores a second click before the controls are disabled", async () => {
    renderAt("/workspace");
    const button = await page().findByRole("button", { name: "Sign in" });

    act(() => {
      button.click();
      button.click();
    });

    expect(loginWithRedirect).toHaveBeenCalledTimes(1);
  });

  it("reports a failed sign-in start without details and allows a retry", async () => {
    const user = userEvent.setup();
    const attempt = deferred();
    loginWithRedirect.mockImplementationOnce(() => attempt.promise);
    renderAt("/workspace");
    const button = await page().findByRole("button", { name: "Sign in" });

    await user.click(button);
    await act(async () => {
      attempt.reject(new Error(ERROR_MARKER));
      await attempt.promise.catch(() => undefined);
    });

    expect(screen.getByRole("alert").textContent).toBe(
      "Sign-in could not be started. Try again.",
    );
    expect(document.body.textContent).not.toContain(ERROR_MARKER);
    await user.click(page().getByRole("button", { name: "Sign in" }));
    expect(loginWithRedirect).toHaveBeenCalledTimes(2);
  });

  it("re-enables sign-in when the page returns from the back-forward cache", async () => {
    const user = userEvent.setup();
    renderAt("/workspace");
    const button = await page().findByRole("button", { name: "Sign in" });
    await user.click(button);
    expect(page().getByRole("button", { name: "Signing in…" })).toBeDefined();

    act(() => {
      window.dispatchEvent(
        new PageTransitionEvent("pageshow", { persisted: true }),
      );
    });

    expect(page().getByRole("button", { name: "Sign in" })).toHaveProperty(
      "disabled",
      false,
    );
  });

  it("keeps Not Found public", async () => {
    renderAt("/no/such/page");

    expect(
      await screen.findByRole("heading", { level: 1, name: "Page not found" }),
    ).toBeDefined();
    // No account action while signed out; the Workspace link leads to sign-in.
    expect(screen.queryByRole("button", { name: /sign/i })).toBeNull();
  });
});

describe("signed in", () => {
  it("shows the Workspace and a sign-out action, without profile data", async () => {
    renderAt("/workspace");

    expect(
      await screen.findByRole("heading", { level: 1, name: "Workspace" }),
    ).toBeDefined();
    expect(header().getByRole("button", { name: "Sign out" })).toBeDefined();
    expect(screen.queryByRole("button", { name: /sign in/i })).toBeNull();
    expect(screen.queryByRole("img")).toBeNull();
  });

  it("signs out once through the tenant, returning to the application's origin", async () => {
    const user = userEvent.setup();
    renderAt("/workspace");
    const button = await screen.findByRole("button", { name: "Sign out" });

    await user.click(button);
    await user.click(screen.getByRole("button", { name: "Signing out…" }));

    expect(logout).toHaveBeenCalledExactlyOnceWith({
      logoutParams: { returnTo: window.location.origin },
    });
    expect(screen.getByRole("button", { name: "Signing out…" })).toHaveProperty(
      "disabled",
      true,
    );
    // Nothing claims a completed sign-out: the page leaves for the tenant.
    expect(screen.queryByText(/signed out/i)).toBeNull();
  });

  it("reports a failed sign-out honestly and keeps the session's interface", async () => {
    const user = userEvent.setup();
    const attempt = deferred();
    logout.mockImplementationOnce(() => attempt.promise);
    renderAt("/workspace");

    await user.click(await screen.findByRole("button", { name: "Sign out" }));
    await act(async () => {
      attempt.reject(new Error(ERROR_MARKER));
      await attempt.promise.catch(() => undefined);
    });

    expect(screen.getByRole("alert").textContent).toBe(
      "Sign-out failed. You may still be signed in.",
    );
    expect(document.body.textContent).not.toContain(ERROR_MARKER);
    expect(
      screen.getByRole("heading", { level: 1, name: "Workspace" }),
    ).toBeDefined();
    expect(screen.getByRole("button", { name: "Sign out" })).toHaveProperty(
      "disabled",
      false,
    );
  });
});

describe("authentication errors", () => {
  it("shows a generic error with recovery and removes callback parameters", async () => {
    const user = userEvent.setup();
    resetAuth0({
      isAuthenticated: false,
      error: new Error(`access_denied ${ERROR_MARKER}`),
    });
    const router = renderAt(
      "/workspace?error=access_denied&error_description=Denied&state=synthetic-state",
    );

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "Sign-in could not be completed",
      }),
    ).toBeDefined();
    expect(document.body.textContent).not.toContain(ERROR_MARKER);
    expect(document.body.textContent).not.toContain("access_denied");
    expect(screen.queryByText("No conversations yet")).toBeNull();
    await vi.waitFor(() => {
      expect(router.state.location.search).toBe("");
    });
    expect(router.state.location.pathname).toBe("/workspace");

    await user.click(screen.getByRole("button", { name: "Sign in again" }));
    expect(loginWithRedirect).toHaveBeenCalledExactlyOnceWith({
      appState: { returnTo: "/workspace" },
    });
  });

  it("removes a failed callback's parameters after the root redirect", async () => {
    // Auth0 returns to the origin; the index redirect keeps the response for
    // the SDK, and the guard removes it once the SDK has reported the error.
    resetAuth0({ isAuthenticated: false, error: new Error(ERROR_MARKER) });
    const router = renderAt("/?error=access_denied&state=synthetic-state");

    await screen.findByRole("heading", {
      name: "Sign-in could not be completed",
    });
    await vi.waitFor(() => {
      expect(router.state.location.search).toBe("");
    });
    expect(router.state.location.pathname).toBe("/workspace");
    // React Router's development warnings for the loader-only index route
    // (existing behavior, not about authentication) are the only console output.
    for (const [message] of consoleWarn.mock.calls) {
      expect(String(message)).toMatch(
        /^(Matched leaf route at location "\/\?|No `HydrateFallback` element provided)/,
      );
    }
    consoleWarn.mockClear();
  });

  it("keeps the address when the error is not a login callback", async () => {
    resetAuth0({ isAuthenticated: false, error: new Error(ERROR_MARKER) });
    const router = renderAt("/workspace?view=compact");

    await screen.findByRole("heading", {
      name: "Sign-in could not be completed",
    });
    expect(router.state.location.search).toBe("?view=compact");
  });
});

describe("application identity", () => {
  it("keeps the Workspace hidden until the application user is loaded", async () => {
    let respond: (response: Response) => void = () => undefined;
    stubApi(
      () =>
        new Promise<Response>((resolve) => {
          respond = resolve;
        }),
    );
    renderAt("/workspace");

    expect(await screen.findByText("Loading your workspace…")).toBeDefined();
    expect(screen.queryByText("No conversations yet")).toBeNull();
    // Signed in with the SDK already: the header offers sign-out.
    expect(header().getByRole("button", { name: "Sign out" })).toBeDefined();

    await act(async () => {
      respond(jsonResponse({ user_id: SYNTHETIC_USER_ID }));
      await Promise.resolve();
    });

    expect(
      await screen.findByRole("heading", { level: 1, name: "Workspace" }),
    ).toBeDefined();
    // The internal identifier is not displayed.
    expect(document.body.textContent).not.toContain(SYNTHETIC_USER_ID);
  });

  it("asks for an interactive sign-in after a 401, without redirecting by itself", async () => {
    const user = userEvent.setup();
    const fetchMock = stubApi(() =>
      jsonResponse({ detail: "Invalid access token" }, 401),
    );
    renderAt("/workspace");

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "Your session has expired",
      }),
    ).toBeDefined();
    expect(loginWithRedirect).not.toHaveBeenCalled();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(document.body.textContent).not.toContain("Invalid access token");

    await user.click(page().getByRole("button", { name: "Sign in again" }));
    expect(loginWithRedirect).toHaveBeenCalledExactlyOnceWith({
      appState: { returnTo: "/workspace" },
    });
  });

  it("reports an unavailable backend without claiming a signed-out session", async () => {
    const user = userEvent.setup();
    const responses = [
      jsonResponse(
        { detail: "Authentication is temporarily unavailable" },
        503,
      ),
      jsonResponse({ user_id: SYNTHETIC_USER_ID }),
    ];
    const fetchMock = stubApi(() => responses.shift() ?? jsonResponse({}, 500));
    renderAt("/workspace");

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "The workspace is temporarily unavailable",
      }),
    ).toBeDefined();
    expect(header().getByRole("button", { name: "Sign out" })).toBeDefined();
    expect(screen.queryByRole("button", { name: /sign in/i })).toBeNull();
    expect(fetchMock).toHaveBeenCalledTimes(1);

    await user.click(page().getByRole("button", { name: "Try again" }));

    expect(
      await screen.findByRole("heading", { level: 1, name: "Workspace" }),
    ).toBeDefined();
    // The identity was requested twice; the Workspace then reads its own data.
    const identityRequests = fetchMock.mock.calls.filter(
      ([request]) =>
        new URL((request as Request).url).pathname === "/api/v1/me",
    );
    expect(identityRequests).toHaveLength(2);
  });

  it.each([
    [() => jsonResponse({}, 500), "The workspace could not be loaded", true],
    [
      () => {
        throw new TypeError("Failed to fetch");
      },
      "The server could not be reached",
      true,
    ],
    [() => jsonResponse({}, 403), "Access to the workspace was denied", false],
  ] as const)(
    "shows a specific failure with the right recovery (%#)",
    async (handler, title, retryable) => {
      stubApi(handler);
      renderAt("/workspace");

      expect(
        await screen.findByRole("heading", { level: 1, name: title }),
      ).toBeDefined();
      expect(screen.queryByText("No conversations yet")).toBeNull();
      expect(page().queryByRole("button", { name: "Try again" }) !== null).toBe(
        retryable,
      );
      expect(page().queryByRole("button", { name: /sign in/i })).toBeNull();
    },
  );

  it("removes the Workspace when the SDK session ends", async () => {
    stubApi();
    renderAt("/workspace");
    await screen.findByRole("heading", { level: 1, name: "Workspace" });

    act(() => {
      setAuth0({ isAuthenticated: false });
    });

    expect(
      screen.getByRole("heading", {
        level: 1,
        name: "Sign in to open your workspace",
      }),
    ).toBeDefined();
    expect(screen.queryByText("No conversations yet")).toBeNull();
  });
});

describe("public demo", () => {
  const DEMO_TOKEN = "SyntheticDemoToken_0123456789abcdefghijklmn";
  const demoApi = (request: Request) => {
    const path = new URL(request.url).pathname;
    if (request.method === "POST" && path === "/api/v1/auth/demo-sessions") {
      return jsonResponse(
        { token: DEMO_TOKEN, expires_at: "2099-01-01T00:00:00Z" },
        201,
      );
    }
    if (path === "/api/v1/auth/demo-sessions/current") {
      return jsonResponse({ expires_at: "2099-01-01T00:00:00Z" });
    }
    return jsonResponse({ detail: "unexpected" }, 500);
  };

  beforeEach(() => {
    resetAuth0({ isAuthenticated: false, user: undefined });
  });

  it("enters demo mode only on request, with a visible indicator and no private identity", async () => {
    const user = userEvent.setup();
    const fetchMock = stubApi(demoApi);
    renderAt("/workspace");
    await screen.findByRole("heading", {
      level: 1,
      name: "Sign in to open your workspace",
    });
    expect(fetchMock).not.toHaveBeenCalled();

    await user.click(page().getByRole("button", { name: "Explore the demo" }));

    expect(
      await screen.findByRole("heading", { level: 1, name: "Workspace" }),
    ).toBeDefined();
    expect(header().getByText("Demo")).toBeDefined();
    expect(header().getByRole("button", { name: "End demo" })).toBeDefined();
    expect(header().queryByRole("button", { name: "Sign out" })).toBeNull();
    const paths = fetchMock.mock.calls.map(
      ([request]) => new URL((request as Request).url).pathname,
    );
    expect(paths).not.toContain("/api/v1/me");
    expect(document.body.textContent).not.toContain(DEMO_TOKEN);
  });

  it("returns to the sign-in prompt when the demo ends", async () => {
    const user = userEvent.setup();
    stubApi(demoApi);
    renderAt("/workspace");
    await user.click(
      await page().findByRole("button", { name: "Explore the demo" }),
    );
    await screen.findByRole("heading", { level: 1, name: "Workspace" });

    await user.click(header().getByRole("button", { name: "End demo" }));

    expect(
      screen.getByRole("heading", {
        level: 1,
        name: "Sign in to open your workspace",
      }),
    ).toBeDefined();
    expect(header().queryByText("Demo")).toBeNull();
  });

  it("reports a failed start and stays signed out", async () => {
    const user = userEvent.setup();
    stubApi(() => jsonResponse({}, 500));
    renderAt("/workspace");

    await user.click(
      await page().findByRole("button", { name: "Explore the demo" }),
    );

    expect((await screen.findByRole("alert")).textContent).toBe(
      "The demo could not be started. Try again.",
    );
    expect(screen.queryByText("No conversations yet")).toBeNull();
    expect(
      page().getByRole("button", { name: "Explore the demo" }),
    ).toHaveProperty("disabled", false);
  });

  it("is never offered as a fallback for a failed private sign-in", async () => {
    stubApi(demoApi);
    resetAuth0({
      isAuthenticated: false,
      user: undefined,
      error: new Error("synthetic callback failure"),
    });
    renderAt("/workspace");

    await screen.findByRole("heading", {
      name: "Sign-in could not be completed",
    });
    expect(
      screen.queryByRole("button", { name: "Explore the demo" }),
    ).toBeNull();
  });

  it("is not offered to a signed-in user", async () => {
    stubApi();
    resetAuth0();
    renderAt("/workspace");

    await screen.findByRole("heading", { level: 1, name: "Workspace" });
    expect(
      screen.queryByRole("button", { name: "Explore the demo" }),
    ).toBeNull();
    expect(header().queryByText("Demo")).toBeNull();
  });
});
