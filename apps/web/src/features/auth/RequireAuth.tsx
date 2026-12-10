import { useAuth0 } from "@auth0/auth0-react";
import { LoaderCircle, LockKeyhole, LogIn, TriangleAlert } from "lucide-react";
import { useEffect } from "react";
import { Outlet, useLocation, useNavigate } from "react-router";

import { Button } from "@/shared/ui/button";

import { useAuthActions } from "./authActionsContext";

/** True when the URL still carries an authorization response. */
function hasCallbackParameters(search: string): boolean {
  const parameters = new URLSearchParams(search);
  return (
    parameters.has("state") &&
    (parameters.has("code") || parameters.has("error"))
  );
}

/**
 * Route guard for the private workspace (Task 2.4.2). It renders the child
 * routes only for an authenticated session from the SDK:
 *
 * - initializing (including a login callback or silent restoration): a neutral
 *   status, never private content and never a premature signed-out prompt;
 * - not authenticated, including a failed silent restoration: an interactive
 *   sign-in prompt; there is no automatic redirect, so no redirect loop;
 * - an SDK error, such as a failed login callback: a generic message with a
 *   sign-in action. The error's details are never shown or logged, and the
 *   callback parameters are removed from the address.
 *
 * This is a user-experience boundary only: the API authorizes every request.
 */
export function RequireAuth() {
  const { isLoading, isAuthenticated, error } = useAuth0();
  const location = useLocation();
  const navigate = useNavigate();
  const failedCallback =
    !isLoading && error !== undefined && hasCallbackParameters(location.search);

  useEffect(() => {
    if (failedCallback) {
      void navigate({ pathname: location.pathname }, { replace: true });
    }
  }, [failedCallback, navigate, location.pathname]);

  if (isLoading) {
    return (
      <div
        role="status"
        className="mx-auto flex max-w-5xl items-center gap-2 text-sm text-muted-foreground"
      >
        <LoaderCircle
          aria-hidden="true"
          className="size-4 animate-spin text-primary"
        />
        Checking your session…
      </div>
    );
  }
  if (error !== undefined) {
    return (
      <SignInPrompt
        icon={TriangleAlert}
        title="Sign-in could not be completed"
        description="Your session could not be confirmed. Sign in again to continue."
        action="Sign in again"
      />
    );
  }
  if (!isAuthenticated) {
    return (
      <SignInPrompt
        icon={LockKeyhole}
        title="Sign in to open your workspace"
        description="The workspace is private. Sign in with your account to continue."
        action="Sign in"
      />
    );
  }
  return <Outlet />;
}

interface SignInPromptProps {
  icon: typeof LockKeyhole;
  title: string;
  description: string;
  action: string;
}

function SignInPrompt({
  icon: Icon,
  title,
  description,
  action,
}: SignInPromptProps) {
  const { pending, failed, signIn } = useAuthActions();
  const location = useLocation();
  const signingIn = pending === "sign-in";

  return (
    <div className="mx-auto max-w-5xl">
      <div className="mt-6 flex flex-col items-center rounded-xl border border-border bg-surface px-6 py-12 text-center">
        <Icon aria-hidden="true" className="size-8 text-primary" />
        <h1 className="mt-4 text-xl font-semibold tracking-tight">{title}</h1>
        <p className="mt-1 max-w-md text-sm text-muted-foreground">
          {description}
        </p>
        <Button
          className="mt-6"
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
          {signingIn ? "Signing in…" : action}
        </Button>
        {failed === "sign-in" ? (
          <p role="alert" className="mt-3 text-sm text-destructive">
            Sign-in could not be started. Try again.
          </p>
        ) : null}
      </div>
    </div>
  );
}
