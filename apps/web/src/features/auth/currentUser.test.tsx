// Application identity lifecycle (Task 2.4.3): CurrentUserProvider with the
// test-owned SDK stand-in and a stubbed API (src/testing).
import { act, cleanup, render, screen } from "@testing-library/react";
import { StrictMode } from "react";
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
  jsonResponse,
  stubApi,
  SYNTHETIC_USER_ID,
  type ApiHandler,
} from "@/testing/api";
import {
  getAccessTokenSilently,
  resetAuth0,
  setAuth0,
  SYNTHETIC_ACCESS_TOKEN,
} from "@/testing/auth0";

import { CurrentUserProvider } from "./currentUser";
import { useCurrentUser } from "./currentUserContext";

vi.mock("@auth0/auth0-react", () => import("@/testing/auth0"));

const MARKER = "Synthetic-Failure-Detail-31af";

// Every identity a render showed, in order (reset per test).
const rendered: string[] = [];

function Probe() {
  const { state, retry } = useCurrentUser();
  rendered.push(state.status === "ready" ? state.user.user_id : state.status);
  return (
    <div>
      <p data-testid="state">
        {state.status === "ready"
          ? `ready ${state.user.user_id}`
          : state.status === "failed"
            ? `failed ${state.reason}`
            : state.status}
      </p>
      <button type="button" onClick={retry}>
        Retry
      </button>
    </div>
  );
}

function renderProvider({ strict = false } = {}) {
  const tree = (
    <CurrentUserProvider>
      <Probe />
    </CurrentUserProvider>
  );
  return render(strict ? <StrictMode>{tree}</StrictMode> : tree);
}

function state() {
  return screen.getByTestId("state").textContent;
}

/** A handler whose responses the test releases one by one. */
function controlledApi() {
  const pending: { request: Request; respond: (r: Response) => void }[] = [];
  const handler: ApiHandler = (request) =>
    new Promise<Response>((resolve) => {
      pending.push({ request, respond: resolve });
    });
  return { handler, pending };
}

let consoleError: MockInstance<typeof console.error>;

beforeEach(() => {
  rendered.length = 0;
  resetAuth0();
  consoleError = vi.spyOn(console, "error");
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  expect(consoleError).not.toHaveBeenCalled();
});

