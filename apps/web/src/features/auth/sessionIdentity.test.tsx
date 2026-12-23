import { renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it } from "vitest";

import { createApiClient } from "@/shared/api";

import {
  CurrentUserContext,
  type CurrentUserState,
} from "./currentUserContext";
import {
  DemoSessionContext,
  type DemoSessionState,
} from "./demoSessionContext";
import { useSessionIdentity } from "./sessionIdentity";

function identity(user: CurrentUserState, demo: DemoSessionState): string {
  const wrapper = ({ children }: { children: ReactNode }) => (
    <CurrentUserContext.Provider
      value={{ state: user, retry: () => undefined, client: createApiClient() }}
    >
      <DemoSessionContext.Provider
        value={{
          state: demo,
          start: () => undefined,
          end: () => undefined,
          client: null,
        }}
      >
        {children}
      </DemoSessionContext.Provider>
    </CurrentUserContext.Provider>
  );
  return renderHook(() => useSessionIdentity(), { wrapper }).result.current;
}

const IDLE = { status: "idle" } as const;

describe("useSessionIdentity", () => {
  it("is the application user once the API confirmed it", () => {
    expect(
      identity({ status: "ready", user: { user_id: "user-a" } }, IDLE),
    ).toBe("private:user-a");
  });

  it("differs between users and between demo sessions", () => {
    const a = identity({ status: "ready", user: { user_id: "user-a" } }, IDLE);
    const b = identity({ status: "ready", user: { user_id: "user-b" } }, IDLE);
    const first = identity(IDLE, {
      status: "active",
      expiresAt: "2026-12-22T10:00:00Z",
    });
    const second = identity(IDLE, {
      status: "active",
      expiresAt: "2026-12-22T12:00:00Z",
    });
    expect(new Set([a, b, first, second]).size).toBe(4);
  });

  it("is the active demo session while there is no user", () => {
    expect(
      identity(IDLE, { status: "active", expiresAt: "2026-12-22T10:00:00Z" }),
    ).toBe("demo:2026-12-22T10:00:00Z");
  });

  it("is nobody while nothing is confirmed, starting, ended or failed", () => {
    const states: DemoSessionState[] = [
      IDLE,
      { status: "starting" },
      { status: "ended" },
      { status: "failed" },
    ];
    for (const demo of states) {
      expect(identity(IDLE, demo)).toBe("none");
    }
    for (const user of [
      { status: "loading" },
      { status: "failed", reason: "session" },
    ] as const) {
      expect(identity(user, IDLE)).toBe("none");
    }
  });

  it("never contains an access token or other credential", () => {
    expect(
      identity({ status: "ready", user: { user_id: "user-a" } }, IDLE),
    ).not.toMatch(/token|bearer|secret/i);
  });
});
