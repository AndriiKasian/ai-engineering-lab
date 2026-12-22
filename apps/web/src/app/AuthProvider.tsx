import { Auth0Provider, type AppState } from "@auth0/auth0-react";
import type { ReactNode } from "react";

import {
  AuthActionsProvider,
  CurrentUserProvider,
  DemoSessionProvider,
} from "@/features/auth";
import type { AuthConfig } from "@/shared/config";

import { QueryProvider } from "./QueryProvider";

/** Requested scopes: the minimum for login and Refresh Token Rotation. */
const AUTH_SCOPE = "openid offline_access";

interface AuthProviderProps {
  readonly config: AuthConfig;
  /**
   * Called after a successful login callback with the SDK's `appState`; it
   * must leave the callback address (main.tsx navigates the router there).
   */
  readonly onRedirectCallback: (appState: AppState | undefined) => void;
  readonly children: ReactNode;
}

/**
 * Authentication provider of the application (Task 2.4.1, ADR-0008 D2).
 *
 * The official SDK runs the Authorization Code Flow with PKCE against Auth0
 * Universal Login and owns the whole session state: there is no second store.
 *
 * - Tokens stay in the SDK's in-memory cache (`cacheLocation: "memory"`); no
 *   token is written to `localStorage` or `sessionStorage`. During a login
 *   redirect the SDK keeps its transient transaction (state, nonce, PKCE
 *   verifier) in `sessionStorage`, and after a login it sets a first-party
 *   `auth0.<client ID>.is.authenticated` marker cookie; neither holds a token.
 * - Refresh Token Rotation (`useRefreshTokens`): access tokens are renewed with
 *   the in-memory refresh token. The refresh token does not survive a reload.
 * - `useRefreshTokensFallback: true` (approved 2026-12-10, ADR-0008 D2
 *   clarification): when no refresh token is in memory, for example after a
 *   reload, the SDK tries silent authentication through a hidden iframe
 *   (`prompt=none`) against the tenant's session. It depends on the browser's
 *   cookie policy and on an existing Auth0 session, so restoring a session
 *   after a reload is not guaranteed; interactive recovery is Task 2.4.2.
 * - Scopes `openid offline_access` only (approved 2026-12-10): no `profile` or
 *   `email`; the application needs neither.
 * - The callback returns to the page's own origin. Locally that origin is
 *   http://localhost:5173, which must be registered in the tenant.
 *
 * The server-state cache (`QueryProvider`) sits inside the identity providers,
 * so that it can be replaced whenever the identity changes.
 *
 * Nothing is fetched while no login has happened: the SDK contacts the tenant
 * on mount only after a login (marker cookie) or on a login callback.
 */
export function AuthProvider({
  config,
  onRedirectCallback,
  children,
}: AuthProviderProps) {
  return (
    <Auth0Provider
      domain={config.domain}
      clientId={config.clientId}
      authorizationParams={{
        audience: config.audience,
        redirect_uri: window.location.origin,
        scope: AUTH_SCOPE,
      }}
      cacheLocation="memory"
      useRefreshTokens
      useRefreshTokensFallback
      onRedirectCallback={onRedirectCallback}
    >
      <AuthActionsProvider>
        <CurrentUserProvider>
          <DemoSessionProvider>
            <QueryProvider>{children}</QueryProvider>
          </DemoSessionProvider>
        </CurrentUserProvider>
      </AuthActionsProvider>
    </Auth0Provider>
  );
}
