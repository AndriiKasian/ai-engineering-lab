import { useAuth0 } from "@auth0/auth0-react";
import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";

import { type AuthAction, AuthActionsContext } from "./authActionsContext";
import { safeReturnTo } from "./returnTo";

/**
 * Coordinates the sign-in and sign-out actions of every control on the page
 * (Task 2.4.2). Authentication state itself stays in the Auth0 SDK; this holds
 * only which action is pending or failed, so the header and the Workspace
 * prompt never start two redirects.
 *
 * Both actions leave the page on success (Universal Login or the tenant's
 * logout endpoint), so `pending` normally stays set until the page unloads.
 * When the page is shown again from the back-forward cache, it is reset. A
 * failure is reported without its details; nothing is logged.
 */
export function AuthActionsProvider({ children }: { children: ReactNode }) {
  const { loginWithRedirect, logout } = useAuth0();
  const [pending, setPending] = useState<AuthAction | null>(null);
  const [failed, setFailed] = useState<AuthAction | null>(null);
  // Blocks a second click before React has re-rendered the disabled controls.
  const pendingRef = useRef<AuthAction | null>(null);

  const start = useCallback((action: AuthAction, run: () => Promise<void>) => {
    if (pendingRef.current !== null) {
      return;
    }
    pendingRef.current = action;
    setPending(action);
    setFailed(null);
    run().catch(() => {
      pendingRef.current = null;
      setPending(null);
      setFailed(action);
    });
  }, []);

  const signIn = useCallback(
    (returnTo: string) => {
      start("sign-in", () =>
        loginWithRedirect({ appState: { returnTo: safeReturnTo(returnTo) } }),
      );
    },
    [start, loginWithRedirect],
  );

  const signOut = useCallback(() => {
    start("sign-out", () =>
      logout({ logoutParams: { returnTo: window.location.origin } }),
    );
  }, [start, logout]);

  useEffect(() => {
    const reset = (event: PageTransitionEvent) => {
      if (event.persisted) {
        pendingRef.current = null;
        setPending(null);
      }
    };
    window.addEventListener("pageshow", reset);
    return () => {
      window.removeEventListener("pageshow", reset);
    };
  }, []);

  const value = useMemo(
    () => ({ pending, failed, signIn, signOut }),
    [pending, failed, signIn, signOut],
  );
  return (
    <AuthActionsContext.Provider value={value}>
      {children}
    </AuthActionsContext.Provider>
  );
}
