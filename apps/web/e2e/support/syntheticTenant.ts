// Browser-level simulation of the synthetic Auth0 tenant of the E2E build
// (Task 2.4.2). Playwright intercepts every request to the reserved domain
// configured in playwright.config.ts, so nothing leaves the machine and no
// real tenant or credential is involved. The application and the Auth0 SDK run
// unchanged: there is no bypass in application code.
//
// Simulated endpoints:
// - GET /authorize (Universal Login): returns at once to `redirect_uri` with a
//   code and the request's `state`; with `prompt=none` (the SDK's silent
//   authentication iframe) it answers `login_required` through `postMessage`,
//   as a tenant without a session does.
// - POST /oauth/token: checks the PKCE verifier against the challenge and
//   returns synthetic tokens. The ID token is unsigned: the SDK validates its
//   claims, not its signature, and the application never uses it to authorize.
// - GET /v2/logout: returns to `returnTo`.
import type { Page, Request } from "@playwright/test";

export const TENANT_DOMAIN = "aiel-e2e-tenant.auth.example";
const ISSUER = `https://${TENANT_DOMAIN}/`;
const CLIENT_ID = "SyntheticE2eSpaClient";
const CODE = "synthetic-authorization-code";

export interface TenantLog {
  authorize: URLSearchParams[];
  token: URLSearchParams[];
  logout: URLSearchParams[];
}

function base64url(bytes: Uint8Array): string {
  let binary = "";
  for (const byte of bytes) {
    binary += String.fromCharCode(byte);
  }
  return btoa(binary)
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/, "");
}

function base64urlText(value: string): string {
  return base64url(new TextEncoder().encode(value));
}

async function s256(verifier: string): Promise<string> {
  const digest = await crypto.subtle.digest(
    "SHA-256",
    new TextEncoder().encode(verifier),
  );
  return base64url(new Uint8Array(digest));
}

function idToken(nonce: string): string {
  const now = Math.floor(Date.now() / 1000);
  const header = { alg: "RS256", typ: "JWT", kid: "synthetic" };
  const claims = {
    iss: ISSUER,
    aud: CLIENT_ID,
    sub: "auth0|synthetic-e2e-user",
    nonce,
    iat: now,
    exp: now + 3600,
  };
  return [
    base64urlText(JSON.stringify(header)),
    base64urlText(JSON.stringify(claims)),
    base64urlText("not-a-signature"),
  ].join(".");
}

function cors(request: Request): Record<string, string> {
  return {
    "access-control-allow-origin": request.headers().origin ?? "*",
    "access-control-allow-headers": "auth0-client, content-type",
    "access-control-allow-methods": "POST, OPTIONS",
  };
}

/** Route the synthetic tenant for this page and record its requests. */
export async function simulateTenant(page: Page): Promise<TenantLog> {
  const log: TenantLog = { authorize: [], token: [], logout: [] };
  const challenges = new Map<string, { challenge: string; nonce: string }>();

  await page.route(`https://${TENANT_DOMAIN}/**`, async (route, request) => {
    const url = new URL(request.url());
    if (request.method() === "OPTIONS") {
      await route.fulfill({ status: 204, headers: cors(request) });
      return;
    }
    if (url.pathname === "/authorize") {
      const parameters = url.searchParams;
      log.authorize.push(parameters);
      const state = parameters.get("state") ?? "";
      if (parameters.get("prompt") === "none") {
        const origin = new URL(parameters.get("redirect_uri") ?? "").origin;
        const response = JSON.stringify({
          type: "authorization_response",
          response: { error: "login_required", state },
        });
        await route.fulfill({
          contentType: "text/html",
          body: `<script>parent.postMessage(${response}, ${JSON.stringify(origin)});</script>`,
        });
        return;
      }
      challenges.set(CODE, {
        challenge: parameters.get("code_challenge") ?? "",
        nonce: parameters.get("nonce") ?? "",
      });
      const callback = new URL(parameters.get("redirect_uri") ?? "");
      callback.searchParams.set("code", CODE);
      callback.searchParams.set("state", state);
      await route.fulfill({
        status: 302,
        headers: { location: callback.toString() },
      });
      return;
    }
    if (url.pathname === "/oauth/token" && request.method() === "POST") {
      const body = new URLSearchParams(request.postData() ?? "");
      log.token.push(body);
      const issued = challenges.get(body.get("code") ?? "");
      const verifier = body.get("code_verifier") ?? "";
      const challenge = await s256(verifier);
      if (issued?.challenge !== challenge) {
        await route.fulfill({
          status: 403,
          headers: cors(request),
          json: { error: "invalid_grant" },
        });
        return;
      }
      await route.fulfill({
        headers: cors(request),
        json: {
          access_token: "synthetic-access-token",
          refresh_token: "synthetic-refresh-token",
          id_token: idToken(issued.nonce),
          token_type: "Bearer",
          expires_in: 900,
          scope: "openid offline_access",
        },
      });
      return;
    }
    if (url.pathname === "/v2/logout") {
      log.logout.push(url.searchParams);
      await route.fulfill({
        status: 302,
        headers: { location: url.searchParams.get("returnTo") ?? "/" },
      });
      return;
    }
    await route.fulfill({ status: 404 });
  });
  return log;
}
