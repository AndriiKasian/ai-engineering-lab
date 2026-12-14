import { useAuth0 } from "@auth0/auth0-react";
import {
  CloudOff,
  Compass,
  LoaderCircle,
  LockKeyhole,
  LogIn,
  RotateCw,
  ShieldX,
  TriangleAlert,
} from "lucide-react";
import { useEffect, type ReactNode } from "react";
import { Outlet, useLocation, useNavigate } from "react-router";

import { Button } from "@/shared/ui/button";

import { useAuthActions } from "./authActionsContext";
import { useDemoSession } from "./demoSessionContext";
import { useCurrentUser, type CurrentUserFailure } from "./currentUserContext";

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
 * After the SDK reports a session, the private content waits for the
 * application identity (`GET /api/v1/me`, Task 2.4.3): a loading status, then
 * the content, or a failure with an explicit recovery action — "Sign in again"
 * when the session needs interaction (no token, or the API answered 401),
 * "Try again" for unavailable services, network and other errors. Nothing is
 * retried or redirected automatically, and an unavailable backend is never
 * reported as a signed-out session.
 *
 * Signed out, the prompt also offers the public demo (Block 2.5): an explicit,
 * separate access mode that renders the content with the demo indicator in the
 * header. It is never a fallback for a failed private sign-in.
 *
 * This is a user-experience boundary only: the API authorizes every request.
 */
export function RequireAuth() {
  const { isLoading, isAuthenticated, error } = useAuth0();
  const { state: currentUser } = useCurrentUser();
  const { state: demo } = useDemoSession();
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
    return <LoadingStatus label="Checking your session…" />;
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
    // The public demo is an explicit, separate access mode; it is never a
    // fallback for failed private authentication (errors are handled above).
    if (demo.status === "active") {
      return <Outlet />;
    }
    return (
      <SignInPrompt
        icon={LockKeyhole}
        title="Sign in to open your workspace"
        description="The workspace is private. Sign in with your account to continue."
        action="Sign in"
        offerDemo
      />
    );
  }
  switch (currentUser.status) {
    case "ready":
      return <Outlet />;
    case "failed":
      return <IdentityFailure reason={currentUser.reason} />;
    default:
      return <LoadingStatus label="Loading your workspace…" />;
  }
}

function LoadingStatus({ label }: { label: string }) {
  return (
    <div
      role="status"
      className="mx-auto flex max-w-5xl items-center gap-2 text-sm text-muted-foreground"
    >
      <LoaderCircle
        aria-hidden="true"
        className="size-4 animate-spin text-primary"
      />
      {label}
    </div>
  );
}

const FAILURES: Record<
  Exclude<CurrentUserFailure, "session">,
  { icon: typeof LockKeyhole; title: string; description: string }
> = {
  forbidden: {
    icon: ShieldX,
    title: "Access to the workspace was denied",
    description: "Your account is not permitted to use the workspace.",
  },
  unavailable: {
    icon: CloudOff,
    title: "The workspace is temporarily unavailable",
    description:
      "Your sign-in could not be confirmed right now. Try again in a moment.",
  },
  network: {
    icon: CloudOff,
    title: "The server could not be reached",
    description: "Check your connection and try again.",
  },
  error: {
    icon: TriangleAlert,
    title: "The workspace could not be loaded",
    description: "Something went wrong. Try again in a moment.",
  },
};

function IdentityFailure({ reason }: { reason: CurrentUserFailure }) {
  const { retry } = useCurrentUser();
  if (reason === "session") {
    return (
      <SignInPrompt
        icon={LockKeyhole}
        title="Your session has expired"
        description="Sign in again to continue to your workspace."
        action="Sign in again"
      />
    );
  }
  const { icon: Icon, title, description } = FAILURES[reason];
  return (
    <Panel icon={Icon} title={title} description={description}>
      {reason === "forbidden" ? null : (
        <Button className="mt-6" variant="outline" onClick={retry}>
          <RotateCw aria-hidden="true" />
          Try again
        </Button>
      )}
    </Panel>
  );
}

interface PanelProps {
  icon: typeof LockKeyhole;
  title: string;
  description: string;
  children?: ReactNode;
}

function Panel({ icon: Icon, title, description, children }: PanelProps) {
  return (
    <div className="mx-auto max-w-5xl">
      <div className="mt-6 flex flex-col items-center rounded-xl border border-border bg-surface px-6 py-12 text-center">
        <Icon aria-hidden="true" className="size-8 text-primary" />
        <h1 className="mt-4 text-xl font-semibold tracking-tight">{title}</h1>
        <p className="mt-1 max-w-md text-sm text-muted-foreground">
          {description}
        </p>
        {children}
      </div>
    </div>
  );
}

interface SignInPromptProps {
  icon: typeof LockKeyhole;
  title: string;
  description: string;
  action: string;
  /** Offer the public demo next to sign-in (signed-out prompt only). */
  offerDemo?: boolean;
}

function SignInPrompt({
  icon,
  title,
  description,
  action,
  offerDemo = false,
}: SignInPromptProps) {
  const { pending, failed, signIn } = useAuthActions();
  const { state: demo, start: startDemo } = useDemoSession();
  const location = useLocation();
  const signingIn = pending === "sign-in";
  const startingDemo = demo.status === "starting";

  return (
    <Panel icon={icon} title={title} description={description}>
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
      {offerDemo ? (
        <Button
          className="mt-3"
          variant="ghost"
          disabled={pending !== null || startingDemo}
          onClick={startDemo}
        >
          {startingDemo ? (
            <LoaderCircle aria-hidden="true" className="animate-spin" />
          ) : (
            <Compass aria-hidden="true" />
          )}
          {startingDemo ? "Starting the demo…" : "Explore the demo"}
        </Button>
      ) : null}
      {failed === "sign-in" ? (
        <p role="alert" className="mt-3 text-sm text-destructive">
          Sign-in could not be started. Try again.
        </p>
      ) : null}
      {offerDemo && demo.status === "failed" ? (
        <p role="alert" className="mt-3 text-sm text-destructive">
          The demo could not be started. Try again.
        </p>
      ) : null}
      {offerDemo && demo.status === "ended" ? (
        <p role="status" className="mt-3 text-sm text-muted-foreground">
          Your demo session has ended.
        </p>
      ) : null}
    </Panel>
  );
}
