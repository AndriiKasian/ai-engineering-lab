import { useCurrentUser } from "./currentUserContext";
import { useDemoSession } from "./demoSessionContext";

/**
 * An opaque key for who the application is currently acting as (Task 3.9.2
 * prerequisite): the signed-in application user, the active demo session or
 * nobody. It changes whenever that identity does (sign-in, sign-out, a different
 * user, the end of a demo session, a new one), and only then, so that anything
 * cached for one identity can be dropped before another is served. It carries
 * no token and is not meant to be displayed or sent anywhere.
 *
 * It is derived from the two states the authentication feature already owns:
 * the application user the API confirmed, and the demo session the API
 * confirmed. A user or demo session still being confirmed is "nobody".
 */
export function useSessionIdentity(): string {
  const { state: user } = useCurrentUser();
  const { state: demo } = useDemoSession();
  if (user.status === "ready") {
    return `private:${user.user.user_id}`;
  }
  if (demo.status === "active") {
    return `demo:${demo.expiresAt}`;
  }
  return "none";
}
