import { useAuth0 } from "@auth0/auth0-react";
import {
  useCallback,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

import {
  AccessTokenError,
  createAuthenticatedApiClient,
  type ApiClient,
} from "@/shared/api";

import {
  CurrentUserContext,
  type CurrentUserFailure,
  type CurrentUserState,
} from "./currentUserContext";

// Auth0 SDK error codes after which only an interactive sign-in can provide a
// new access token.
const INTERACTION_REQUIRED = new Set([
  "login_required",
  "consent_required",
  "interaction_required",
  "account_selection_required",
  "missing_refresh_token",
  "invalid_grant",
]);

function requiresInteraction(error: unknown): boolean {
  if (typeof error !== "object" || error === null || !("error" in error)) {
    return false;
  }
  return (
    typeof error.error === "string" && INTERACTION_REQUIRED.has(error.error)
  );
}

function failureForStatus(status: number): CurrentUserFailure {
  switch (status) {
    case 401:
      return "session";
    case 403:
      return "forbidden";
    case 503:
      return "unavailable";
    default:
      return "error";
  }
}

const IDLE: CurrentUserState = { status: "idle" };
const LOADING: CurrentUserState = { status: "loading" };

/** Load the application user; `null` when the request was cancelled. */
async function loadCurrentUser(
  client: ApiClient,
  signal: AbortSignal,
): Promise<CurrentUserState | null> {
  try {
    const { data, response } = await client.GET("/api/v1/me", { signal });
    if (data !== undefined) {
      return { status: "ready", user: data };
    }
    return { status: "failed", reason: failureForStatus(response.status) };
  } catch (error) {
    if (signal.aborted) {
      return null;
    }
    if (error instanceof AccessTokenError) {
      return {
        status: "failed",
        reason: error.interactionRequired ? "session" : "unavailable",
      };
    }
    return {
      status: "failed",
      reason: error instanceof TypeError ? "network" : "error",
    };
  }
}

interface Loaded {
  readonly session: object;
  readonly attempt: number;
  readonly state: CurrentUserState;
}

/**
 * The application identity (Task 2.4.3): the user the API resolves for the
 * caller's access token (`GET /api/v1/me`), kept apart from the SDK's
 * authentication state.
 *
 * - Loaded once per SDK session, after the SDK reports an authenticated
 *   session, through the authenticated API client; tokens come from
 *   `getAccessTokenSilently` for each request and are never stored here.
 * - The identity is the API's `user_id`; nothing is taken from the ID token,
 *   profile or token claims.
 * - Each SDK session — a sign-in, or a change of the SDK's account (`sub`) —
 *   gets a new session object, and a result is shown only for the session and
 *   attempt that requested it, so a late response can never restore a previous
 *   identity, and another account's identity is never shown, not even for one
 *   render. Leaving the session or unmounting aborts the
 *   request; when the SDK session ends the identity is gone at once.
 * - No automatic retry: `retry` is called by an explicit user action.
 *
 * Under React StrictMode in development the first request is aborted and sent
 * again; production sends one request per session.
 */
export function CurrentUserProvider({ children }: { children: ReactNode }) {
  const { isLoading, isAuthenticated, user, getAccessTokenSilently } =
    useAuth0();
  const active = !isLoading && isAuthenticated;
  // The SDK session's account. It is only a change signal, never the
  // application identity: after a token renewal through the iframe fallback the
  // SDK can switch to another Auth0 account without passing through a
  // signed-out state, and then reports a different `sub`.
  const sessionKey = active ? `account:${user?.sub ?? ""}` : null;

  const client = useMemo(
    () =>
      createAuthenticatedApiClient({
        getAccessToken: async () => {
          let token: string | undefined;
          try {
            token = await getAccessTokenSilently();
          } catch (error) {
            // Only the category leaves this function, never the SDK's error.
            throw new AccessTokenError(requiresInteraction(error));
          }
          if (!token) {
            throw new AccessTokenError(false);
          }
          return token;
        },
      }),
    [getAccessTokenSilently],
  );

  // A new object for every SDK session: results of an earlier session or of a
  // re-authentication never match it. Updated while rendering, React's pattern
  // for state derived from a changed value.
  const [session, setSession] = useState<object>({});
  const [sessionOf, setSessionOf] = useState(sessionKey);
  if (sessionOf !== sessionKey) {
    setSessionOf(sessionKey);
    setSession({});
  }
  const [attempt, setAttempt] = useState(0);
  const [loaded, setLoaded] = useState<Loaded | null>(null);

  useEffect(() => {
    if (!active) {
      return undefined;
    }
    const controller = new AbortController();
    void loadCurrentUser(client, controller.signal).then((state) => {
      if (state !== null && !controller.signal.aborted) {
        setLoaded({ session, attempt, state });
      }
    });
    return () => {
      controller.abort();
    };
  }, [active, client, session, attempt]);

  const retry = useCallback(() => {
    setAttempt((value) => value + 1);
  }, []);

  const state: CurrentUserState = !active
    ? IDLE
    : loaded?.session === session && loaded.attempt === attempt
      ? loaded.state
      : LOADING;

  const value = useMemo(
    () => ({ state, retry, client }),
    [state, retry, client],
  );
  return (
    <CurrentUserContext.Provider value={value}>
      {children}
    </CurrentUserContext.Provider>
  );
}
