// Public demo session lifecycle (Block 2.5): DemoSessionProvider with the
// test-owned SDK stand-in and a stubbed API (src/testing).
import { act, cleanup, render, screen } from "@testing-library/react";
import {
  afterEach,
  beforeEach,
  describe,
  expect,
  it,
  type MockInstance,
  vi,
} from "vitest";

import { AccessTokenError, type createApiClient } from "@/shared/api";
import { jsonResponse, stubApi, type ApiHandler } from "@/testing/api";
import { resetAuth0, setAuth0 } from "@/testing/auth0";

import { DemoSessionProvider } from "./demoSession";
import { useDemoSession } from "./demoSessionContext";

vi.mock("@auth0/auth0-react", () => import("@/testing/auth0"));

const TOKEN = "SyntheticDemoToken_0123456789abcdefghijklmn";
const EXPIRES_AT = "2099-01-01T00:00:00Z";
const CREATE = "/api/v1/auth/demo-sessions";
const CURRENT = "/api/v1/auth/demo-sessions/current";

function Probe() {
  const { state, start, end } = useDemoSession();
  return (
    <div>
      <p data-testid="state">
        {state.status === "active" ? `active ${state.expiresAt}` : state.status}
      </p>
      <button type="button" onClick={start}>
        Start
      </button>
      <button type="button" onClick={end}>
        End
      </button>
    </div>
  );
}

function renderProvider() {
  return render(
    <DemoSessionProvider>
      <Probe />
    </DemoSessionProvider>,
  );
}

function state() {
  return screen.getByTestId("state").textContent;
}

function click(name: string) {
  act(() => {
    screen.getByRole("button", { name }).click();
  });
}

/** A demo API that answers creation and confirmation. */
const demoApi: ApiHandler = (request) => {
  const path = new URL(request.url).pathname;
  if (request.method === "POST" && path === CREATE) {
    return jsonResponse({ token: TOKEN, expires_at: EXPIRES_AT }, 201);
  }
  if (request.method === "GET" && path === CURRENT) {
    return request.headers.get("Authorization") === `Demo ${TOKEN}`
      ? jsonResponse({ expires_at: EXPIRES_AT })
      : jsonResponse({ detail: "Invalid demo session" }, 401);
  }
  return jsonResponse({}, 404);
};

/** A demo API whose creation the test releases. */
function heldCreation() {
  let release: () => void = () => undefined;
  const held = new Promise<void>((resolve) => {
    release = resolve;
  });
  const handler: ApiHandler = async (request) => {
    if (request.method === "POST") {
      await held;
    }
    return demoApi(request);
  };
  return { handler, release };
}

let consoleError: MockInstance<typeof console.error>;

beforeEach(() => {
  resetAuth0({ isAuthenticated: false, user: undefined });
  consoleError = vi.spyOn(console, "error");
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  expect(consoleError).not.toHaveBeenCalled();
});

