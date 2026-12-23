import type { ApiClient } from "@/shared/api";

import { useCurrentUser } from "./currentUserContext";
import { useDemoSession } from "./demoSessionContext";

/**
 * The API client of the current identity (Task 3.9.2): the signed-in user's
 * (a fresh access token for every request) or the active demo session's
 * (`Authorization: Demo`); `null` while there is neither. The same precedence as
 * the application identity: a confirmed user first, then an active demo session.
 * Neither token is ever visible to the caller.
 *
 * A client belongs to its identity: callers keep their server state in a cache
 * that is replaced when `useSessionIdentity` changes.
 */
export function useAuthorizedClient(): ApiClient | null {
  const { state: user, client: privateClient } = useCurrentUser();
  const { state: demo, client: demoClient } = useDemoSession();
  if (user.status === "ready") {
    return privateClient;
  }
  if (demo.status === "active") {
    return demoClient;
  }
  return null;
}
