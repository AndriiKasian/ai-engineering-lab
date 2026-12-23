# AI Engineering Lab — Engineering Standards

| Field | Value |
|---|---|
| Purpose | Canonical source for enforceable engineering standards, testing strategy, quality gates, Definition of Done and exception handling |
| Status | Approved (Stage 0, Block 0.3); accessibility target (WCAG 2.2 Level AA) added and accepted with the UI Design Specification (2026-12-07); OpenAPI export command recorded in Task 1.5.1 (2026-12-08); contract regeneration and drift-check commands recorded in Task 1.5.2 (2026-12-08); typed API client conventions recorded in Task 1.5.3 and refined in Task 1.5.5 (2026-12-08); architecture enforcement recorded in Task 1.6.1 (2026-12-08); test execution, browser smoke tests and the integration role model and guard recorded in Task 1.6.2 (2026-12-08); security and dependency checks recorded in Task 1.6.3 (2026-12-08); continuous integration recorded in Task 1.6.4 and the development workflow and ruleset in Task 1.6.5 (2026-12-08); browser-to-API test recorded in Task 1.7.2 (2026-12-08); LLM retry policy, cancellation wording, budget-contract usage, development-database change procedure, mutation checks, documentation conventions and closure checks K1–K4 recorded in the architecture documentation audit (2026-12-17) |
| Version | 1.36 |
| Last updated | 2026-12-23 |
| Related | [Architecture](ARCHITECTURE.md) · [Tech Stack](TECH_STACK.md) · [Security](SECURITY.md) · [ADRs](adr/README.md) · [Implementation Roadmap](IMPLEMENTATION_ROADMAP.md) |

