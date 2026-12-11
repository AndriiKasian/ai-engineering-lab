import { useAuth0 } from "@auth0/auth0-react";
import { LoaderCircle, LogOut } from "lucide-react";

import { Button } from "@/shared/ui/button";

import { useAuthActions } from "./authActionsContext";

/**
 * Account control at the end of the header (UI Design Specification §4):
 * "Sign out" for a signed-in session, from the SDK's state. Signing in happens
 * in the page (the Workspace's sign-in prompt and its recovery actions), so the
 * header shows nothing while the SDK initializes, while signed out and after an
 * authentication error. No name, avatar or email is shown: the application
 * requests no profile scopes.
 */
export function AccountControl() {
  const { isLoading, isAuthenticated } = useAuth0();
  const { pending, failed, signOut } = useAuthActions();

  if (isLoading || !isAuthenticated) {
    return null;
  }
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
