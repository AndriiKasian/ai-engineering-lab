// Test-owned stand-in for "@auth0/auth0-react" (Task 2.4.2). Component tests
// replace the SDK with it through
//   vi.mock("@auth0/auth0-react", () => import("@/testing/auth0"));
// and drive the authentication state with `setAuth0`. It is never imported by
// application code and is not part of the production build. Tests of the real
// SDK integration live in src/app/AuthProvider.test.tsx.
import { useSyncExternalStore, type ReactNode } from "react";
import { vi } from "vitest";

interface Auth0State {
  isLoading: boolean;
  isAuthenticated: boolean;
  error: Error | undefined;
  /** The SDK's ID-token user; only `sub` is simulated. */
  user: { sub: string } | undefined;
}

const INITIAL: Auth0State = {
  isLoading: false,
  isAuthenticated: true,
  error: undefined,
  user: { sub: "auth0|synthetic-user-a" },
};

let state: Auth0State = INITIAL;
const listeners = new Set<() => void>();

export const SYNTHETIC_ACCESS_TOKEN = "synthetic-access-token";

/** SDK operations as test doubles; they resolve unless a test changes them. */
export const loginWithRedirect = vi.fn(() => Promise.resolve());
export const logout = vi.fn(() => Promise.resolve());
/** Resolves a synthetic access token (never a real one). */
export const getAccessTokenSilently = vi.fn((): Promise<string | undefined> =>
  Promise.resolve(SYNTHETIC_ACCESS_TOKEN),
);

/** Change the simulated SDK state; subscribed components re-render. */
export function setAuth0(next: Partial<Auth0State>) {
  state = { ...state, ...next };
  for (const listener of listeners) {
    listener();
  }
}

/** Authenticated, idle, no error; operation doubles reset. */
export function resetAuth0(next: Partial<Auth0State> = {}) {
  state = { ...INITIAL, ...next };
  loginWithRedirect.mockReset().mockImplementation(() => Promise.resolve());
  logout.mockReset().mockImplementation(() => Promise.resolve());
  getAccessTokenSilently
    .mockReset()
    .mockImplementation(() => Promise.resolve(SYNTHETIC_ACCESS_TOKEN));
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function useAuth0() {
  const current = useSyncExternalStore(subscribe, () => state);
  return {
    ...current,
    loginWithRedirect,
    logout,
    getAccessTokenSilently,
  };
}

export function Auth0Provider({ children }: { children: ReactNode }) {
  return children;
}
