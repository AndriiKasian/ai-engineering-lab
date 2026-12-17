# ADR-0008: Auth0 as the managed identity provider, with application-owned authorization

| Field | Value |
|---|---|
| Decision status | Accepted |
| Document status | Approved (Task 2.1.2 architecture review, 2026-12-09); D2 clarified and scopes specified in the Task 2.4.1 review (2026-12-10); hosted verification recorded (Task 2.4.4, 2026-12-11); demo mechanism recorded (Block 2.5, 2026-12-14); quota and audit mechanisms recorded (Block 2.6, completed 2026-12-14); Block 2.7 isolation verification and Stage 2 closure recorded (2026-12-14) |
| Date | 2026-12-09 |
| Related | [Architecture §6.2](../ARCHITECTURE.md#62-authentication-and-authorization-boundaries) · [Architecture §11.3](../ARCHITECTURE.md#113-usage-quotas-and-security-audit) · [Tech Stack §9](../TECH_STACK.md#9-authentication) · [Security T01, T06, T12, T26](../SECURITY.md#8-threats-controls-and-verification) · [ADR-0007](0007-database-roles-schemas-and-privilege-ownership.md) · [Project Status — Block 2.1](../PROJECT_STATUS.md#stage-2--identity--access) |

## Context

[Project Brief §5.8](../PROJECT_BRIEF.md#58-identity-and-access) requires a managed identity provider with server-side token validation (issuer, audience, signature, expiry), application-owned resource authorization, and separate private and demo access with quotas. [Architecture §13](../ARCHITECTURE.md#13-deferred-decisions) deferred the provider selection and its local development setup to Stage 2; the token transport also decides whether CSRF protection is needed ([Security T06](../SECURITY.md#8-threats-controls-and-verification)).

Supabase Auth was the candidate. The developer rejected it because of its free-tier inactivity and project-suspension policy, and approved Auth0 as the provider before Task 2.1.1. The provider selection was not reopened; Task 2.1.1 verified Auth0's capabilities and proposed the integration, and the architecture review of Task 2.1.2 decided it.

**Verified facts** (official Auth0 documentation, pricing page, npm and PyPI registries and PyJWT source, read on 2026-12-09; quoted values may change):

- **Free plan:** no credit card to sign up; up to 25,000 monthly active users; Auth0 database (email and password) connections, brute-force protection and suspicious-IP throttling included; **one tenant included**; one custom domain, which needs credit-card verification; 1-day log retention; no log streaming; Account Linking, Role Management, Pro MFA factors and breached-password detection not available.
- **Rate limits (Free):** Authentication API 300 requests per minute in general; the key-set endpoint `/.well-known/jwks.json` 20 per second; Management API 2 per second. Production rate limits apply only to tenants tagged Production.
- **Tenants:** Auth0 recommends one tenant per environment and an environment tag (Development, Staging, Production). Tenant deletion is irreversible and the name cannot be reused.
- **Not verified:** whether Auth0 deletes or suspends inactive Free tenants, or after how long. The operational, billing and tenant-deletion pages reviewed state no such policy; that absence is not evidence that none exists.
- **Tokens:** single-page applications use the Authorization Code Flow with PKCE and hold no client secret; browser applications must use Refresh Token Rotation, and reuse of a rotated refresh token invalidates the token family. ID tokens "should never be used to obtain direct access to APIs or to make authorization decisions". Access tokens follow either the default Auth0 profile (`typ: JWT`) or the RFC 9068 profile (`typ: at+jwt`, with `client_id` and `jti`). The API identifier and signing algorithm (RS256 recommended) are fixed when the API is created; the default access-token lifetime is 24 hours.
- **Keys:** the tenant publishes its public keys at `https://{domain}/.well-known/jwks.json`; Auth0 signs with one key at a time but the set may contain several. Auth0 recommends caching the set for 5–10 minutes, refetching on an unknown key ID and limiting refetches. Rotation publishes the next key in advance; tokens signed with the previous key stay valid until it is revoked.
- **Revocation and logout:** refresh tokens can be revoked (eventually consistent). No revocation mechanism for self-contained access tokens is documented. Logout redirects only to registered Allowed Logout URLs.
- **Browser SDK:** `auth0-spa-js` keeps tokens in memory by default (`localstorage` is opt-in, with an XSS warning). Silent renewal without refresh tokens fails in browsers that block third-party cookies (for example Safari, Brave). User consent cannot be skipped on `localhost`.
- **Libraries:** `@auth0/auth0-react` 2.31.0 declares React `^19.2.1` among its supported peers (the project uses 19.3.1). PyJWT 2.15.1 requires Python 3.9 or later; its `PyJWKClient` fetches keys with synchronous `urllib` and validates no `typ` header.

## Decision

**Auth0 authenticates; the application authorizes.** Auth0 is the managed identity provider: Universal Login, credential storage and token issuance. The application owns user identity mapping, principal resolution, resource ownership and authorization, data isolation, the demo principal, quotas and the security audit. No Auth0 Organizations, RBAC, Fine-Grained Authorization, Token Vault or Auth0 for AI Agents in Stage 2.

| # | Decision |
|---|---|
| D1 | **Tenant and plan.** One Auth0 Free **development** tenant. Production tenant configuration and environment separation are deferred to Stage 10. The tenant configuration is documented so that it can be recreated; the inactivity and deletion policy remains an unverified residual risk |
| D2 | **Token storage.** The SDK's in-memory cache with Refresh Token Rotation. No `localStorage` persistence and no custom domain at this stage |
| D3 | **Token profile and validation.** RFC 9068 access tokens signed with RS256 and `typ: at+jwt` (profile availability to be confirmed on the actual tenant). The API validates the signature, issuer, audience, `exp`, `iat`, `sub`, `client_id` (must equal the expected SPA client identifier) and `jti`, and `nbf` when present. It rejects ID tokens, unsupported algorithms, malformed claims and untrusted key sources. No custom cryptographic primitives |
| D4 | **Libraries.** `@auth0/auth0-react` (frontend); `PyJWT[crypto]`, with `cryptography` as a resolved dependency (backend); the already approved `httpx` for asynchronous key-set retrieval. Exact versions and compatibility are verified when each is installed in its implementing block |
| D5 | **Key-set caching.** Keys only from the configured, trusted HTTPS key-set endpoint; cache TTL 10 minutes (proposed); unknown-key refresh cooldown 30 seconds; bounded response size, key count and timeouts; single-flight refresh. An expired cache is never extended after a failed refresh. When the required trusted keys cannot be obtained the API returns a controlled `503`, distinct from the `401` for invalid tokens. Token-supplied key URLs are never fetched |
| D6 | **Demo access.** A separate `DemoPrincipal`, backed by a server-issued, high-entropy opaque session token of which only the hash and required metadata are stored; explicit expiry, per-session quotas, abuse protection for session issuance and demo-wide limits. Session creation cannot bypass global quotas; ambiguous credentials are rejected; no escalation from demo to private; no uploads and no private resources. Schema and detailed mechanism are finalized in Block 2.5 |
| D7 | **Security audit.** Restricted, durable audit persistence through the existing telemetry responsibility. The runtime is insert-only, with no read, update, delete or truncate access, set by explicit grants that override broader default privileges where required ([ADR-0007](0007-database-roles-schemas-and-privilege-ownership.md)). Records hold controlled reason codes, correlation IDs and necessary identifiers only — never raw tokens, claims, authorization headers or untrusted key identifiers. Recording is bounded against flooding. Runtime append-only permissions are not absolute immutability |
| D8 | **Lifetimes.** Access tokens last 15 minutes; refresh tokens have bounded lifetimes and rotate. Logout and refresh-token revocation do not necessarily invalidate already issued access tokens |
| D9 | **Login methods.** Universal Login with email and password only; public self-registration disabled; dedicated private test users provisioned through the provider. Public visitors use demo access without registration. Google and GitHub login are deferred until justified and are not Stage 2 deliverables. Email is never used for identity mapping or authorization |
| D10 | **API audience.** `https://api.ai-engineering-lab.example` — a stable logical resource identifier, not a deployment URL |

**Further constraints from the review:**

- Users are identified by the issuer and subject pair, never by email.
- Authenticated API requests are not retried automatically after `401`. Only explicitly safe or demonstrably idempotent operations may be retried, under a bounded policy; authentication retries must never duplicate paid LLM operations.
- OAuth `state`, nonce and PKCE protections are provided by the official SDK and are not bypassed.
- Post-login return destinations are restricted to trusted internal application routes.
- Bearer tokens in the `Authorization` header reduce CSRF exposure but do not make CSRF universally inapplicable; any cookie-based or browser-ambient credential introduced later needs its own CSRF analysis.
- Routine CI never depends on hosted Auth0 availability, real credentials or paid operations. Real hosted verification happens at the relevant integration checkpoint, not after every backend block.
- Stage 2 implements quota foundations; Stage 3 implements atomic reservation and reconciliation before any paid LLM invocation.

### Clarification (Task 2.4.1 review, 2026-12-10)

D2 is unchanged and stays in force: the SDK's in-memory cache with Refresh Token Rotation, no `localStorage` persistence, no custom domain. The developer approved two details D2 and D4 left open:

- **Session restoration:** `useRefreshTokensFallback: true`. When no refresh token is in memory — after a full page reload, which clears the in-memory cache — the official SDK may attempt silent authentication through its hidden-iframe fallback (`prompt=none`) against the tenant's session. This depends on the browser's cookie policy and on an existing Auth0 session, so seamless session restoration is not guaranteed; browsers that block third-party cookies still need an interactive login. Interactive recovery belongs to Task 2.4.2. No automatic redirect loop and no custom session-restoration mechanism is introduced.
- **Scopes:** only `openid` and `offline_access` (the latter for Refresh Token Rotation). `profile` and `email` are not requested: the application needs neither names, avatars nor email addresses, and email is never used for identity (D9).

### Verification status (Task 2.4.4, 2026-12-11)

Recorded without changing the decisions above:

- **D3:** the tenant issues RFC 9068 access tokens signed with RS256 (API configuration confirmed by the developer); the API accepted a hosted user access token end to end.
- **D2 and the clarification:** in-memory cache with Refresh Token Rotation (idle 86400 s, maximum 604800 s, overlap 0 s); a page reload restored the session without interactive login in the developer's browser. Restoration in browsers that block third-party cookies remains unverified and not guaranteed.
- **D8:** access tokens last 900 s.
- **D9:** database-connection self-registration is disabled; additional profile scopes are not allowed.
- Manual evidence by the developer on the development tenant; automated tests stay independent of the tenant.

### Demo access mechanism (Block 2.5, completed 2026-12-14)

D6's mechanism as approved by the developer for Block 2.5: a `demo_sessions` table with the SHA-256 hash of a 256-bit server-issued token, a fixed two-hour lifetime without renewal, and runtime `SELECT`/`INSERT` only; the token is sent as `Authorization: Demo <token>`, a scheme separate from `Bearer`, with no fallback between them; the frontend keeps it in memory only. Session-issuance abuse protection, per-session and demo-wide limits and audit records follow in Block 2.6, expired-row cleanup and retention in Stage 10; there is no server-side revocation yet. Details: [Architecture §6.2](../ARCHITECTURE.md#62-authentication-and-authorization-boundaries).

### Quota and audit mechanisms (Block 2.6, completed 2026-12-14)

D6 and D7 as approved by the developer for Block 2.6:

- **Quotas (Identity):** fixed-window counters in PostgreSQL (rather than Redis: no new infrastructure, durable state, and the quota check, demo session creation and audit record commit in one transaction; Redis would be reconsidered only if measurements required high-frequency rate limiting) with one conditional atomic upsert per limit, in caller-owned transactions; scopes `private_user`, `demo_session`, `demo_global` and `demo_issuance`, with separate private and demo policy types. The fixed-window boundary burst (up to twice a limit within one window length) is accepted and documented.
- **Issuance abuse protection:** global-only limits on anonymous demo session issuance, 30 per hour and 200 per day by default (validated settings). No client IP address and no forwarded header is used, so no caller-controlled value can create a separate counter; the accepted trade-off is that one caller can exhaust the shared limit (availability, not cost). Trusted-proxy configuration, client-IP limits and platform-level protection are Stage 10 decisions.
- **Audit (telemetry):** table `security_audit_events`, runtime `INSERT` only; events `demo_session.issued`, `user.provisioned` and `quota.exceeded` (at most one per counter window). Authentication failures stay in sanitized application logs. Mandatory audit records share the transaction of the change they record; any failure fails closed with the existing generic `500`. Correlation IDs are added with request correlation (observability baseline).

Details and limitations: [Architecture §6.2](../ARCHITECTURE.md#62-authentication-and-authorization-boundaries).

## Alternatives considered

| Alternative | Why not chosen |
|---|---|
| Supabase Auth (previous candidate) | Rejected by the developer: free-tier inactivity and project-suspension policy |
| Building credential management in the application | Contradicts the approved managed-provider requirement; password storage, recovery and abuse protection are out of scope |
| Default Auth0 token profile (`typ: JWT`) | ID tokens and access tokens share the header type; RFC 9068 adds an explicit type, `client_id` and `jti` |
| `localStorage` token cache | Survives reloads, but a persistent token widens the impact of XSS |
| Custom domain now | Needs credit-card verification on the Free plan; not required before deployment |
| PyJWT `PyJWKClient` for key retrieval | Synchronous `urllib` would block the asynchronous request path; key retrieval uses `httpx` instead |
| Quota counters in Redis (Block 2.6) | Adds infrastructure and cannot share a transaction with demo session creation and the audit record; reconsidered only if measurements require high-frequency rate limiting |
| Auth0 RBAC or Organizations for authorization | Authorization, ownership and quotas are domain decisions owned by the application |
| Google and GitHub login in Stage 2 | Not required; Auth0 developer keys are for testing only, and own OAuth applications add configuration without a Stage 2 need |

## Rationale and trade-offs

- **In-memory tokens:** no persisted token for an XSS payload to read later, but XSS can still act within a live session. Without a custom domain, browsers that block third-party cookies cannot renew silently after a reload, so a reload may require a new Universal Login round-trip.
- **15-minute access tokens:** limit the window of a stolen or logged-out token, at the cost of more frequent refreshes.
- **Fail closed on keys:** a `503` when keys are unavailable keeps provider outages distinguishable from invalid tokens, at the cost of availability during an outage.
- **One Free tenant:** no cost, but no environment separation before Stage 10, and an unverified inactivity policy.
- **Disabled self-registration:** keeps the private workspace private; public interest is served by the demo.

## Consequences

- **Positive:** credentials and login UI stay with a managed provider; the API trusts only validated access tokens; authorization stays in application code and is testable with synthetic keys.
- **Negative:** a single development tenant is a single point of failure; access tokens cannot be revoked before expiry; reloads may require login in privacy-focused browsers; new dependencies (`@auth0/auth0-react`, `PyJWT[crypto]`, `cryptography`).
- **Follow-up obligations:**
  - Block 2.2: validation with synthetic keys and a controlled key-set fixture, including the negative token matrix; confirm RFC 9068 availability on the tenant. *(Done: Block 2.2; RFC 9068 confirmed in Task 2.4.4.)*
  - Blocks 2.3–2.7: user persistence keyed by issuer and subject; frontend integration with hosted verification; demo principal; quotas and audit with explicit grants; isolation tests. *(Done: user persistence (Block 2.3), frontend integration with hosted verification (Block 2.4), demo principal and sessions (Block 2.5), quotas, issuance limits and audit (Block 2.6), isolation tests of the implemented identity and access mechanisms (Block 2.7, Stage 2 completed 2026-12-14). Business-resource isolation is verified by each resource-owning module from Stage 3.)*
  - Stage 9: audit access model review. Stage 10: production tenant, custom domain, environment separation and URLs.

## Related documentation

[Architecture](../ARCHITECTURE.md) · [Tech Stack](../TECH_STACK.md) · [Security](../SECURITY.md) · [Project Status](../PROJECT_STATUS.md) · [ADR index](README.md)