describe("initialization", () => {
  it("loads the application user once with the SDK's access token", async () => {
    const fetchMock = stubApi();
    renderProvider();

    expect(state()).toBe("loading");
    await vi.waitFor(() => {
      expect(state()).toBe(`ready ${SYNTHETIC_USER_ID}`);
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [request] = fetchMock.mock.calls[0] ?? [];
    expect(request).toBeInstanceOf(Request);
    expect((request as Request).url).toBe(
      `${window.location.origin}/api/v1/me`,
    );
    expect((request as Request).headers.get("Authorization")).toBe(
      `Bearer ${SYNTHETIC_ACCESS_TOKEN}`,
    );
    // The token is used for the request only, never kept in the state.
    expect(document.body.textContent).not.toContain(SYNTHETIC_ACCESS_TOKEN);
  });

  it("does nothing without an SDK session", () => {
    const fetchMock = stubApi();
    resetAuth0({ isAuthenticated: false });
    renderProvider();

    expect(state()).toBe("idle");
    expect(fetchMock).not.toHaveBeenCalled();
    expect(getAccessTokenSilently).not.toHaveBeenCalled();
  });

  it("waits while the SDK initializes", () => {
    const fetchMock = stubApi();
    resetAuth0({ isLoading: true, isAuthenticated: false });
    renderProvider();

    expect(state()).toBe("idle");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("does not request again when re-rendered", async () => {
    const fetchMock = stubApi();
    const { rerender } = renderProvider();
    await vi.waitFor(() => {
      expect(state()).toBe(`ready ${SYNTHETIC_USER_ID}`);
    });

    rerender(
      <CurrentUserProvider>
        <Probe />
      </CurrentUserProvider>,
    );
    act(() => {
      setAuth0({ isAuthenticated: true });
    });

    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("ends in the right state under StrictMode, cancelling the duplicate request", async () => {
    const { handler, pending } = controlledApi();
    stubApi(handler);
    renderProvider({ strict: true });

    await vi.waitFor(() => {
      expect(pending.length).toBeGreaterThanOrEqual(1);
    });
    const live = pending.filter(({ request }) => !request.signal.aborted);
    expect(live).toHaveLength(1);
    expect(pending.length).toBeLessThanOrEqual(2);
    await act(async () => {
      for (const { respond } of pending) {
        respond(jsonResponse({ user_id: SYNTHETIC_USER_ID }));
      }
      await Promise.resolve();
    });

    await vi.waitFor(() => {
      expect(state()).toBe(`ready ${SYNTHETIC_USER_ID}`);
    });
  });
});

describe("failures", () => {
  it.each([
    [401, "session"],
    [403, "forbidden"],
    [500, "error"],
    [503, "unavailable"],
    [502, "error"],
  ])("maps HTTP %i to %s, without retrying", async (status, reason) => {
    const fetchMock = stubApi(() =>
      jsonResponse({ detail: `${MARKER} body` }, status),
    );
    renderProvider();

    await vi.waitFor(() => {
      expect(state()).toBe(`failed ${reason}`);
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(document.body.textContent).not.toContain(MARKER);
  });

  it("maps a network failure to network", async () => {
    stubApi(() => {
      throw new TypeError("Failed to fetch");
    });
    renderProvider();

    await vi.waitFor(() => {
      expect(state()).toBe("failed network");
    });
  });

  it.each(["login_required", "consent_required", "missing_refresh_token"])(
    "maps the SDK's %s to session, without sending a request",
    async (code) => {
      const fetchMock = stubApi();
      getAccessTokenSilently.mockImplementation(() =>
        Promise.reject(Object.assign(new Error(MARKER), { error: code })),
      );
      renderProvider();

      await vi.waitFor(() => {
        expect(state()).toBe("failed session");
      });
      expect(fetchMock).not.toHaveBeenCalled();
    },
  );

  it("maps other token failures to unavailable, not to a signed-out session", async () => {
    const fetchMock = stubApi();
    getAccessTokenSilently.mockImplementation(() =>
      Promise.reject(Object.assign(new Error(MARKER), { error: "timeout" })),
    );
    renderProvider();

    await vi.waitFor(() => {
      expect(state()).toBe("failed unavailable");
    });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("treats an empty token as unavailable", async () => {
    const fetchMock = stubApi();
    getAccessTokenSilently.mockImplementation(() => Promise.resolve(undefined));
    renderProvider();

    await vi.waitFor(() => {
      expect(state()).toBe("failed unavailable");
    });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("loads again only on an explicit retry", async () => {
    const responses = [
      jsonResponse({ detail: "unavailable" }, 503),
      jsonResponse({ user_id: SYNTHETIC_USER_ID }),
    ];
    const fetchMock = stubApi(() => responses.shift() ?? jsonResponse({}, 500));
    renderProvider();
    await vi.waitFor(() => {
      expect(state()).toBe("failed unavailable");
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);

    act(() => {
      screen.getByRole("button", { name: "Retry" }).click();
    });

    expect(state()).toBe("loading");
    await vi.waitFor(() => {
      expect(state()).toBe(`ready ${SYNTHETIC_USER_ID}`);
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });
});

describe("lifecycle", () => {
  it("clears the identity at once when the SDK session ends", async () => {
    stubApi();
    renderProvider();
    await vi.waitFor(() => {
      expect(state()).toBe(`ready ${SYNTHETIC_USER_ID}`);
    });

    act(() => {
      setAuth0({ isAuthenticated: false });
    });

    expect(state()).toBe("idle");
    expect(document.body.textContent).not.toContain(SYNTHETIC_USER_ID);
  });

  it("never lets a late response restore an earlier session's identity", async () => {
    const { handler, pending } = controlledApi();
    stubApi(handler);
    renderProvider();
    await vi.waitFor(() => {
      expect(pending).toHaveLength(1);
    });

    // The first session ends and a new one starts before its answer arrives.
    act(() => {
      setAuth0({ isAuthenticated: false });
    });
    act(() => {
      setAuth0({ isAuthenticated: true });
    });
    await vi.waitFor(() => {
      expect(pending).toHaveLength(2);
    });
    const [first, second] = pending;
    expect(first?.request.signal.aborted).toBe(true);
    expect(state()).toBe("loading");

    await act(async () => {
      first?.respond(jsonResponse({ user_id: "earlier-session-user" }));
      await Promise.resolve();
    });
    expect(state()).toBe("loading");

    await act(async () => {
      second?.respond(jsonResponse({ user_id: SYNTHETIC_USER_ID }));
      await Promise.resolve();
    });
    await vi.waitFor(() => {
      expect(state()).toBe(`ready ${SYNTHETIC_USER_ID}`);
    });
    expect(document.body.textContent).not.toContain("earlier-session-user");
  });

  it("does not show an earlier result after the session ends and restarts", async () => {
    const fetchMock = stubApi();
    renderProvider();
    await vi.waitFor(() => {
      expect(state()).toBe(`ready ${SYNTHETIC_USER_ID}`);
    });

    act(() => {
      setAuth0({ isAuthenticated: false });
    });
    act(() => {
      setAuth0({ isAuthenticated: true });
    });

    // A new session loads its own identity instead of reusing the old one.
    expect(state()).toBe("loading");
    await vi.waitFor(() => {
      expect(state()).toBe(`ready ${SYNTHETIC_USER_ID}`);
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("cancels the request when unmounted", async () => {
    const { handler, pending } = controlledApi();
    stubApi(handler);
    const { unmount } = renderProvider();
    await vi.waitFor(() => {
      expect(pending).toHaveLength(1);
    });

    unmount();

    expect(pending[0]?.request.signal.aborted).toBe(true);
  });

  it("never shows account A's identity after the SDK switches to account B", async () => {
    const { handler, pending } = controlledApi();
    stubApi(handler);
    renderProvider();
    await vi.waitFor(() => {
      expect(pending).toHaveLength(1);
    });
    await act(async () => {
      pending[0]?.respond(jsonResponse({ user_id: "user-a" }));
      await Promise.resolve();
    });
    await vi.waitFor(() => {
      expect(state()).toBe("ready user-a");
    });
    const rendersBeforeSwitch = rendered.length;

    // A token renewal through the iframe fallback returned another account:
    // the SDK stays authenticated and only its `sub` changes.
    act(() => {
      setAuth0({ user: { sub: "auth0|synthetic-user-b" } });
    });

    expect(state()).toBe("loading");
    expect(rendered.slice(rendersBeforeSwitch)).not.toContain("user-a");
    await vi.waitFor(() => {
      expect(pending).toHaveLength(2);
    });
    await act(async () => {
      pending[1]?.respond(jsonResponse({ user_id: "user-b" }));
      await Promise.resolve();
    });
    await vi.waitFor(() => {
      expect(state()).toBe("ready user-b");
    });
    expect(rendered.slice(rendersBeforeSwitch)).not.toContain("user-a");
  });

  it("ignores account A's late response after the switch to account B", async () => {
    const { handler, pending } = controlledApi();
    stubApi(handler);
    renderProvider();
    await vi.waitFor(() => {
      expect(pending).toHaveLength(1);
    });

    act(() => {
      setAuth0({ user: { sub: "auth0|synthetic-user-b" } });
    });
    await vi.waitFor(() => {
      expect(pending).toHaveLength(2);
    });
    expect(pending[0]?.request.signal.aborted).toBe(true);
    await act(async () => {
      pending[0]?.respond(jsonResponse({ user_id: "user-a" }));
      await Promise.resolve();
    });

    expect(state()).toBe("loading");
    expect(rendered).not.toContain("user-a");
  });

  it("does not reload when the SDK replaces the user object of the same account", async () => {
    const fetchMock = stubApi();
    renderProvider();
    await vi.waitFor(() => {
      expect(state()).toBe(`ready ${SYNTHETIC_USER_ID}`);
    });

    act(() => {
      setAuth0({ user: { sub: "auth0|synthetic-user-a" } });
    });

    expect(state()).toBe(`ready ${SYNTHETIC_USER_ID}`);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