**Applicability:** application code exists from Stage 1 (backend foundation in `apps/api`). Each standard applies from the stage in which the related code is introduced (see the enforcement matrix in [§7](#7-architecture-enforcement-and-quality-gates)). Architecture decisions are defined in [Architecture](ARCHITECTURE.md) and are referenced, not repeated, here. Security controls are defined in [Security](SECURITY.md).

**Wording:** **must** = required and enforced by a gate or review; **should** = expected unless a recorded reason exists.

## 1. General engineering principles

- **Simplicity and explicit ownership.** Every module, table, contract and job type has one owner ([Architecture §4](ARCHITECTURE.md#4-backend-architecture)). Prefer the simplest design that satisfies the current stage.
- **Incremental, measured optimization.** Build the baseline first; add an optimization only with a measurement showing its effect ([Architecture §9.2](ARCHITECTURE.md#92-approved-implementation-progression)).
- **No premature abstraction.** No speculative frameworks, generic base classes, plugin systems or ports without a real second implementation, external system or test seam.
- **Explicit failure handling.** Every external call, job step and stream has a defined timeout, failure mode and terminal state. Errors are never silently swallowed.
- **Honest reporting.** Test results, metrics, benchmarks and implementation status are reported only from actual runs. Estimated values are labeled as estimates.
- **Proportionate verification.** Every change is verified by the gates it affects; evidence from an unchanged state is reused instead of re-running unrelated suites or repeating reviews without a concrete reason. A change to code, configuration or dependencies is always re-verified, and the mandatory gates of [§8](#8-definition-of-done-and-git-workflow) are never skipped (delivery workflow: [Implementation Roadmap §2](IMPLEMENTATION_ROADMAP.md#2-capacity-and-delivery-approach)).
- **Documentation follows behavior.** A change that alters behavior, a contract, a security control or an architectural decision updates the affected canonical document or ADR in the same block.
- **Small, focused changes.** One concern per change; no unrelated refactoring inside a feature block.
- **Documentation conventions:**
  - Canonical documents are in English and start with a metadata table: purpose, status, version, last updated and related documents.
  - Items are labelled approved, accepted, proposed, candidate, deferred or assumption.
  - Links are relative.
  - Current-state statements name the block they describe. A forward-looking phrase ("not yet", "deferred to", "before Stage N") names the block or stage that resolves it and is revisited at closure ([§8](#8-definition-of-done-and-git-workflow), K3).
  - Material decisions are recorded once, in their ADR or owning section, and linked elsewhere ([Decision Index](adr/DECISION_INDEX.md)).

## 2. Frontend standards

### 2.1 Type safety

- TypeScript `strict` mode must be enabled. `noUncheckedIndexedAccess` should be enabled.
- `any` must not be used without an inline justification; prefer `unknown` plus narrowing.
- Non-null assertions must not be used on API or stream data.
- Generated TypeScript types and the typed HTTP client provide **compile-time** safety only; they do not validate HTTP response payloads at runtime.
- Runtime validation is required at untrusted boundaries where security, correctness or contract risk justifies it — for example SSE event payloads, URL parameters, `localStorage` and data rendered or acted on with security impact. Ordinary API responses are not re-validated at runtime without such a reason.
- SSE runtime validation: the server-side event contract and protocol guarantees are defined in Block 3.8; frontend runtime validation of SSE payloads is implemented in Task 3.9.3 (accepted) with explicit guards over the generated types and no validation dependency: the contract's objects are closed, so unknown properties, a wrong event name, a foreign run, a sequence gap and a start other than `run.started` with sequence 1 are rejected ([Architecture §13](ARCHITECTURE.md#13-deferred-decisions)).

### 2.2 Architecture and imports

The approved dependency rules ([Architecture §5.2](ARCHITECTURE.md#52-dependency-rules-approved)) must be enforced automatically. What is enforced today, and what is not, is listed in [§7.4](#74-architecture-enforcement-as-implemented):

- `shared` must not import from `features` or `app`; `features` must not import from `app` (automated by ESLint; `features` rules since Task 3.9.1, [§7.4](#74-architecture-enforcement-as-implemented)).
- Cross-feature access goes only through a feature's public `index.ts`; deep imports into another feature are prohibited (automated since Task 3.9.1; path-aware, any depth).
- No circular dependencies.
- Feature-to-feature imports are kept to a minimum; composition happens in `app`.
- Network access goes only through `shared/api` (generated client and SSE client). Ad-hoc `fetch` calls in features are prohibited. The typed client exists since Task 1.5.3 (`createApiClient` from `@/shared/api`, [§4.4](#44-contracts)); the SSE client does not exist yet.
- **Exception (Task 2.4.1):** the approved Auth0 SDK (`@auth0/auth0-react`) communicates with the identity provider itself (authorize redirect, token endpoint). Application code never calls the identity provider directly and never stores tokens itself.
- Public frontend configuration comes only from `VITE_*` variables read and validated in `@/shared/config`. Vite substitutes them at build time (or when the dev server compiles a module); the browser validates the embedded values at startup. They are not runtime configuration: changing one requires a rebuild. Every `VITE_*` value is embedded in the bundle and is public: never a secret, credential or client secret. A sanitized `apps/web/.env.example` documents each variable; local values live in the git-ignored `apps/web/.env.local`. Configuration errors name variables, never values.

### 2.3 State ownership

Follow [Architecture §5.3](ARCHITECTURE.md#53-state-management-approved):

- Server data lives in TanStack Query and must not be copied into local or global stores.
- Shareable view state (selected collection, conversation, run, filters) lives in the URL.
- Zustand is used only when shared client state cannot be expressed with React state or the URL.
- Streaming state lives in dedicated hooks/state machines; on completion or reconciliation the related queries are invalidated.

### 2.4 UI states and streaming

- Every data view must handle **loading**, **empty** and **error** states explicitly.
- Every streaming view must handle **provisional**, **completed**, **cancelled**, **failed** and **disconnected/reconciling** states, consistent with the accepted state machine.
- Provisional content must be visibly distinct from validated final content and must never be presented as verified.
- The cancel action must call the explicit cancellation API. Closing the run's own stream is a disconnect, not the cancel action. In Stage 3 request-task execution a disconnect does end the run server-side as `cancelled (client_disconnected)`, unless a terminal state is already committed ([ADR-0009](adr/0009-llm-execution-budget-reservation-and-streaming.md) D14). Neither proves that provider work or billing stopped ([Architecture §6.4](ARCHITECTURE.md#64-streaming-lifecycle-cancellation-and-errors)).
- Stream events are applied at most once per `sequence`; duplicates and stale events are ignored.
- A paid run creation is never repeated automatically. An admission of unknown outcome stays unresolved until a confirmed admission or an explicit discard; the user may resend the identical request (same `client_request_id` and payload). Reconciliation reads are bounded in count and in time, and running out of time is never reported as the run having ended ([Architecture §5.3](ARCHITECTURE.md#53-state-management-approved)).
- Streaming code is tested with controlled `ReadableStream`s fed by hand, so that text can be observed before the stream ends. A buffered mock response (for example a Playwright route) exercises the parser and the interface in a real browser but does not show network streaming, and is reported as such.

### 2.5 Rendering untrusted content

Model output, document text, source previews, tool results and evaluation content are untrusted:

Accepted in [Architecture §6.5](ARCHITECTURE.md#65-provisional-vs-validated-final-content):

- Markdown must be rendered without raw HTML; `dangerouslySetInnerHTML` must not be used for untrusted content (lint-enforced).
- Links must be restricted to safe protocols (`http`, `https`); external links open without opener access.
- Untrusted Markdown must not automatically load external images or other remote resources.
- Source previews and tool results are rendered as text, not as HTML.
- These rules are implemented with the approved rendering stack; no additional library is introduced solely for them. **Implemented for assistant answers in Task 3.9.4 (accepted):** `react-markdown` without plugins and without HTML support, an allow-list of elements (headings rendered at level 3 and below, paragraphs, lists, emphasis, inline code, code blocks, links, line breaks), links restricted to absolute `http`, `https` and `mailto` URLs and opened with `noopener noreferrer`, images never loaded (only their description is shown), and tests of hostile input at every prefix of a streamed answer. A user's own message stays plain text.
- Detailed rules: [Security §5](SECURITY.md#5-application-security).

### 2.6 Accessibility, responsiveness and performance

- **Accessibility target: WCAG 2.2 Level AA** (accepted 2026-12-07). It is a target, not a claim of verified compliance. Each screen is checked against it during implementation, including actual color combinations and interactive states ([UI Design Specification](UI_DESIGN_SPECIFICATION.md)).
- Primary flows must be keyboard-operable with visible focus, labeled controls and sufficient contrast; Radix/shadcn primitives are used rather than custom widgets where available.
- Streaming status is announced through a polite live region at the status level, not per token.
- Layouts must work on narrow and wide viewports; the three-column Workspace collapses on small screens.
- Performance work is measurement-driven: build output size is reviewed in CI output; list virtualization, memoization or render throttling are added only when a measured problem exists.

## 3. Python and backend standards

### 3.1 Typing, linting and formatting

- `mypy` runs in strict mode for application code; tests may use a documented, relaxed configuration.
- Public functions and methods must be fully typed. `Any` and `type: ignore` require an inline reason.
- `Ruff` is the single linter and formatter. The rule set, including security-oriented rules, is selected in Stage 1 and changed only deliberately.
- Commands run through `uv run` (for example `uv run ruff check`, `uv run ruff format --check`, `uv run mypy`, `uv run pytest`).

### 3.2 Modules, layers and routers

- Module boundaries, layer dependencies and ownership follow [Architecture §4](ARCHITECTURE.md#4-backend-architecture); other modules are accessed only through their public interface.
- **Routers are thin:** authenticate, parse and validate input, call one application use case, map the result or error to HTTP. No business logic, authorization decisions or database access in routers.
- **Pydantic schemas** for API requests and responses are separate from ORM models and domain objects. Request models reject unknown fields.
- DTOs crossing module boundaries are immutable data objects, never ORM entities.
- Trivial modules may collapse layers; ports are added only for a real reason ([Architecture §4.2](ARCHITECTURE.md#42-layering-approved-principle-pragmatic-application)).

### 3.3 Transactions and persistence

- The application use case owns each transaction; **repositories never commit**.
- A transaction covers one atomic database operation, not a long-running workflow ([Architecture §4.7](ARCHITECTURE.md#47-transaction-ownership)).
- No external network call (LLM, embeddings, storage, identity provider) inside an open database transaction.
- A state change and the job it requires are written in the same transaction.
- Raw SQL is allowed where justified (for example vector or full-text queries) but must be parameterized; identifiers that cannot be parameterized come only from code-level allowlists.

### 3.4 Async I/O, timeouts and cancellation

- Runtime database access is asynchronous ([ADR-0005](adr/0005-async-database-access.md)): one engine per process, owned by its composition root and used only within that process's event loop; one `AsyncSession` per request, job or unit of work, never shared between concurrent tasks; relationships are loaded explicitly. Migrations run separately with a synchronous engine without a pool and their own credentials ([§3.9](#39-migrations-and-schema-evolution)). The engine sets a 10 s connection timeout and a 30 s server-side statement timeout; pool waits are bounded at 30 s ([Architecture §4.6](ARCHITECTURE.md#46-composition-and-dependency-injection)). A longer statement is set explicitly with `SET LOCAL statement_timeout` inside its own transaction.
- Async code must not block the event loop. CPU-bound or blocking work (for example PDF parsing) runs in the worker or in an explicit thread/process executor.
- **Every outbound call has an explicit timeout.** No unbounded waits on providers, storage, the identity provider or MCP servers.
- Cancellation must propagate: cancellation exceptions are never swallowed, and long operations check cancellation at safe points.
- Run state transitions are atomic and consistent: a run has exactly one authoritative terminal state; cancellation requests are idempotent; a terminal run is never resurrected. A cancellation request may race with completion or failure — whichever terminal transition commits first wins.

### 3.5 Retries and errors

- Retries are bounded, use backoff with jitter, apply only to errors classified as transient, and only to idempotent operations. SDK built-in retries and Tenacity retries must not be stacked unintentionally.
- **Paid LLM provider calls follow a stricter policy** ([ADR-0009](adr/0009-llm-execution-budget-reservation-and-streaming.md) D8, I8):
  - SDK retries are off (`max_retries=0`).
  - A further attempt is made only when all of these hold:
    - non-execution is positively established: the cost basis is `not_executed`, because the transport failed to establish the connection (`provider_connection_failed`) before any request byte was sent;
    - no output was delivered to the client;
    - the attempt limit (three per run) is not reached;
    - the run's deadline still allows the new attempt to be claimed.
  - A connect timeout before sending is therefore retryable. Read timeouts, rate limits, 5xx responses, spend-limit rejections and any failure after the request was sent are not.
  - Each retry is a new attempt: separately admitted, reserved, claimed and accounted, with the same model and no new quota unit.
  - Retries are immediate; there is no backoff.
- Errors are normalized: domain/application errors carry a stable machine-readable code; the API layer maps them to HTTP. Stack traces, provider messages, SQL and internal identifiers are never returned to clients.
- Failures are logged once, at the boundary that handles them, with a correlation ID.
- **Database exceptions** (SQLAlchemy and psycopg) can quote the host, port, user name, database name, SQL text and values echoed by PostgreSQL; `hide_parameters` only stops SQLAlchemy from rendering bound parameters. They must never reach clients, logs or tracebacks unhandled. Implemented for HTTP requests (Task 1.3.3): a registered exception handler logs only exception class names, SQLSTATE and the connection-invalidated flag (`describe_database_error`), never the message, arguments, SQL or traceback, and returns a generic `500`; it runs after the request session has closed, never retries or commits, and leaves unrelated exceptions unchanged.
- **Every other database execution context needs its own safe error boundary before it is introduced:** SSE and other streaming bodies (an exception after the response has started bypasses the HTTP handler), background tasks, worker jobs, the MCP server, scripts and lifespan work. Code must not wrap a database exception in another exception (as `__cause__`/`__context__` or in an `ExceptionGroup`) on a path that reaches logs, because the current boundary matches only the raised exception's own type. Explicitly enabling `sqlalchemy` or `psycopg` debug logging bypasses the boundary and is allowed only locally with synthetic data.

### 3.6 Configuration and secrets

- Configuration is loaded and validated at startup through `pydantic-settings`; missing or invalid configuration fails fast.
- Secrets come only from the environment or the hosting platform's secret store. They never appear in code, fixtures, logs, error messages, frontend bundles or public Git.
- Secret settings are typed as `SecretStr`. `SecretStr` alone does not protect diagnostics: configuration errors never echo rejected values (of any setting), carry no validation context or original exception, and settings-source failures are reported by exception type only. Every secret setting has negative tests with synthetic markers, including real process startup. This does not cover traceback-local or process-memory inspection.
- `.env.example` (and other templates) contain placeholders only; real `.env` files are git-ignored.
- **Database configuration is validated at two levels.** `Settings` checks the shape of `AIEL_DATABASE_URL` and `AIEL_MIGRATION_DATABASE_URL` for every process (each with its own error type), although each process connects only with its own URL. The database infrastructure checks the engine requirements when a process or migration command creates its engine: SQLAlchemy parser consistency, the `postgresql+psycopg` dialect, an explicit user name and port, and no query parameters that would override the connection target, credentials or timeouts. Both levels report fixed messages only. A process that uses the database requires the URL at its composition root when it starts serving, not when it is constructed; migration commands that connect require `AIEL_MIGRATION_DATABASE_URL` and never fall back to `AIEL_DATABASE_URL` (Task 1.3.4).
- Deployment configuration (process environment, `PG*` variables, libpq service and password files) is trusted. Explicit connection target and timeout parameters take precedence over it; TLS and credential settings may come from it ([Architecture §4.6](ARCHITECTURE.md#46-composition-and-dependency-injection)).
- Frontend build-time variables are public by definition and must never contain secrets.

### 3.7 Logging and telemetry

- Logs are structured and carry a correlation ID and, where relevant, `run_id` / `job_id`.
- Sensitive prompt and response content, document text, tokens, credentials and personal data are excluded from logs and traces by default; redaction is applied centrally ([Architecture §11.1](ARCHITECTURE.md#111-architectural-security-responsibilities)).
- Security-significant events go to the restricted audit persistence, not only to logs ([Architecture §11.3](ARCHITECTURE.md#113-usage-quotas-and-security-audit)). From Block 2.6: record them with `record_security_event` (`app.infrastructure.telemetry`) inside the transaction of the change they describe, using controlled lowercase dotted codes and internal identifiers only — never free text, tokens, claims, request content, IP addresses or other personal data. The runtime can only insert audit rows, so audit code must not read them back (`RETURNING`, ORM refresh). Unbounded, unauthenticated event streams (for example authentication failures) stay in logs; repeatable events are bounded, as `quota.exceeded` is (once per counter window).
- Quotas (Block 2.6): costly operations consume quota through Identity's public contract (`consume_private_quota` / `consume_demo_quota`) inside the use case's transaction, together with the protected change; on `QuotaExceededError` the transaction rolls back and `record_quota_rejection` runs in a new short transaction. Quota functions never commit, roll back or close the session.
- Budgets (Block 3.6): every paid provider attempt moves money only through Identity's budget contract (`reserve_budget`, `settle_reservation`, `release_reservation`, `recover_reservation`), inside the caller's short transactions and never across a provider call. On `BudgetExceededError` the transaction rolls back and `record_budget_rejection` runs in a new short transaction. `remaining_budget` is a lock-free snapshot for ranking only, never an authorization. The ledger is the only financial state; usage records are history ([ADR-0009](adr/0009-llm-execution-budget-reservation-and-streaming.md) I1–I11).

### 3.8 Background jobs

Job handlers must follow [Architecture §8](ARCHITECTURE.md#8-background-processing):

- Assume **at-least-once** execution; every handler and step is idempotent.
- Hold a lease and renew it while working; commit results and state transitions only while the fencing token is current.
- Retries are bounded; exhaustion leads to an explicit failed state with a recorded reason.
- Document version activation goes through Knowledge's activation guard ([Architecture §7.3](ARCHITECTURE.md#73-document-versioning-and-activation-approved-behavior)).
- The job schema, locking, lease and fencing implementation are decided in Stage 4; these standards do not prescribe them.

### 3.9 Migrations and schema evolution

- All schema changes go through Alembic migrations, reviewed like code. Applied migrations are never edited.
- Migrations must apply cleanly to an empty database and to the previous schema in CI.
- Changes are **backward compatible across one deployment step** (expand → migrate data → contract), because the API and worker may briefly run different versions.
- Data migrations are idempotent and separated from schema changes where practical.
- Database roles used by migrations and by the running application are separated ([Security §5](SECURITY.md#5-application-security)). Locally since Task 1.3.5: migrations run as `aiel_migrator`, which owns the `aiel` schema; the API runs as `aiel_app`, which has data access only and cannot read or change the migration history ([`infra/README.md`](../infra/README.md#roles-and-privileges)). Privilege ownership ([ADR-0007](adr/0007-database-roles-schemas-and-privilege-ownership.md)) works as follows:
  - New tables and sequences receive the runtime's baseline privileges from provisioning's default privileges; no grant is needed in the revision.
  - The migration that creates a sensitive table restricts it explicitly (`REVOKE … FROM aiel_app`), or the data set gets a separate schema through a reviewed change.
  - A migration that needs the runtime to execute a function grants `EXECUTE` explicitly.
  - Privileges may be narrowed to columns where only some columns may be written. For example, the runtime's `UPDATE` on `chat_attempts` lifecycle columns, and its `INSERT` on `chat_attempts` and `llm_usage_records` without the server-set creation timestamps (Block 3.7). A revision that adds an application-written column to such a table must grant `INSERT` (or `UPDATE`) on it explicitly.
  - Metadata that did not exist for older rows is never invented. Older rows get an explicit "unavailable" status, and a constraint requires complete values for rows created after the migration ([ADR-0009 R7](adr/0009-llm-execution-budget-reservation-and-streaming.md#block-37-implementation-record)).
  - Privilege changes on existing objects are made only by explicit, reviewed migrations. Re-running provisioning never changes them.
  - The provisioning script is for the dedicated local instance only; deployed roles and provisioning follow a separate policy in Stage 10.

**Migration workflow (from Task 1.3.4).** Commands run from `apps/api`; online commands need `AIEL_MIGRATION_DATABASE_URL` (environment or `apps/api/.env`, never `alembic.ini`) with the migration role `aiel_migrator` on a provisioned database; [Architecture §4.6](ARCHITECTURE.md#46-composition-and-dependency-injection) describes the implementation.

| Purpose | Command | Database |
|---|---|---|
| Apply all migrations | `uv run --locked alembic upgrade head` | Yes |
| Show the applied revision | `uv run --locked alembic current` | Yes |
| Revert one revision / everything | `uv run --locked alembic downgrade -1` / `downgrade base` | Yes |
| Check that models and schema match | `uv run --locked alembic check` (fails on any difference) | Yes |
| Create a revision from model changes | `uv run --locked alembic revision --autogenerate -m "<change>"` | Yes, at head |
| Create an empty revision | `uv run --locked alembic revision -m "<change>"` | No |
| Show history and heads | `uv run --locked alembic history`, `alembic heads` | No |
| Render SQL without connecting | `uv run --locked alembic upgrade head --sql` | No |

- Unqualified table names resolve to the `aiel` schema through the roles' `search_path`; the version table is `aiel_migrations.alembic_version`. Revisions do not create, drop or alter schemas, roles or extensions.
- Tables are defined on the shared `metadata` (`app.infrastructure.database.base`), whose naming convention names every constraint and index; the module's model package is imported in `migrations/env.py`.
- Autogenerated revisions are drafts: review and edit them before applying (renames, data migrations, server defaults and extension objects are not reliably detected). Revision files are formatted and linted by Ruff when created and are type-checked with the rest of the backend.
- Migrations are never run by the API or worker at startup. Running them against a shared or deployed database is a deliberate, reviewed step; deployment integration is Stage 10.

**Persistent development database (accepted procedure, applied since Block 2.3).** The developer's persistent local database holds data that must survive. Migrations against it follow these steps; no step is skipped:

1. **Verify the target:** the Compose project, port, database name and connecting role are the expected persistent ones, and the container does not carry the disposable test label.
2. **Verify the starting revision** with `alembic current`.
3. **Back up** before larger migrations, for example new tables with data or privilege changes. Backups are kept under the ignored `.local/` directory and never committed.
4. **Upgrade** with `alembic upgrade head` as `aiel_migrator`.
5. **Post-migration checks:**
   - `alembic check`;
   - ownership, constraints and runtime privileges of the new objects;
   - existing data unchanged, compared with counts and checksums taken before.
6. **Never** reset the database, drop its volume or downgrade it without an explicit developer decision.

Diagnostic output that names the host, user or database (`alembic current --verbose`) is not published.

## 4. API and contract standards

### 4.1 Conventions

- Resources live under `/api/v1`; paths use plural nouns; HTTP methods follow their standard semantics.
  - **Exception (approved 2026-12-09, Task 2.3.3):** `GET /api/v1/me` names the authenticated caller's own singleton resource. Other singleton paths need an explicit approval.
- Domain module routes live in the owning module's API layer and carry the `/api/v1` prefix on their own `APIRouter`; the composition root includes them without adding a prefix ([Architecture §6.1](ARCHITECTURE.md#61-rest-api-approved-scope)).
- Responses that identify the authenticated caller are sent with `Cache-Control: no-store` (first applied to `GET /api/v1/me`).
- Ownership is derived from the server-side principal (`PrivatePrincipal.user_id`), never from caller-supplied owner fields; owner scope is enforced inside the database query ([Architecture §6.2](ARCHITECTURE.md#62-authentication-and-authorization-boundaries)).
- Within `v1`, changes are additive. A breaking change requires a new version or an explicit, documented migration.
- Collection endpoints are paginated with keyset (cursor) pagination over a unique, deterministic order and a bounded `limit`; cursors are opaque and validated (decided with the first list endpoint, `GET /api/v1/conversations`, Block 3.8).
- Identifiers are opaque to clients. Authorization never relies on identifiers being hard to guess.
- Request and response bodies are validated by Pydantic models; responses never include fields the caller is not authorized to see.

### 4.2 HTTP error semantics

| Situation | Status |
|---|---|
| Malformed or invalid input | `400` / `422` |
| Missing or invalid authentication | `401` |
| Authenticated but action not permitted on an accessible resource | `403` |
| Resource does not exist **or is not accessible to the principal** | `404` (avoids disclosing existence) |
| State conflict (for example invalid run or version transition) | `409` |
| Payload too large / unsupported media type | `413` / `415` |
| Rate limit, quota or budget exceeded | `429` |
| Upstream provider failure or timeout | `502` / `503` / `504` with a sanitized code |
| Unexpected server error | `500` with a sanitized code |

Chat endpoints use the error envelope `{"error": {"code", "message", "retry_after"?, "run_id"?, "fields"?}}` with stable codes ([Architecture §6.1](ARCHITECTURE.md#61-rest-api-approved-scope), decided in Block 3.8). Validation errors report field locations only, never submitted values. Request bodies on chat paths are bounded before JSON parsing (`413 request_too_large`; declared or chunked), and request models refuse unknown fields at every nesting level (Task 3.8.2). Identity endpoints keep their `detail` format, and authentication failures keep Identity's responses everywhere.

### 4.3 Authentication and authorization

- Every endpoint requires authentication except `/health` and explicitly designated demo endpoints, which run under the restricted demo principal.
- Authorization is enforced in the application layer of the owning module on every request, using the server-side principal — never identities or scopes supplied in the request body or by a model.
- Each new endpoint ships with negative authorization tests ([§6](#6-testing-strategy)).

### 4.4 Contracts

- The OpenAPI document is generated from FastAPI; `packages/api-contract` is regenerated and committed; CI fails on drift ([ADR-0004](adr/0004-generated-api-contracts.md)).
- The document is exported from `apps/api` with `uv run --locked python -m app.openapi_export [--output <path>]` (Task 1.5.1): from the real application, without a server, lifespan or database, using the validated production-default settings only (never the environment or `.env`), as canonical JSON (object keys sorted; array order as generated, not normalized; two-space indentation; UTF-8; one trailing newline). The served `/openapi.json` and documentation endpoints keep the production policy. Output is deterministic for the same source, `uv.lock` and Python version; a FastAPI or Pydantic upgrade may change it. The exporter itself is unchanged by the contract package.
- The generated contract lives in `packages/api-contract` (`@aiel/api-contract`): `openapi.json` and `src/schema.ts` (`openapi-typescript` 7.13.0, default options) are committed and never edited by hand. Each generator owns its file's bytes: no formatter or linter runs on or is configured for them, and drift is defined byte for byte. Consumers import only the type-only public interface (`paths`, `components`, `operations`).
- After a change to the API contract, run `corepack pnpm run contract:generate` from the repository root and commit both artifacts with the change. `corepack pnpm run contract:check` verifies them: exit **0** in sync; exit **1** drift (each stale artifact, and a missing artifact, is named; regenerate and commit); exit **2** execution or tooling error, which is never drift and never a pass. The TypeScript is generated from the fresh export, not from the committed JSON.
- Prepared environments are required: `corepack pnpm install --frozen-lockfile` at the root and `uv sync --locked` in `apps/api` beforehand, under Node.js 24 (`nvm use`). Neither command installs or synchronizes (`uv run --locked --no-sync`); Python bytecode writing is disabled; temporary files go to the system temporary directory (`TMPDIR` honoured) and are removed on success, drift and error. `contract:check` writes nothing in the repository, including ignored files. Neither command starts a server or uses a database or the network.
- Known limitations: `contract:generate` writes the two artifacts one after the other, not atomically as a pair, so a failure between the writes can leave them inconsistent (rerun the command, then `contract:check`). Termination of child processes on interruption is best-effort. The `openapi-typescript` peer exception for TypeScript 6.0.3 is empirical ([Tech Stack](TECH_STACK.md)); recheck it, and the generated bytes, on any upgrade of `openapi-typescript`, TypeScript, FastAPI or Pydantic. The drift check also runs in CI on every push and pull request ([§7.6](#76-continuous-integration)).
- Private API calls use `createAuthenticatedApiClient({ getAccessToken })` from `@/shared/api` (Task 2.4.3), with the Auth0 SDK's `getAccessTokenSilently` supplied by `features/auth`; public calls (`/health`) use `createApiClient()`, which never sends credentials. The client asks for a token on every request; the SDK answers from its in-memory cache and renews only when needed, so this is not a network call per request. Never attach tokens by hand, cache them, or pass a per-request `baseUrl` to the authenticated client (it refuses other origins). Classify outcomes explicitly: `AccessTokenError` (no request sent; `interactionRequired`), `AbortError` (cancelled), `TypeError` (network), HTTP status. Never retry an authenticated request automatically after `401`. Demo endpoints use the same client with `authorizationScheme: "Demo"` and the demo session token (Block 2.5); private and demo credentials are never sent to each other's endpoints.
- Frontend API calls use the typed client from `@/shared/api` (Task 1.5.3): `createApiClient()` returns openapi-fetch's `Client<paths>` typed with the generated contract. Never declare API request or response types by hand, and never use `any` or type assertions to widen a contract type. Call paths exactly as the contract names them (`/health`, `/api/v1/...`); the base URL is an origin only (no path, query, fragment or credentials; errors never echo it) and defaults to the page's origin. Handle the three outcomes explicitly: `data` (2xx), `error` with `response.status` (other HTTP statuses), and a rejected promise (transport failure, abort through `signal`). Statuses the contract does not declare (404, 500, a proxy's 502) can still occur: `error` may hold a body even where its type is `never`, so decide on `response.ok` and `response.status`. Types are compile-time safety, not runtime validation: response bodies are not checked against the contract at runtime. Tests inject a controlled `fetch` (`createApiClient({ baseUrl, fetch })`); no real network.
- Local development reaches the API through the Vite development proxy, which forwards only `/health` and `/api/v1/*` to `http://127.0.0.1:8000` (start the API with the README command). Production routing is not provided by the build and is decided in Stage 10.
- SSE events use the accepted envelope (`type`, `run_id`, `sequence`, timestamp, typed `data`) and each event type has a published schema ([Architecture §6.3](ARCHITECTURE.md#63-sse-event-contracts-approved-event-set)).
- Runs have an authoritative server-side state retrievable through the API; terminal state is persisted before the terminal event is sent.
- Cancellation is an explicit, idempotent API operation; it requests cancellation but does not guarantee a cancelled outcome if the run has already reached or is reaching another terminal state. Recovery after disconnect uses the run-status API. Reconnection, replay and cancellation semantics are decided in [ADR-0009](adr/0009-llm-execution-budget-reservation-and-streaming.md) D14: no event replay, reconciliation through the run status, explicit cancel, and own-stream disconnect finalized as `cancelled (client_disconnected)`. They are implemented in Block 3.8.
- Operations that clients may retry and where duplicates are harmful (for example run creation) should be idempotent; the mechanism is chosen with the endpoint. For chat runs it is a client-generated `client_request_id` with a request fingerprint ([ADR-0009](adr/0009-llm-execution-budget-reservation-and-streaming.md) D14, Block 3.8). Admission resolves conflicts deterministically: the existing key first (`run_exists` or `idempotency_key_reused`), then the conversation's active run, the owner's active-run limit and the context boundary, under one transaction-scoped advisory lock per owner; unique constraints are the backstop ([ADR-0009 C6](adr/0009-llm-execution-budget-reservation-and-streaming.md#block-38-implementation-record), Task 3.8.2).

## 5. AI engineering standards

- **Native first:** provider SDKs behind the LLM Gateway before LangChain/LangGraph; frameworks are adopted only where they add measured value ([ADR-0003](adr/0003-llm-gateway-native-sdks-first.md)).
- **Provider isolation:** only the LLM Gateway and the embedding contract import provider SDKs. Feature code never calls a provider directly.
- **Explicit model configuration:** model IDs, parameters and limits come from configuration, not scattered literals. Every invocation records model ID, parameters, prompt template version, tokens, latency, success and estimated cost.
- **Embedding versioning:** embeddings record model and dimensions; incompatible changes trigger reindexing.
- **Prompts as code:** prompt templates are versioned in the repository, reviewed like code, and referenced by version in usage records and evaluation results. Prompts contain no secrets.
- **Context management:** context assembly enforces explicit token budgets; history inclusion is deliberate and measured.
- **No model-driven tools in ordinary chat:** LLM-only and chat RAG flows expose no tools to the model; application-controlled retrieval and embedding remain allowed. A tool request generated by the model in ordinary chat is never executed and is recorded as an anomaly. Model-driven tools exist only in Agent Research ([Architecture §9.1](ARCHITECTURE.md#91-components-and-boundaries)).
- **Untrusted inputs:** retrieved text, document content, tool results and MCP results are untrusted data. Delimiting and labeling them in prompts is a mitigation, **not** a security boundary ([Security §6](SECURITY.md#6-ai-security)).
- **Structured outputs:** model output that drives application behavior (tool arguments, classifications, routing) must be schema-validated before use; invalid output is a handled failure.
- **Evidence and citations:** citation validation is deterministic and checks cited IDs against the authorized evidence retrieved for the run. Ownership of the reusable validation contract remains deferred to Stage 6 ([Architecture §4.5](ARCHITECTURE.md#45-cross-module-communication-and-data-access)). Groundedness is assessed by evaluations, not by citation validation.
- **Abstention:** when evidence is insufficient, the system abstains; grounded and LLM-only answers are always distinguished.
- **Bounded agents:** iteration, tool-call, time, token and cost limits are mandatory; tools are allowlisted and read-only; authorization and budget are rechecked before every tool execution; human approval never widens permissions ([Architecture §9.3](ARCHITECTURE.md#93-agent-research-boundaries)).
- **Budgets:** costly operations pass atomic admission and reserve budget against **estimated** cost before execution; actual provider-reported usage is reconciled afterwards. Reports distinguish estimated, provider-reported and reconciled values. Reservation bounds admission; it does not guarantee an exact upper bound on external billing, because in-flight work and delayed provider accounting can differ ([Architecture §11.3](ARCHITECTURE.md#113-usage-quotas-and-security-audit)).
- **Model selection and routing** ([Architecture §9.5](ARCHITECTURE.md#95-model-selection-and-routing)): model identifiers, capabilities, limits and prices come from the Model Registry, never from literals in feature code; prices are versioned and dated. Selection policy stays out of provider adapters ([ADR-0006](adr/0006-model-registry-and-routing.md)). A manual selection is executed as selected or refused, never replaced, and is not exempt from policy; automatic routing requires an explicitly selected or authorized policy. Routing, escalation, retry and fallback are separate, named code paths; the gateway never switches model or provider itself, and escalation or an explicitly configured and authorized fallback goes through a new routing decision. The router checks eligibility and remaining budget; the application use case checks authorization, quota and budget through the owning modules' contracts (never reimplementing them), reserves the budget and issues an execution grant; the gateway revalidates the grant (selected model and mandatory execution policies) immediately before each provider invocation without importing domain modules ([ADR-0009](adr/0009-llm-execution-budget-reservation-and-streaming.md) D1). No paid invocation runs without an atomic budget reservation, reconciled with actual usage afterwards; tests cover concurrent admission. Escalation, retry and routing loops have explicit limits. Every call, including classifier, validator, retry and escalation calls, is accounted with requested and actual model, routing reason, tokens, estimated cost and latency. An LLM-based classifier is an ordinary gateway invocation with an explicitly configured, authorized classifier model and must not call automatic routing recursively; its output is schema-validated, restricted to allowlisted candidates and followed by deterministic enforcement; model-reported confidence is not treated as evidence of quality. No private project data goes to a provider whose retention, training and data-handling policies have not been verified. Routing changes are kept only when an evaluation shows the benefit.
- **No silent fallback** (Accepted, [Architecture §11.2](ARCHITECTURE.md#112-principal-failure-scenarios)): a provider or model fallback must be explicitly permitted by configuration, satisfy the applicable data-handling policy, pass authorization, policy and budget checks, record the actual provider and model in usage and evaluation metadata, and never be concealed from the user or evaluation results. Fallback itself is not required.
- **Reproducible evaluations:** every evaluation result records dataset version, configuration, model IDs, parameters, prompt versions and date; raw outputs are retained (privately where required); limitations and sample sizes are reported; no unsupported significance or improvement claims.

## 6. Testing strategy

### 6.1 Test types

| Test type | Purpose | Boundaries | Runs | From stage |
|---|---|---|---|---|
| Backend unit | Domain rules, use cases, validation, error mapping | No network, no real database; provider and storage adapters replaced at the composition root | Every change, CI | 1 |
| Backend integration | Repositories, migrations, transactions, job claiming, vector and full-text queries, authorization inside queries | Real PostgreSQL with pgvector (Docker); mocked LLM providers | Every change touching database code, CI (CI from Block 1.6) | 1 |
| Frontend unit/component | Hooks, state machines, rendering of states, safe rendering | Vitest + RTL; network mocked at the client boundary | Every change, CI | 1 |
| End-to-end | Critical user flows across web and API | Playwright against the local stack with mocked providers. Since Task 1.6.2: browser smoke tests of the built application shell; flows across web and API from Block 1.7 | CI for critical flows | 1+ |
| API contract | OpenAPI and generated TypeScript in sync; SSE event schemas | Regenerate and diff | Every change, CI | 1 |
| Architecture boundary | Module, layer and frontend import rules | Static import analysis | Every change, CI | 1 |
| Security negative | Authorization, isolation, injection, upload, rendering, tool and budget abuse | Unit, integration or E2E level as appropriate | Every change, CI | 2+ (with each feature) |
| Deterministic mocked-provider | LLM, embedding and agent flows with scripted provider responses, including failures and malformed output | No real provider calls | Every change, CI | 3+ |
| Real-provider checks | Verify actual provider behavior, streaming and structured outputs | Small, bounded, budgeted | Manually or on an explicit trigger — never per commit | 3+ |
| AI evaluations | Retrieval, answer, citation, groundedness and agent quality on versioned datasets | Paid, controlled workflow | Explicit runs with recorded configuration | 5–8 |

**Running the backend suites (from Task 1.3.3; role model since Task 1.6.2).** `uv run --locked pytest` runs `tests/unit` only; unit tests need no database. The integration suite runs with `scripts/api-integration-tests.sh` (below) or, against a project started the same way, with `uv run --locked pytest tests/integration`.

It needs five variables for one disposable, provisioned database:
- `AIEL_TEST_ADMIN_DATABASE_URL`: the test-only role `aiel_test_admin`;
- `AIEL_TEST_APP_DATABASE_URL`: `aiel_app`;
- `AIEL_TEST_MIGRATION_DATABASE_URL`: `aiel_migrator`;
- `AIEL_TEST_POSTGRES_CONTAINER` and `AIEL_TEST_COMPOSE_PROJECT`.

The project uses `infra/compose.yaml` with the test-only override `infra/compose.test.yaml`, which adds the disposable label and creates `aiel_test_admin` (`LOGIN CREATEDB`, `CONNECT` and `CREATE` on the test database only). Responsibilities:

- **Test role:** engine, session and migration-mechanics tests create objects only in their own `aiel_it_<random>` schema or `aiel_it_mig_<random>` database, own them and drop them. Only that role connects to those databases, so forced drops end only its own sessions, without `pg_signal_backend`. The role also reads the catalog for the role tests.
- **`aiel_app` and `aiel_migrator`:** least-privilege tests (`tests/integration/test_roles.py`) run as the real roles. `aiel_migrator` removes the objects that test migrations created, and runs the read-only checks that name objects in its schemas.
- **Superuser:** no test uses a superuser credential. The repeated-provisioning tests re-run the real provisioning script with `docker exec` inside the disposable container ([Security §9](SECURITY.md#9-residual-risks-and-security-exceptions)).

**Mandatory guard (Task 1.6.2).** The session-scoped, autouse fixture `disposable_target` runs before the first test's fixtures open any connection, including on a direct `pytest` run. It fails every test, never skips, unless all checks pass:
1. All five variables are set.
2. Each URL uses `postgresql+psycopg`, its expected role, a loopback host, and the same host, port and database as the others. The container name belongs to the project.
3. For each URL, the container (`tests/support/disposable_postgres.py`) has the label `org.aiel.test-infrastructure=disposable`, the Compose project and service `postgres`, is running, publishes the URL's port on loopback and serves its database (`POSTGRES_DB`).
4. Read-only queries show that each URL connects as its role with the expected attributes. None may be a superuser, and only the test role has `CREATEDB`.

The same container checks run again before every provisioning re-run. Failures are reported without a traceback and never contain URLs or passwords. **Guarantees and limits:** the guard prevents the suite from running against a misconfigured, unlabelled or non-matching target. It compares metadata, so it protects against mistakes, not against a configuration built deliberately to imitate a disposable container.

**Test execution (Task 1.6.2).** Commands, from the repository root unless noted. Node.js 24 (`nvm use`) for every JavaScript command. None of them calls a paid or external AI service.

| Category | Command | Requirements | Isolation and cleanup |
|---|---|---|---|
| Backend unit | `uv run --locked pytest` (in `apps/api`) | uv; no database, Docker or network | `tests/unit` only (`testpaths`) |
| Backend integration | `scripts/api-integration-tests.sh [pytest args]` | bash, Docker Engine 25+ with Compose v2, python3, uv; macOS or Linux | Each run creates its own Compose project `aiel-it-<random>` from `infra/compose.yaml` and the test-only override, with:<br>- synthetic random passwords in a private scratch env file;<br>- a free loopback port chosen by Docker.<br>It clears inherited `COMPOSE_*`, `POSTGRES_*` and `AIEL_*` variables and passes the five `AIEL_TEST_*` variables through the environment only. On success, failure or interruption it always runs `down -v` for that project only, deletes the scratch directory and verifies that no container, volume or network of the project remains. Exit status: pytest's, or 2 for an environment failure. The guard below still runs |
| Architecture | `uv run --locked lint-imports` (in `apps/api`); `corepack pnpm run lint` (in `apps/web`) | — | [§7.4](#74-architecture-enforcement-as-implemented) |
| Frontend unit and component | `corepack pnpm run test` (in `apps/web`) | — | Vitest with jsdom; `src/**/*.test.{ts,tsx}` |
| Browser E2E (smoke and browser-to-API) | `corepack pnpm run test:e2e` (in `apps/web`) | Chromium installed once per machine: `corepack pnpm exec playwright install chromium` (user cache, outside Git; add `--with-deps` on a fresh Linux host) | Playwright starts three test-owned servers, never reused, so a taken port fails the run:<br>- the production build in `.e2e/dist`, served by `vite preview` on `127.0.0.1:4783`;<br>- the Vite development server on `127.0.0.1:4784`;<br>- FastAPI on `127.0.0.1:8000`, the development proxy's fixed target, so a developer's own API server must be stopped first. It needs the prepared backend environment (`uv sync --locked`). All seven settings are set explicitly with non-secret values, and the database URLs point at a closed port.<br>It stops all three after the run. Results, traces and the HTML report go to `apps/web/.e2e/` (git-ignored) |
| API contract | `corepack pnpm run contract:check`; `corepack pnpm --filter @aiel/api-contract --fail-if-no-match run typecheck` | Prepared environments ([§4.4](#44-contracts)) | Writes nothing |

**Browser smoke tests** (`apps/web/e2e/`, Playwright with real Chromium in new headless mode, production build). They check:
- the `/` → `/workspace` redirect inside the shell, signed out: the Workspace shows the sign-in prompt (Task 2.4.2);
- that unavailable sections are not interactive (no `href`, a real click does not navigate, Tab skips them);
- Not Found inside the shell, with its link back;
- the mobile drawer at 390 × 844 opening and closing with Escape, with focus returned.

**Authentication tests** (Task 2.4.2). `e2e/auth.spec.ts` runs the real application and Auth0 SDK in Chromium against a **test-owned simulation of the synthetic tenant** (`e2e/support/syntheticTenant.ts`): Playwright routes the reserved E2E domain, answers `/authorize` (code with the request's `state`; `login_required` by `postMessage` for silent authentication), checks the PKCE verifier at `/oauth/token`, returns unsigned synthetic tokens and handles `/v2/logout`. It covers sign-in, the guarded Workspace, sign-out and a reload without a tenant session. Since Task 2.4.3 the specs also answer `GET /api/v1/me` themselves (`e2e/support/syntheticApi.ts`): the real API does not trust synthetic tokens, so this checks the browser side (the real SDK's token reaching the typed client's same-origin request, and the interface's reaction to `200` and `401`), not backend authentication. Component tests replace `fetch` with `src/testing/api.ts` where the authenticated client runs. Component tests replace the SDK with the stand-in `src/testing/auth0.ts` (`vi.mock("@auth0/auth0-react", () => import("@/testing/auth0"))`), which is never imported by application code. There is no authentication bypass or test flag in the application.

They confirm the built application in a browser and do not repeat the component tests. Timeouts are bounded: 15 s per test, 5 s per assertion and action, 10 s per navigation, 120 s for server start, 5 minutes per run. `retries: 0` and `forbidOnly`.

**Browser-to-API test** (`apps/web/e2e/api.spec.ts`, Task 1.7.2). Chromium imports the application's real typed client (`/src/shared/api/index.ts`) from the Vite development server and calls `createApiClient().GET("/health")`. The request goes through Vite's same-origin development proxy to the real FastAPI application. The test asserts the response URL, status 200, the JSON content type, the typed body `{ status: "ok" }` and no error. Nothing is mocked, no test route exists, and no test code is in the production build. Limitations:
- the development proxy is used; production routing is Stage 10;
- `/health` does not touch PostgreSQL, by design;
- port 8000 must be free;
- the developer's `apps/api/.env` is still read: its values are overridden, but an unreadable or non-UTF-8 file stops the test API with a sanitized error.

**Failure diagnostics.**
- Playwright keeps a screenshot, the trace (`corepack pnpm exec playwright show-trace <trace.zip>`) and an error-context file for each failed test, plus the HTML report in `.e2e/report`. The application has no secrets, so these artifacts contain none; they stay local.
- The integration runner prints the last 40 PostgreSQL log lines if the database does not become healthy. The provisioning script keeps role passwords out of the server log. The runner never prints URLs or passwords.

**CI.** These commands run unchanged in GitHub Actions ([§7.6](#76-continuous-integration)): the integration runner and Playwright on `ubuntu-24.04`, with Chromium and its Linux dependencies installed per run.

No coverage percentage is mandated. Coverage reports may be produced as information; the gate is that critical scenarios below are tested.

**Mutation checks (used in Stages 2–3).** For a material guarantee (atomicity, idempotency, privilege, isolation), the test's power is shown by temporarily breaking the guarded condition in the implementation, for example by removing a `WHERE` clause or a state check. The test must fail. The change is then reverted and the check is recorded with the evidence (for example [ADR-0009 I2–I10](adr/0009-llm-execution-budget-reservation-and-streaming.md#block-36-implementation-record-accepted-2026-12-16)). Mutation checks are manual and temporary, never committed, and supplement the tests rather than replace them.

### 6.2 Critical scenarios

These must exist as automated tests by the stage that introduces the behavior:

| Area | Scenario |
|---|---|
| Authorization | User B cannot read, list, stream, cite or delete user A's collections, documents, conversations or runs (expects `404`) |
| Retrieval isolation | Searches with two owners' data return only the caller's authorized, active, non-deleted chunks — including through vector-index paths |
| Demo isolation | The demo principal reaches only demo collections and cannot upload |
| Jobs | Two workers race for one job → one claim; lease expiry → job reclaimed; stale worker commit rejected by fencing; retries exhausted → explicit failed state |
| Versioning | Outdated job does not replace a newer active version; failed update keeps the previous active version; deleted version is never reactivated |
| Storage | Orphan cleanup skips objects inside the grace period and objects that gained a reference |
| Budgets | Concurrent costly requests near a limit cannot together be admitted beyond the available budget; reservations are reconciled with provider-reported usage; estimated and actual values are recorded separately |
| Public demo | Demo-wide resource and cost budget stops further costly demo operations when exhausted, independently of per-session limits |
| Citations | Cited IDs outside the retrieved authorized set are rejected; abstention on insufficient evidence |
| Streaming and cancellation | Duplicate and out-of-order events ignored; after a disconnect the client reconciles via run status; a disconnect of the run's own stream finalizes `cancelled (client_disconnected)` only if no terminal state was committed, and aborting any other request cancels nothing (Stage 3 request-task execution, ADR-0009 D14); explicit cancel of a running run yields the cancelled state; cancel racing with completion or failure yields exactly one terminal state; repeated cancel requests are idempotent; a terminal run never changes state again |
| Agents | Iteration, tool-call and budget limits stop the run; disallowed tool or invalid arguments are not executed; rejected, expired or mismatched approval prevents execution; authorization, tool policy, approval validity and budget revalidated immediately before execution |
| Ordinary chat | A model-generated tool request in LLM-only or chat RAG mode is never executed and is recorded |
| Prompt injection | Injected instructions in documents cannot trigger tools, change authorization scope or cause unvalidated citations |
| Rendering | Raw HTML, `<script>` tags, event-handler attributes, `javascript:` and `data:` links, and remote images (`![](https://…)`) in model output, documents, source previews or tool results render inert — no script execution and no automatic remote request |
| Uploads | Wrong type, spoofed type, oversized and malformed files are rejected or fail safely within parser limits |
| Providers | Timeouts, rate limits and provider errors → typed failure without automatic retry; a connection-establishment failure before sending → at most two further attempts within the run deadline, each separately reserved ([§3.5](#35-retries-and-errors)); malformed structured output handled |
| Migrations | Upgrade from empty and from the previous schema succeeds |

## 7. Architecture enforcement and quality gates

### 7.1 Enforcement matrix

Script and command names are finalized in Stage 1. "Blocking" means the change cannot merge or be considered done while the gate fails.

| Rule | Mechanism | Tooling (status) | Local verification | CI | Stage | Gate |
|---|---|---|---|---|---|---|
| Frontend dependency boundaries | Static import analysis | ESLint restricted-import, restricted-global and restricted-property rules (implemented in Task 1.6.1, [§7.4](#74-architecture-enforcement-as-implemented)); dependency-cruiser (Candidate) for resolved-path and cycle checks | `corepack pnpm run lint` (in `apps/web`) | Yes (`ci.yml`, [§7.6](#76-continuous-integration)) | 1 | Blocking |
| Backend module and layer boundaries | Import contracts | Import Linter (Approved; 2.17, Task 1.6.1, [§7.4](#74-architecture-enforcement-as-implemented)) | `uv run --locked lint-imports` (in `apps/api`) | Yes (`ci.yml`, [§7.6](#76-continuous-integration)) | 1 | Blocking |
| Python lint and format | Static analysis | Ruff (Approved) | `uv run ruff check`, `uv run ruff format --check` | Yes | 1 | Blocking |
| Python types | Static type checking | mypy (Approved) | `uv run mypy` | Yes | 1 | Blocking |
| TypeScript lint and format | Static analysis | ESLint, Prettier (Approved) | `corepack pnpm` scripts | Yes | 1 | Blocking |
| TypeScript types | Type checking | TypeScript compiler (Approved) | `corepack pnpm` typecheck script | Yes | 1 | Blocking |
| Backend unit and integration tests | Test suite | pytest, pytest-asyncio, PostgreSQL + pgvector container (Approved) | `uv run --locked pytest` (unit); `scripts/api-integration-tests.sh` (integration, disposable Compose project, guarded; [§6.1](#61-test-types)) | Yes | 1 | Blocking |
| Frontend tests | Test suite | Vitest, RTL (Approved) | `corepack pnpm` test script | Yes | 1 | Blocking |
| End-to-end critical flows | Browser tests | Playwright (Approved) | `corepack pnpm` E2E script | Yes | 1+ | Blocking for designated critical flows |
| Frontend build | Production build | Vite (Approved) | `corepack pnpm` build script | Yes | 1 | Blocking |
| Migrations | Apply to empty and previous schema; model/migration consistency | Alembic (Approved; 1.20.1 installed in Task 1.3.4) | `uv run --locked alembic upgrade head`, `downgrade base`, `check` ([§3.9](#39-migrations-and-schema-evolution)); run by `tests/integration/test_migrations.py` against fresh databases and by `tests/integration/test_roles.py` as the migration role (Task 1.3.5); in CI since Task 1.6.4 | Yes | 1 | Blocking |
| Generated-contract drift | Regenerate OpenAPI and TypeScript, fail on diff | Repository script `scripts/api-contract.mjs` (implemented in Task 1.5.2) | `corepack pnpm run contract:check`; package type test: `corepack pnpm --filter @aiel/api-contract --fail-if-no-match run typecheck` | Yes (`ci.yml`, [§7.6](#76-continuous-integration)) | 1 | Blocking |
| Python dependency vulnerabilities | Vulnerability audit | pip-audit (Approved; 2.10.1, Task 1.6.3) | `scripts/python-dependency-audit.sh` ([§7.5](#75-security-and-dependency-checks)) | Yes (`ci.yml`, [§7.6](#76-continuous-integration)) | 1 | Blocking: any advisory fails; an incomplete audit fails |
| JavaScript dependency vulnerabilities | Vulnerability audit | `corepack pnpm audit` (Approved; verified in Task 1.6.3) | `scripts/javascript-dependency-audit.sh` ([§7.5](#75-security-and-dependency-checks)) | Yes (`ci.yml`, [§7.6](#76-continuous-integration)) | 1 | Blocking: any severity fails; a registry error fails |
| Secret scanning | Repository and history scan | Gitleaks (Approved; 8.30.1, Task 1.6.3) | `scripts/secret-scan.sh` (history and current files; [§7.5](#75-security-and-dependency-checks)) | Yes (`ci.yml`, [§7.6](#76-continuous-integration)) | 1 | Blocking |
| Dependency updates | Automated update proposals | Dependabot (Approved; configuration committed in Task 1.6.3) | — (`.github/dependabot.yml`) | GitHub | 1 | Advisory (each update still passes all gates; no automatic merging) |
| Security negative tests | Test suites | pytest, Vitest, Playwright | As above | Yes | 2+ | Blocking |
| Real-provider checks and AI evaluations | Explicit, budgeted runs | Evaluation runner (Approved) | Manual | Manual trigger only | 3+ | Advisory for merge; required evidence for related acceptance criteria |
| AI-assisted review | Claude Code review of diffs | Claude Code (Approved) | On request | Controlled headless review (Track B, later) | 0+ | Advisory only |

The two audit tools do not necessarily expose equivalent severity metadata or identical threshold options. Their capabilities are verified in Stage 1 and a concrete, documented blocking policy is defined per tool; dependency vulnerability scanning remains a required gate.

### 7.2 Deterministic gates vs AI-assisted review

- Deterministic gates (linters, type checkers, boundary checks, tests, builds, audits, scanners) decide whether a change passes.
- AI-assisted review is advisory. It may find issues, but it must never replace, override or waive a deterministic gate, and its output is not evidence that a check passed.
- Optimized Claude Code rules, skills, hooks and subagents are Track B deliverables, introduced after the baseline ([Implementation Roadmap §8](IMPLEMENTATION_ROADMAP.md#8-cross-cutting-tracks-and-concerns)); they are not defined here.

### 7.3 Exception process

A justified exception to an architectural, quality-gate or security rule must be **approved by the developer** and recorded before merge. AI-assisted tools may propose an exception but cannot approve one, and cannot disable or bypass a required gate autonomously. No exception may silently weaken an approved authorization or data-isolation requirement; any change to those requires an explicit, documented decision.

Each exception records:

| Field | Content |
|---|---|
| Rule | The rule or gate being bypassed |
| Scope | Exact files, endpoints or dependencies affected |
| Rationale | Why compliance is not possible or not proportionate now |
| Compensating control | What limits the risk in the meantime |
| Owner and approval | The developer (accountable decision maker), with approval date |
| Expiry or review condition | Date, stage or event at which the exception is removed or re-reviewed |

- Inline suppressions (`# type: ignore`, `# noqa`, lint disables, boundary-rule exclusions) must include a reason and a reference to the recorded exception.
- Architectural exceptions are recorded in an ADR or in [Project Status](PROJECT_STATUS.md#open-decisions-and-blockers); security exceptions are recorded in [Security §9](SECURITY.md#9-residual-risks-and-security-exceptions).
- Exceptions are reviewed at each milestone; expired exceptions are removed or renewed explicitly.

### 7.4 Architecture enforcement as implemented

Task 1.6.1; run locally and in CI ([§7.6](#76-continuous-integration)). Commands: `uv run --locked lint-imports` from `apps/api` (Import Linter contracts in `apps/api/pyproject.toml`), and `corepack pnpm run lint` from `apps/web` (rules in `apps/web/eslint.config.js`). A rule is listed as **automated** only if a negative control showed that the checker rejects a violation of it; the controls are recorded in [Project Status](PROJECT_STATUS.md#task-161--architecture-enforcement).

| Rule (source) | Mechanism | Scope | Verification | Limitations / deferred |
|---|---|---|---|---|
| Composition roots on top: nothing imports `app.main_api` or `app.openapi_export` except the export tool importing the API root; the HTTP edge (`app.api`) and the domain modules (`app.modules`; since Block 2.2, the two never import each other) are above infrastructure, and configuration (`app.config`) is the lowest layer ([Architecture §4.3, §4.6](ARCHITECTURE.md#46-composition-and-dependency-injection)) | **Automated:** Import Linter `layers` contract `process-layers` | `app` | Positive: current graph kept. Negative: `app.config` → `app.infrastructure`, `app.infrastructure` → `app.main_api` and `app.api` → `app.main_api` were rejected | Process-level packages only; worker and MCP composition roots are added when they exist |
| The API runtime does not import migration tooling ([Architecture §4.6](ARCHITECTURE.md#46-composition-and-dependency-injection), ADR-0005) | **Automated:** Import Linter `forbidden` contract `api-runtime-without-migrations` | `app.main_api`, `app.openapi_export`, `app.api`, `app.modules` (since Block 2.2) must not import `alembic` or `app.infrastructure.database.migrations` | Negative: direct, external (`alembic`) and indirect imports through a temporary module were rejected | `migrations/` (the migration composition root) is not a package and is not analysed |
| No circular dependencies ([Architecture §4.3](ARCHITECTURE.md#43-dependency-rules)) | **Automated (backend):** Import Linter `acyclic_siblings` contract `no-package-cycles` | Sibling packages and modules under `app`, at every depth | Negative: a two-module cycle and a cycle between existing database modules were rejected | **Frontend: not enforced.** Core ESLint cannot detect cycles; a tool (dependency-cruiser, Candidate) is a separate decision |
| Shared infrastructure never imports domain modules; module layers, independence and public interfaces ([Architecture §4.1–4.4](ARCHITECTURE.md#43-dependency-rules)) | **Automated (Block 2.2):** shared infrastructure and configuration below `app.modules` in the `process-layers` contract; the identity module's public interface checked by a unit test. Since Block 3.6 the contracts between modules are those in the Conversations row below | `app.modules.identity`, `app.modules.conversations` | Negative (Block 2.2, temporary probes, removed): a module importing `app.main_api`, `app.api` or `alembic`, and `app.api`, `app.infrastructure` or `app.config` importing a module, each broke a contract | Contracts for further modules are added when those modules exist; no empty packages are created for the contracts |
| `shared` must not import `app` or `features` ([Architecture §5.2](ARCHITECTURE.md#52-dependency-rules-approved)) | **Automated:** ESLint `@typescript-eslint/no-restricted-imports` patterns | `src/shared/**`, including type-only imports and re-exports | Negative: `@/app/…`, `../../app/…`, `export … from "@/app/…"`, a type-only `@/features/…` import, and `@/app/…` from `shared/api` were rejected | Specifier matching, not resolved paths. Dynamic `import()` is not covered |
| API layer only through its public interface `@/shared/api` ([Architecture §5.4](ARCHITECTURE.md#54-api-contract-integration)) | **Automated:** ESLint patterns | All of `src` | Negative: `@/shared/api/client`, `../shared/api/client` and `../api/client` were rejected; `@/shared/api` passes | Same as above. Shared UI and utilities keep their per-file public modules (`@/shared/ui/button`); no barrels were added |
| Generated contract only through `@aiel/api-contract`, as types only ([Architecture §5.4](ARCHITECTURE.md#54-api-contract-integration)) | **Automated:** ESLint `paths` (`allowTypeImports`) and patterns; the package `exports` and `verbatimModuleSyntax` also reject these imports at compile time | All of `src` | Negative: `@aiel/api-contract/src/schema`, a relative path into `packages/api-contract` and a value import were rejected; `import type` passes | — |
| Network access only through `shared/api` ([Engineering Standards §2.2](#22-architecture-and-imports)) | **Automated:** ESLint `no-restricted-globals` (`fetch`, `XMLHttpRequest`, `EventSource`, `WebSocket`), `no-restricted-properties` (`window`, `globalThis`, `self` `.fetch`), `openapi-fetch` import restricted | All of `src` except `src/shared/api/**` | Negative: `fetch`, `window.fetch`, `EventSource` and `openapi-fetch` outside `shared/api` were rejected; the same uses inside `shared/api` pass | Other network APIs (for example `navigator.sendBeacon`) and third-party HTTP libraries are not listed |
| `features` must not import `app`; cross-feature access only through a feature's `index.ts`; feature-to-feature imports minimal | **Automated** (Task 3.9.1): the local rule `feature-boundaries` (`apps/web/src/lint/featureBoundaries.ts`), path-aware and independent of directory depth, for every `src/features/<name>` | `src/**` (`features/auth`; future features without configuration) | Persistent tests `src/lint/featureBoundaries.test.ts` (72 cases, in the frontend Vitest profile): valid and prohibited imports, deep nesting, normalized relative paths, a future feature, static and type imports, re-exports, literal dynamic imports | They are path-aware but not a module resolver: extensions and index files are matched by name, and symbolic links and other aliases are not followed. Not covered: non-literal dynamic imports, `require`, module-name strings such as `vi.mock("…")` and `eslint-disable` comments; cycles are not detected (dependency-cruiser remains a candidate). Minimising feature-to-feature imports stays a **code-review** rule |
| Identity persistence and provisioning are private to the identity module (Task 2.3.2; [Architecture §4.4](ARCHITECTURE.md#44-public-module-interfaces-and-ownership)) | **Automated:** Import Linter `forbidden` contract `identity-internals-private` (direct imports; indirect imports through the public interface are allowed) | `app.main_api`, `app.openapi_export`, `app.api` must not import `app.modules.identity.infrastructure` or `app.modules.identity.provisioning` | Negative (temporary probes, removed): `app.api` importing `provisioning` (also rejected by `process-layers`) and `app.main_api` importing the ORM model were rejected | Rules between domain modules follow with the second module; `migrations/env.py` imports the model package by design and is not analysed |
| LLM infrastructure is independent of domain modules, the HTTP edge and the database (Block 3.2; [ADR-0009](adr/0009-llm-execution-budget-reservation-and-streaming.md) D1) | **Automated:** Import Linter `forbidden` contract `llm-infrastructure-independent` | `app.infrastructure.llm` must not import `app.modules`, `app.api`, `app.infrastructure.database` or `sqlalchemy` | Negative (temporary probe, removed): `import sqlalchemy` in `app/infrastructure/llm/catalog.py` broke the contract | Provider SDKs are allowed from Blocks 3.3–3.4; the contract does not limit network access at run time |
| Provider SDKs only in provider adapters (Block 3.3; [ADR-0003](adr/0003-llm-gateway-native-sdks-first.md), [ADR-0009](adr/0009-llm-execution-budget-reservation-and-streaming.md) D1) | **Automated:** Import Linter `forbidden` contract `provider-sdks-in-adapters` | The composition roots, `app.api`, `app.modules`, `app.config`, the database and telemetry infrastructure, and the LLM registry, catalog, contract and gateway modules, and from Block 3.7 the eligibility and router modules, must not import `openai`, `anthropic` or `httpx2` (the adapters and, from Block 3.4, `provider_common` may) | Unit tests exercise the adapter only through the real SDK against `httpx2.MockTransport` | New adapter modules are allowed by omission; a new LLM module must be added to the source list |
| Each provider adapter uses only its own SDK (Block 3.4; [ADR-0003](adr/0003-llm-gateway-native-sdks-first.md)) | **Automated:** Import Linter `forbidden` contracts `provider-adapters-independent` and `anthropic-adapter-without-openai` | The OpenAI adapter and `provider_common` must not import `anthropic` or the Anthropic adapter; the Anthropic adapter and `provider_common` must not import `openai` or the OpenAI adapter | Unit tests exercise each adapter only through its real SDK against `httpx2.MockTransport` | `provider_common` may import `httpx2` only |
| Conversations uses Identity and the LLM infrastructure only through public interfaces; Identity never depends on Conversations (Block 3.6; [ADR-0009](adr/0009-llm-execution-budget-reservation-and-streaming.md) D1) | **Automated:** Import Linter `forbidden` contracts `conversations-internals-private`, `identity-without-conversations`, `identity-internals-private` (now including `app.modules.conversations` as a source and `identity.budgets` as private), `provider-sdks-in-adapters` | `app.modules.conversations` imports `app.modules.identity` and LLM submodules (`accounting`, `contracts`, `gateway`, `registry`), never identity internals or a provider adapter; Identity, the API and the composition roots never import Conversations persistence | PostgreSQL integration tests exercise the executor only through `app.modules.conversations` | The Conversations module currently contains attempts and execution only (runs and SSE in Block 3.8) |
| Each module owns its tables; no cross-module database access; transactions owned by use cases ([Architecture §4.4–4.7](ARCHITECTURE.md#47-transaction-ownership)) | **Code review** (and database roles for runtime vs migration privileges) | — | — | Not expressible as import rules |

### 7.5 Security and dependency checks

Task 1.6.3. Run locally from the repository root, and in CI by the `Security` job ([§7.6](#76-continuous-integration)). Each command exits **0** clean, **1** findings and **2** failed or incomplete check. Exit 2 is never treated as clean, and missing results are never read as "no findings".

| Check | Command | Tool and version | Scope | Data source and network |
|---|---|---|---|---|
| Secrets in Git history | `scripts/secret-scan.sh history` | Gitleaks **8.30.1** (exact version required; Homebrew `brew install gitleaks` locally, the matching release binary in CI) | Every commit reachable from any ref (`--log-opts=--all`), branches included | Built-in Gitleaks rules; local only, nothing uploaded |
| Secrets in current files | `scripts/secret-scan.sh worktree` | Gitleaks 8.30.1 (`gitleaks dir`) | Files Git would see now: tracked, including uncommitted changes, and untracked files that are not ignored. They are copied to a private temporary directory and scanned. Ignored paths are out of scope by design: `.local/`, `.env` files, `node_modules`, virtual environments and build output | Local only |
| Both | `scripts/secret-scan.sh` | — | `history` then `worktree` | — |
| Python dependencies | `scripts/python-dependency-audit.sh` | pip-audit **2.10.1** (locked development dependency of `apps/api`) | Exactly `apps/api/uv.lock`: `uv export --locked --all-groups` lists every resolved package with hashes, runtime and development, transitive included. pip-audit audits that list without resolving or installing (`--require-hashes --disable-pip --strict`), with a fresh cache per run. Packages whose markers exclude the platform running the audit (currently `colorama` and `tzdata`, Windows only) are reported as not applicable, not audited | PyPI JSON API (Python Packaging Advisory Database, also in OSV); needs `pypi.org` |
| JavaScript dependencies | `scripts/javascript-dependency-audit.sh` | `corepack pnpm audit` (pnpm 10.34.9) | The whole workspace lock file `pnpm-lock.yaml`: root, `apps/web` and `packages/api-contract`, production and development, transitive included | npm registry bulk advisory endpoint (GitHub Advisory Database); needs the registry |

**Output and redaction.**
- The secret scan prints rule, file, line and commit only. Gitleaks runs with `--redact`, and its JSON reports are deleted on exit.
- The audits print advisory identifiers, affected versions, fixed versions and dependency paths.
- No check uploads repository content; only package names and versions are sent to the advisory services.

**Severity threshold.** Every advisory of any severity fails an audit (pnpm `--audit-level low`; pip-audit has no levels). A lower bar would let advisories pass unnoticed, and the dependency graph is small enough to review each one.

**Failure policy.**

| Event | Required behavior |
|---|---|
| Secret detected | Stop. Report the location (file, line, commit) without the value, and never paste the value into issues, logs or commits. Treat a real credential as compromised: the developer decides on rotation and on any history rewrite. Neither is ever done without approval |
| Vulnerability reported | Assess reachability and impact ([Security §10](SECURITY.md#10-security-lifecycle)). Prefer a compatible upgrade within the current version range. A breaking upgrade, override or accepted risk needs the developer's approval |
| Audit service unreachable, report unreadable, packages skipped or missing (exit 2) | The check has failed, not passed. Retry, or investigate the tool or network. Never use `--ignore-registry-errors` or skip the check |
| False positive | Narrowest suppression only: an inline `gitleaks:allow` on the reviewed line for current files, or one exact fingerprint in `.gitleaksignore` (commit, file, rule, line) for history, each with a reason and the date. Never path, rule, directory or whole-advisory exclusions |
| Temporary security exception | Through [§7.3](#73-exception-process): narrowly scoped (one advisory and package, or one finding), justified, developer-approved, with an expiry, and recorded in [Security §9](SECURITY.md#9-residual-risks-and-security-exceptions). pnpm `--ignore <CVE>` or pip-audit `--ignore-vuln <ID>` only for such an exception. No permanent or blanket suppression |

Ruff's flake8-bandit rules (`S`) stay enabled for all Python code; the only exemptions are the narrow, documented ones (`S101` in tests; individual `noqa` with a reason).

**Repository settings.** Confirmed by the repository owner (manual review, 2026-12-08): dependency graph, Dependabot alerts, Dependabot security updates, malware alerts, secret scanning (Secret Protection) and push protection are enabled; version updates come from `.github/dependabot.yml`. A confirmed setting is not proof of execution. Dependabot runs were observed on 2026-12-08: the uv dependency-graph update succeeded and the version-update jobs failed. The `github-actions` failure was `dependency_file_not_found` (no workflow yet); the `uv` and `npm` causes are unknown. A successful version-update run is a non-blocking follow-up. Repository rules: [§7.6](#76-continuous-integration).

### 7.6 Continuous integration

Task 1.6.4. Workflow `.github/workflows/ci.yml` (name `CI`). It runs the repository's own commands; the workflow only prepares the environment. Three separate states apply:
- **implemented:** the workflow is committed;
- **executed:** a run has completed with every job passing (recorded in [Project Status](PROJECT_STATUS.md#task-164--github-actions-ci));
- **enforced before merge:** the checks are required by repository rules. **Not enabled, by decision** (Task 1.6.5; see the development workflow below).

**Triggers:** pushes to `main`, pull requests targeting `main`, and manual `workflow_dispatch`. No path filters: every run executes every job. No `pull_request_target`, no secrets, no deployment and no AI provider keys.

**Jobs** (in parallel on `ubuntu-24.04`, each with a timeout):

| Job | Timeout | Responsibility | Commands |
|---|---|---|---|
| Backend quality | 15 min | Backend unit gates, without a database | `uv lock --check`, `uv sync --locked`, Ruff check and format, mypy, `pytest` (unit), `lint-imports` |
| Frontend quality and API contract | 15 min | Web gates and contract drift (needs Node.js and uv) | `pnpm install --frozen-lockfile`, `uv sync --locked`, lint (with architecture rules), `format:check`, typecheck, Vitest, build, `contract:check` (never regenerates or commits), contract package typecheck |
| PostgreSQL integration | 20 min | Integration suite on the disposable Compose project | `scripts/api-integration-tests.sh`. Then a failure-path control (a run that selects no test must fail and still remove its project), then a check that no disposable container remains |
| Browser E2E | 20 min | Playwright smoke tests against the production build | `playwright install --with-deps chromium` (the locked Playwright version), `test:e2e` |
| Security | 15 min | Secret scan and both dependency audits | Gitleaks 8.30.1 from the official release, checked against the pinned SHA-256 `551f6fc8…eb6a5` (equal in the release checksums file, GitHub's asset digest and a local download), then `scripts/secret-scan.sh`, `scripts/python-dependency-audit.sh`, `scripts/javascript-dependency-audit.sh` |

**Versions.**
- Node.js **24.23.0** (`actions/setup-node`); pnpm 10.34.9 through Corepack and the pinned `packageManager` hash.
- uv **0.13.12** (`astral-sh/setup-uv`); Python **3.13.18**, uv-managed.
- Gitleaks **8.30.1**.

Actions are pinned to full commit SHAs, each with its release as a comment. Each SHA was resolved from the action's own release tag on 2026-12-08:

| Action | Release | Commit |
|---|---|---|
| `actions/checkout` | v7.0.1 | `3d3c42e5…` |
| `actions/setup-node` | v7.2.0 | `8fccf151…` |
| `astral-sh/setup-uv` | v10.4.2 | `36300bab…` |
| `actions/cache` | v6.1.0 | `55cc8345…` |
| `actions/upload-artifact` | v7.0.2 | `cf430e03…` |

Inputs were checked against each pinned `action.yml`, and the workflow against actionlint 1.7.12.

**Security of the workflow.**
- The token is `contents: read` for every job, and checkout does not persist credentials.
- Concurrency groups by pull request or ref. A newer push to the same pull request cancels its older run; runs on `main` are never cancelled.
- No job uses `continue-on-error`. In the security job the audits still run after a failed secret scan (`if: !cancelled()`), so one run reports all findings, and the job fails if any step failed.
- Exit codes keep their meaning: 0 clean, 1 findings, 2 failed or incomplete; any non-zero exit fails the job.

**Caches.** Downloads only, never credentials, databases, test state or private data:
- the uv cache through `setup-uv`, keyed by `apps/api/uv.lock`;
- the pnpm store through `actions/cache`, keyed by runner OS, Node.js version and `pnpm-lock.yaml`.

Installation still runs with `--locked` and `--frozen-lockfile`, so a cache hit never skips lock verification. Playwright browsers are not cached; they are installed per run.

**Git refs in CI.** The security job checks out the full history (`fetch-depth: 0`). The history scan covers the refs that clone has: `main`, its tags, and for a pull request its merge ref. The local `bench/*` branches exist only in the developer's clone; they are covered by local `scripts/secret-scan.sh` runs, not by CI.

**Result annotations and artifacts.**
- Key steps publish their summary line as a workflow annotation: test counts, contract result, scan and audit totals; never secrets, which the scripts redact.
- On an E2E failure, Playwright screenshots, traces and the HTML report are uploaded as `playwright-diagnostics` (7 days). Nothing else is uploaded.

**Limitations.**
- Installing Chromium and its system libraries depends on the runner's package mirrors: 18 s to 514 s in the first runs, against 6–8 s for the tests.
- Job logs need authentication. The annotations are the public record of results.
- Network-dependent checks (audits, package and browser downloads) fail the run when a service is unavailable. That is intended: a failed check is never treated as clean.
- macOS is verified locally, Linux in CI. Other platforms are not verified.

**Development workflow and repository rules (decided in Task 1.6.5, 2026-12-08).** Development continues directly on `main`, which deviates from the original plan to require pull requests and status checks. Three layers are distinct:

| Layer | State |
|---|---|
| Mandatory local quality gates | Required before every commit and push: the applicable commands in §6.1, §7.4 and §7.5 (Definition of Done, §8 items 2–4) |
| Automated CI after a push to `main` (and on pull requests) | Runs every job of `ci.yml` on every push. A failed run stops further implementation until the failure is resolved and a new run passes |
| GitHub-enforced pre-merge status checks and mandatory pull requests | **Not enabled.** A pull-request workflow with required checks (`Backend quality`, `Frontend quality and API contract`, `PostgreSQL integration`, `Browser E2E`, `Security`) is deferred to a separate decision |

GitHub configuration, created and verified manually by the repository owner: ruleset **Main Branch Protection** (ID 29048409; active; target: the default branch `main`; empty bypass list; rules: restrict deletions, require linear history, block force pushes; all other rules disabled). It prevents deleting `main`, merge commits and force pushes. It does not require CI to pass before a change reaches `main`; CI verifies each push afterwards.

## 8. Definition of Done and Git workflow

A block is done when all of the following are true:

1. **Acceptance criteria** of the block are met.
2. **Verification was actually executed**, and the real results (including failures and skipped checks) are reported.
3. **Relevant tests** — including negative security tests for new endpoints, data access or tools — exist and pass.
4. **Architecture and security compliance:** boundary checks pass; new trust-boundary changes are reflected in [Security](SECURITY.md); no unrecorded exceptions.
5. **Documentation updated:** affected canonical documents, ADRs and [Project Status](PROJECT_STATUS.md) (including actual effort when measured).
   - **Architecture knowledge check (since Block 3.6; extended 2026-12-16):** every material architecture decision the block introduces or changes is recorded in its ADR, or in the owning section of [Architecture](ARCHITECTURE.md). Other canonical documents link to the record rather than repeat it.
     - **Contents:** problem, decision, rationale, guarantees, limitations, alternatives and trade-offs, verification evidence (tests, mutation checks or a recorded observation) and implementation references (paths or symbols).
     - **Proportionality:** a short entry may combine these points. A field without content is omitted, not filled, and minor mechanisms need no separate heading.
   - **Closure checks (K1–K4, part of the same check; no separate report):**
     - **K1 — impact sweep:** for each material decision introduced or changed, align or annotate every document that restates it. The [Decision Index](adr/DECISION_INDEX.md) lists the dependents. An accepted ADR whose statements are replaced is marked "superseded in part" ([ADR conventions](adr/README.md#conventions)).
     - **K2 — late decisions:** a fix or mechanism added after the main review that is material gets an ADR or Architecture record, not only a Project Status entry.
     - **K3 — forward references:** a manual search of the canonical documents for `not yet`, `deferred`, `proposed`, `before Stage`, `follows in Block` and the closed block or stage number. Each hit is fixed or confirmed.
     - **K4 — bookkeeping:** update the Project Status checkpoint and stage-progress rows (commit and CI run only once they exist), the touched documents' metadata, and the Decision Index rows.
   - **Material decisions** are those that affect consistency, concurrency, transactions, money, security boundaries, external side effects or module ownership.
   - **Closure:** the closure report confirms the check, or names the decisions still missing a record. Minor implementation choices need no entry.
6. **Reviewed** by the developer; AI-assisted review, if used, is advisory.
7. **Focused commit and push** for the block, per the approved per-block Git workflow ([Implementation Roadmap §9](IMPLEMENTATION_ROADMAP.md#9-block-execution-protocol)).
8. **Git synchronization verified** (clean working tree, local/remote divergence 0/0) and recorded as the new checkpoint.
9. **CI passed** for the pushed commit ([§7.6](#76-continuous-integration)). A failed run stops further implementation until it is resolved (since Task 1.6.5).

Commit messages use a conventional prefix (`feat`, `fix`, `docs`, `chore`, `test`, `refactor`) and describe one concern. Private data, secrets and local artifacts are never committed.

### 8.1 Terminal and session isolation

Permanent operational policy (adopted after TB-003, 2026-12-03). It keeps the main checkout on `main` and keeps the primary Claude Code session out of measured benchmark work.

| Role | Lifetime | Location and purpose |
|---|---|---|
| **Terminal A** — primary shell | Permanent | Main repository on branch `main`: integration, Git operations, benchmark preparation, evidence collection and post-processing |
| **Main Claude Code** — primary session | Permanent | Main repository on branch `main`: implementation and documentation outside measured runs |
| **Terminal B** — benchmark Claude Code session | Temporary | The benchmark worktree only: the isolated measured session |
| **Terminal C** — benchmark monitor | Temporary | The run monitor (`run_monitor.py`) |
| **Terminal D** — benchmark shell | Temporary, optional | Ad hoc commands in the benchmark worktree, for example inspecting its Docker resources |

Rules:

- Terminal A and Main Claude Code are never switched to a benchmark worktree or to another branch.
- From Terminal A, worktree operations use `git -C "$W"` or a scoped subshell such as `(cd "$W/apps/api" && uv run --locked pytest)`, never a persistent directory change.
- Every command handed over for execution names the terminal it is meant for.
- Main Claude Code does not participate in measured benchmark implementation: it does not run, prompt, edit or correct the measured session's work. It may prepare definitions and tooling before a run and document results after it.
- Temporary terminals (B, C and D) are closed after the benchmark run and evidence collection are complete.
- Shells that start benchmark sessions or the monitor do not inherit a Claude Code session environment ([benchmark run tooling](benchmarks/tools/README.md)).
