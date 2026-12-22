// The real Auth0 SDK runs here, in jsdom, against a synthetic configuration on
// a reserved domain. No hosted tenant is contacted: the tests assert that
// nothing is fetched at all.
import { useAuth0 } from "@auth0/auth0-react";
import { useQueryClient } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { AuthConfig } from "@/shared/config";

import { AuthProvider } from "./AuthProvider";

const CONFIG: AuthConfig = {
  domain: "aiel-test-tenant.auth.example",
  clientId: "SyntheticSpaClient0001",
  audience: "https://api.ai-engineering-lab.example",
};

function clearBrowserState() {
  window.localStorage.clear();
  window.sessionStorage.clear();
  for (const cookie of document.cookie.split(";")) {
    const name = cookie.split("=")[0]?.trim();
    if (name) {
      document.cookie = `${name}=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/`;
    }
  }
}

function SessionProbe({ onLogin }: { onLogin?: (url: string) => void }) {
  const { isLoading, isAuthenticated, user, loginWithRedirect } = useAuth0();
  return (
    <div>
      <p>{isLoading ? "loading" : "ready"}</p>
      <p>{isAuthenticated ? "authenticated" : "anonymous"}</p>
      <p>{user === undefined ? "no user" : "user"}</p>
      {onLogin && (
        <button
          type="button"
          onClick={() => {
            void loginWithRedirect({
              openUrl: (url) => {
                onLogin(url);
              },
            });
          }}
        >
          Log in
        </button>
      )}
    </div>
  );
}

describe("AuthProvider", () => {
  let fetchSpy: ReturnType<typeof vi.spyOn>;

  beforeEach(() => {
    clearBrowserState();
    fetchSpy = vi.spyOn(globalThis, "fetch");
  });

  afterEach(() => {
    clearBrowserState();
  });

  it("provides the server-state cache inside the identity providers", async () => {
    function CacheProbe() {
      const client = useQueryClient();
      return <p>{client.getQueryCache().getAll().length} cached queries</p>;
    }
    render(
      <AuthProvider config={CONFIG} onRedirectCallback={() => undefined}>
        <CacheProbe />
      </AuthProvider>,
    );

    expect(await screen.findByText("0 cached queries")).toBeDefined();
  });

  it("starts anonymous without contacting the tenant or storing anything", async () => {
    render(
      <AuthProvider config={CONFIG} onRedirectCallback={() => undefined}>
        <SessionProbe />
      </AuthProvider>,
    );

    expect(await screen.findByText("ready")).toBeDefined();
    expect(screen.getByText("anonymous")).toBeDefined();
    expect(screen.getByText("no user")).toBeDefined();
    expect(fetchSpy).not.toHaveBeenCalled();
    expect(window.localStorage).toHaveLength(0);
    expect(window.sessionStorage).toHaveLength(0);
    expect(document.cookie).toBe("");
  });

  it("tries silent authentication through the iframe fallback when no refresh token is in memory", async () => {
    // After a reload: the SDK's marker cookie says a login happened, but the
    // in-memory cache, and with it the refresh token, is empty.
    document.cookie = `auth0.${CONFIG.clientId}.is.authenticated=true; path=/`;
    render(
      <AuthProvider config={CONFIG} onRedirectCallback={() => undefined}>
        <SessionProbe />
      </AuthProvider>,
    );

    // jsdom does not load the iframe's URL: nothing reaches a tenant.
    const iframe = await waitFor(() => {
      const element = document.querySelector("iframe");
      if (element === null) {
        throw new Error("The silent-authentication iframe is not created yet");
      }
      return element;
    });
    const url = new URL(iframe.src);
    expect(url.origin).toBe(`https://${CONFIG.domain}`);
    expect(url.pathname).toBe("/authorize");
    const parameters = url.searchParams;
    expect(parameters.get("prompt")).toBe("none");
    expect(parameters.get("response_mode")).toBe("web_message");
    expect(parameters.get("response_type")).toBe("code");
    expect(parameters.get("code_challenge_method")).toBe("S256");
    expect(parameters.get("audience")).toBe(CONFIG.audience);
    expect(parameters.get("scope")?.split(" ").sort()).toEqual([
      "offline_access",
      "openid",
    ]);

    // The tenant answers that there is no session: the caller stays anonymous.
    window.dispatchEvent(
      new MessageEvent("message", {
        origin: `https://${CONFIG.domain}`,
        data: {
          type: "authorization_response",
          response: {
            error: "login_required",
            error_description: "Login required",
            state: parameters.get("state"),
          },
        },
      }),
    );

    expect(await screen.findByText("ready")).toBeDefined();
    expect(screen.getByText("anonymous")).toBeDefined();
    expect(fetchSpy).not.toHaveBeenCalled();
    // No token was stored anywhere; only the marker cookie remains.
    expect(window.sessionStorage).toHaveLength(0);
    expect(Object.keys(window.localStorage)).toEqual([]);
    expect(document.cookie).not.toMatch(/token/i);
  });

  it("starts Universal Login with the Authorization Code Flow, PKCE and the API audience", async () => {
    let authorizeUrl: string | undefined;
    render(
      <AuthProvider config={CONFIG} onRedirectCallback={() => undefined}>
        <SessionProbe
          onLogin={(url) => {
            authorizeUrl = url;
          }}
        />
      </AuthProvider>,
    );
    await screen.findByText("ready");

    screen.getByRole("button", { name: "Log in" }).click();
    await waitFor(() => {
      expect(authorizeUrl).toBeDefined();
    });

    const url = new URL(authorizeUrl ?? "");
    expect(url.origin).toBe(`https://${CONFIG.domain}`);
    expect(url.pathname).toBe("/authorize");
    const parameters = url.searchParams;
    expect(parameters.get("client_id")).toBe(CONFIG.clientId);
    expect(parameters.get("audience")).toBe(CONFIG.audience);
    expect(parameters.get("redirect_uri")).toBe(window.location.origin);
    expect(parameters.get("response_type")).toBe("code");
    expect(parameters.get("code_challenge_method")).toBe("S256");
    expect(parameters.get("code_challenge")).toMatch(/^[\w-]{43}$/);
    expect(parameters.get("state")).toBeTruthy();
    expect(parameters.get("nonce")).toBeTruthy();
    // Approved minimum: no profile or email; offline_access for Refresh Token
    // Rotation. Exactly what the SDK sends, including scopes it adds itself.
    expect(parameters.get("scope")?.split(" ").sort()).toEqual([
      "offline_access",
      "openid",
    ]);
    expect(parameters.has("prompt")).toBe(false);
    expect(parameters.has("client_secret")).toBe(false);
    // The code returns in the query of the redirect, never a token fragment.
    expect(parameters.get("response_mode")).toBe("query");

    expect(fetchSpy).not.toHaveBeenCalled();
    expect(window.localStorage).toHaveLength(0);
    // Only the SDK's transient login transaction, which holds no token.
    const keys = Object.keys(window.sessionStorage);
    expect(keys).toEqual([`a0.spajs.txs.${CONFIG.clientId}`]);
    const transaction = window.sessionStorage.getItem(keys[0] ?? "") ?? "";
    expect(transaction).toContain("code_verifier");
    expect(transaction).not.toMatch(/access_token|refresh_token|id_token/);
  });
});
