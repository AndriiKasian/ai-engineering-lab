import { useAuth0 } from "@auth0/auth0-react";
import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";

import {
  AccessTokenError,
  createApiClient,
  createAuthenticatedApiClient,
} from "@/shared/api";

import {
  DemoSessionContext,
  type DemoSessionState,
} from "./demoSessionContext";

const IDLE: DemoSessionState = { status: "idle" };
// setTimeout's maximum delay (about 24.8 days); demo sessions last 2 hours.
const MAX_TIMER_DELAY = 2_147_483_647;

/**
 * Public demo access (Block 2.5, ADR-0008 D6), kept apart from the Auth0
 * session and from the application identity.
 *
 * - **Explicit start only:** `start` creates a session with the public client
 *   (`POST /api/v1/auth/demo-sessions`, no credentials) and confirms it with
 *   `Authorization: Demo <token>` (`GET .../current`). Nothing starts a session
 *   by itself — not a reload, an expiry or a rejection.
 * - **Memory only:** the token lives in a ref of this provider; it is never
 *   rendered, stored, logged or put in a URL, and a reload returns to `idle`.
 * - **Private access takes precedence:** while the SDK initializes or reports a
 *   session, no demo session is started, a starting one is discarded and an
 *   active one is dropped.
 * - **No duplicates, no stale results:** a second `start` while one is pending
 *   does nothing; every attempt has a number, and a result is applied only if
 *   it is still the latest attempt and private access has not begun, so ending
 *   the demo or signing in cannot be overridden by a late response.
 * - **Expiry and rejection:** at `expires_at`, or when the API rejects the
 *   token, the token is discarded and the state becomes `ended`.
 * - **Ending** discards the token locally; the server-side session stays valid
 *   until it expires (no revocation in Block 2.5).
 */
export function DemoSessionProvider({ children }: { children: ReactNode }) {
  const { isLoading, isAuthenticated } = useAuth0();
  const privateAccess = isLoading || isAuthenticated;
  const [state, setState] = useState<DemoSessionState>(IDLE);
  const tokenRef = useRef<string | null>(null);
  const attemptRef = useRef(0);
  const pendingRef = useRef(false);
  const privateRef = useRef(privateAccess);

  useEffect(() => {
    privateRef.current = privateAccess;
    if (privateAccess) {
      // Private access wins: discard any demo token and pending attempt.
      attemptRef.current += 1;
      pendingRef.current = false;
      tokenRef.current = null;
    }
  }, [privateAccess]);

  // Private access resets the demo state during render (React's pattern for
  // state derived from a changed value), so no frame shows demo access next to
  // a private session and nothing pending survives it.
  if (privateAccess && state !== IDLE) {
    setState(IDLE);
  }
  const visible: DemoSessionState = privateAccess ? IDLE : state;

  const discard = useCallback((next: DemoSessionState) => {
    attemptRef.current += 1;
    pendingRef.current = false;
    tokenRef.current = null;
    setState(next);
  }, []);

  const start = useCallback(() => {
    if (pendingRef.current || tokenRef.current !== null || privateRef.current) {
      return;
    }
    const attempt = attemptRef.current + 1;
    attemptRef.current = attempt;
    pendingRef.current = true;
    setState({ status: "starting" });
    const current = () => attemptRef.current === attempt && !privateRef.current;

    void (async () => {
      let next: DemoSessionState;
      let token: string | null = null;
      try {
        const created = await createApiClient().POST(
          "/api/v1/auth/demo-sessions",
        );
        if (!current()) {
          return; // never confirm a token that was already discarded
        }
        if (created.data === undefined) {
          next = { status: "failed" };
        } else {
          token = created.data.token;
          const confirmed = await createAuthenticatedApiClient({
            authorizationScheme: "Demo",
            getAccessToken: () => Promise.resolve(created.data.token),
          }).GET("/api/v1/auth/demo-sessions/current");
          next =
            confirmed.data === undefined
              ? { status: "failed" }
              : { status: "active", expiresAt: confirmed.data.expires_at };
        }
      } catch {
        next = { status: "failed" };
      }
      if (!current()) {
        return; // ended, superseded or private access began meanwhile
      }
      pendingRef.current = false;
      tokenRef.current = next.status === "active" ? token : null;
      setState(next);
    })();
  }, []);

  const end = useCallback(() => {
    discard(IDLE);
  }, [discard]);

  const expiresAt = visible.status === "active" ? visible.expiresAt : null;
  useEffect(() => {
    if (expiresAt === null) {
      return undefined;
    }
    const delay = Math.min(
      Math.max(Date.parse(expiresAt) - Date.now(), 0),
      MAX_TIMER_DELAY,
    );
    const timer = window.setTimeout(() => {
      discard({ status: "ended" });
    }, delay);
    return () => {
      window.clearTimeout(timer);
    };
  }, [expiresAt, discard]);

  // One client for the provider's lifetime; it reads the token when a request
  // is made, and fails without sending anything once the token is discarded.
  const getToken = useCallback(() => {
    const token = tokenRef.current;
    return token === null
      ? Promise.reject(new AccessTokenError(false))
      : Promise.resolve(token);
  }, []);
  const client = useMemo(
    () =>
      // The callback reads the ref only when a request is made, never while
      // rendering; the rule cannot see that through the factory call.
      // eslint-disable-next-line react-hooks/refs
      createAuthenticatedApiClient({
        authorizationScheme: "Demo",
        getAccessToken: getToken,
      }),
    [getToken],
  );

  const value = useMemo(
    () => ({
      state: visible,
      start,
      end,
      client: visible.status === "active" ? client : null,
    }),
    [visible, start, end, client],
  );
  return (
    <DemoSessionContext.Provider value={value}>
      {children}
    </DemoSessionContext.Provider>
  );
}
