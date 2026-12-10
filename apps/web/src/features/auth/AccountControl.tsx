import { useAuth0 } from "@auth0/auth0-react";
import { LoaderCircle, LogIn, LogOut } from "lucide-react";
import { useLocation } from "react-router";

import { Button } from "@/shared/ui/button";

import { useAuthActions } from "./authActionsContext";

/**
 * Account control at the end of the header (UI Design Specification §4):
 * "Sign in" or "Sign out", from the SDK's state. Nothing is shown while the SDK
 * initializes, so the page never flashes a wrong signed-out state. No name,
 * avatar or email is shown: the application requests no profile scopes.
 */
export function AccountControl() {
  const { isLoading, isAuthenticated } = useAuth0();
  const { pending, failed, signIn, signOut } = useAuthActions();
  const location = useLocation();

  if (isLoading) {
    return null;
  }
  if (isAuthenticated) {
    const signingOut = pending === "sign-out";
    return (
      <div className="flex items-center gap-2">
        {failed === "sign-out" ? (
          <p role="alert" className="text-xs text-destructive">
            Sign-out failed. You may still be signed in.
          </p>
        ) : null}
        <Button
          variant="ghost"
          size="sm"
          disabled={pending !== null}
          onClick={signOut}
          className="text-muted-foreground"
        >
          {signingOut ? (
            <LoaderCircle aria-hidden="true" className="animate-spin" />
          ) : (
            <LogOut aria-hidden="true" />
          )}
          {signingOut ? "Signing out…" : "Sign out"}
        </Button>
      </div>
    );
  }
  const signingIn = pending === "sign-in";
  return (
    <Button
      variant="outline"
      size="sm"
      disabled={pending !== null}
      onClick={() => {
        signIn(location.pathname);
      }}
    >
      {signingIn ? (
        <LoaderCircle aria-hidden="true" className="animate-spin" />
      ) : (
        <LogIn aria-hidden="true" />
      )}
      {signingIn ? "Signing in…" : "Sign in"}
    </Button>
  );
}