describe("starting", () => {
  it("is idle until an explicit start", () => {
    const fetchMock = stubApi(demoApi);
    renderProvider();

    expect(state()).toBe("idle");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("creates the session anonymously and confirms it with the Demo scheme", async () => {
    const fetchMock = stubApi(demoApi);
    renderProvider();

    click("Start");

    expect(state()).toBe("starting");
    await vi.waitFor(() => {
      expect(state()).toBe(`active ${EXPIRES_AT}`);
    });
    const [create, confirm] = fetchMock.mock.calls.map(
      ([request]) => request as Request,
    );
    expect(create?.method).toBe("POST");
    expect(new URL(create?.url ?? "").pathname).toBe(CREATE);
    expect(create?.headers.has("Authorization")).toBe(false);
    expect(new URL(confirm?.url ?? "").pathname).toBe(CURRENT);
    expect(confirm?.headers.get("Authorization")).toBe(`Demo ${TOKEN}`);
    // The token stays inside the provider.
    expect(document.body.textContent).not.toContain(TOKEN);
  });

  it("starts only one session for repeated actions", async () => {
    const { handler, release } = heldCreation();
    const fetchMock = stubApi(handler);
    renderProvider();

    click("Start");
    click("Start");
    act(() => {
      release();
    });

    await vi.waitFor(() => {
      expect(state()).toBe(`active ${EXPIRES_AT}`);
    });
    click("Start");
    const creations = fetchMock.mock.calls.filter(
      ([request]) => (request as Request).method === "POST",
    );
    expect(creations).toHaveLength(1);
  });

  it.each([
    ["a failed creation", () => jsonResponse({}, 500)],
    [
      "a network failure",
      () => {
        throw new TypeError("Failed to fetch");
      },
    ],
  ] as const)("reports %s without retrying", async (_name, failure) => {
    const fetchMock = stubApi(failure);
    renderProvider();

    click("Start");

    await vi.waitFor(() => {
      expect(state()).toBe("failed");
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("fails when the API rejects the new token", async () => {
    stubApi((request) =>
      request.method === "POST"
        ? jsonResponse({ token: TOKEN, expires_at: EXPIRES_AT }, 201)
        : jsonResponse({ detail: "Invalid demo session" }, 401),
    );
    renderProvider();

    click("Start");

    await vi.waitFor(() => {
      expect(state()).toBe("failed");
    });
  });
});

describe("ending and stale results", () => {
  it("ends locally without contacting the API", async () => {
    const fetchMock = stubApi(demoApi);
    renderProvider();
    click("Start");
    await vi.waitFor(() => {
      expect(state()).toBe(`active ${EXPIRES_AT}`);
    });

    click("End");

    expect(state()).toBe("idle");
    expect(fetchMock).toHaveBeenCalledTimes(2); // no revocation request
  });

  it("ignores a creation that completes after the demo was ended", async () => {
    const { handler, release } = heldCreation();
    const fetchMock = stubApi(handler);
    renderProvider();
    click("Start");

    click("End");
    await act(async () => {
      release();
      await Promise.resolve();
    });

    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(state()).toBe("idle");
    // The superseded attempt never confirmed its token.
    expect(
      fetchMock.mock.calls.filter(([r]) => (r as Request).method === "GET"),
    ).toHaveLength(0);
  });

  it("returns to the start screen after expiry without a new session", async () => {
    const soon = new Date(Date.now() + 1000).toISOString();
    const fetchMock = stubApi((request) =>
      request.method === "POST"
        ? jsonResponse({ token: TOKEN, expires_at: soon }, 201)
        : jsonResponse({ expires_at: soon }),
    );
    renderProvider();
    click("Start");
    await vi.waitFor(() => {
      expect(state()).toBe(`active ${soon}`);
    });

    await vi.waitFor(
      () => {
        expect(state()).toBe("ended");
      },
      { timeout: 3000 },
    );
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });
});

describe("private access takes precedence", () => {
  it("offers no demo while the SDK initializes or is signed in", () => {
    const fetchMock = stubApi(demoApi);
    resetAuth0({ isLoading: true, isAuthenticated: false, user: undefined });
    renderProvider();

    click("Start");
    act(() => {
      setAuth0({ isLoading: false, isAuthenticated: true });
    });
    click("Start");

    expect(state()).toBe("idle");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("drops an active demo session when private access begins", async () => {
    stubApi(demoApi);
    renderProvider();
    click("Start");
    await vi.waitFor(() => {
      expect(state()).toBe(`active ${EXPIRES_AT}`);
    });

    act(() => {
      setAuth0({
        isAuthenticated: true,
        user: { sub: "auth0|synthetic-user-a" },
      });
    });

    expect(state()).toBe("idle");
  });

  it("never activates a pending demo after private access began", async () => {
    const { handler, release } = heldCreation();
    stubApi(handler);
    renderProvider();
    click("Start");

    act(() => {
      setAuth0({
        isAuthenticated: true,
        user: { sub: "auth0|synthetic-user-a" },
      });
    });
    await act(async () => {
      release();
      await Promise.resolve();
    });
    act(() => {
      setAuth0({ isAuthenticated: false, user: undefined });
    });

    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(state()).toBe("idle");
  });

  it("starts with no session after a reload (a new provider)", async () => {
    stubApi(demoApi);
    const { unmount } = renderProvider();
    click("Start");
    await vi.waitFor(() => {
      expect(state()).toBe(`active ${EXPIRES_AT}`);
    });

    unmount();
    renderProvider();

    expect(state()).toBe("idle");
  });
});

describe("the API client of the session (Task 3.9.2)", () => {
  function ClientProbe({ onClient }: { onClient: (client: unknown) => void }) {
    const { client } = useDemoSession();
    onClient(client);
    return null;
  }

  it("exists only while the session is active, and carries the Demo token", async () => {
    const fetchMock = stubApi(demoApi);
    let seen: ReturnType<typeof createApiClient> | null = null;
    render(
      <DemoSessionProvider>
        <Probe />
        <ClientProbe
          onClient={(client) => {
            seen = client as ReturnType<typeof createApiClient> | null;
          }}
        />
      </DemoSessionProvider>,
    );
    expect(seen).toBeNull();

    click("Start");
    await vi.waitFor(() => {
      expect(state()).toBe(`active ${EXPIRES_AT}`);
    });
    const client = seen as unknown as ReturnType<typeof createApiClient>;
    expect(client).not.toBeNull();
    fetchMock.mockClear();
    await client.GET("/api/v1/auth/demo-sessions/current");

    const [request] = fetchMock.mock.calls[0] as [Request];
    expect(request.headers.get("Authorization")).toBe(`Demo ${TOKEN}`);
    expect(document.body.textContent).not.toContain(TOKEN);

    click("End");
    expect(seen).toBeNull();
    fetchMock.mockClear();
    // A request made with the old client after the end sends nothing at all.
    await expect(
      client.GET("/api/v1/auth/demo-sessions/current"),
    ).rejects.toBeInstanceOf(AccessTokenError);
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
