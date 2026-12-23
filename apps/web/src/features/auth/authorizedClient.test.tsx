import { renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it } from "vitest";

import { createApiClient } from "@/shared/api";

import { useAuthorizedClient } from "./authorizedClient";
import {
  CurrentUserContext,
  type CurrentUserState,
} from "./currentUserContext";
import {
  DemoSessionContext,
  type DemoSessionState,
} from "./demoSessionContext";

const privateClient = createApiClient();
const demoClient = createApiClient();

function authorized(user: CurrentUserState, demo: DemoSessionState) {
  const wrapper = ({ children }: { children: ReactNode }) => (
    <CurrentUserContext.Provider
      value={{ state: user, retry: () => undefined, client: privateClient }}
    >
      <DemoSessionContext.Provider
        value={{
          state: demo,
          start: () => undefined,
          end: () => undefined,
          client: demo.status === "active" ? demoClient : null,
        }}
      >
        {children}
      </DemoSessionContext.Provider>
    </CurrentUserContext.Provider>
  );
  return renderHook(() => useAuthorizedClient(), { wrapper }).result.current;
}

const IDLE = { status: "idle" } as const;
const ACTIVE = { status: "active", expiresAt: "2099-01-01T00:00:00Z" } as const;
const READY = { status: "ready", user: { user_id: "user-a" } } as const;

describe("useAuthorizedClient", () => {
  it("is the signed-in user's client once the application user is confirmed", () => {
    expect(authorized(READY, IDLE)).toBe(privateClient);
  });

  it("is the demo session's client while it is active and there is no user", () => {
    expect(authorized(IDLE, ACTIVE)).toBe(demoClient);
  });

  it("prefers the confirmed user over a demo session", () => {
    expect(authorized(READY, ACTIVE)).toBe(privateClient);
  });

  it("is null while nothing is confirmed", () => {
    for (const user of [
      IDLE,
      { status: "loading" },
      { status: "failed", reason: "session" },
    ] as const) {
      expect(authorized(user, IDLE)).toBeNull();
    }
    for (const demo of [
      { status: "starting" },
      { status: "ended" },
      { status: "failed" },
    ] as const) {
      expect(authorized(IDLE, demo)).toBeNull();
    }
  });
});
