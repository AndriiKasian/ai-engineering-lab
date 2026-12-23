import type { components } from "@aiel/api-contract";
import { createContext, useContext } from "react";

import type { ApiClient } from "@/shared/api";

/** The application user, as the API returns it (generated contract type). */
export type CurrentUser = components["schemas"]["CurrentUserResponse"];

/**
 * Why the application identity could not be initialized:
 * - `session`: no access token without interactive sign-in, or the API
 *   answered 401;
 * - `forbidden`: the API answered 403;
 * - `unavailable`: the API answered 503, or the identity provider could not
 *   supply a token for another reason;
 * - `network`: the API could not be reached;
 * - `error`: any other failure, for example a 500.
 */
export type CurrentUserFailure =
  "session" | "forbidden" | "unavailable" | "network" | "error";

export type CurrentUserState =
  | { readonly status: "idle" }
  | { readonly status: "loading" }
  | { readonly status: "ready"; readonly user: CurrentUser }
  | { readonly status: "failed"; readonly reason: CurrentUserFailure };

export interface CurrentUserValue {
  readonly state: CurrentUserState;
  /** Load the application user again after a failure. */
  readonly retry: () => void;
  /**
   * The API client that carries this session's access token (a fresh token for
   * every request, never stored). Meant for requests made while `state` is
   * `ready`; `useAuthorizedClient` returns it only then.
   */
  readonly client: ApiClient;
}

export const CurrentUserContext = createContext<CurrentUserValue | null>(null);

export function useCurrentUser(): CurrentUserValue {
  const value = useContext(CurrentUserContext);
  if (value === null) {
    throw new Error("useCurrentUser must be used inside CurrentUserProvider");
  }
  return value;
}
