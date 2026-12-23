# AI Engineering Lab

An AI Knowledge & Research Assistant built as an applied AI engineering portfolio project: grounded question answering over private engineering documents with verifiable citations, bounded agentic research, measured evaluations and AI security by design.

> **Status:** Stages 0, 1 and 2 are complete; Stage 3 — LLM Engineering is technically complete (Blocks 3.1–3.10; the M1 acceptance criteria were verified on 2026-12-23, pending Architect acceptance). Stage 1 — Application Foundation delivered:
> - **backend** (`apps/api`): FastAPI application factory, typed and validated settings, an unauthenticated `GET /health` availability endpoint, the asynchronous database engine and sessions, the Alembic migration foundation (empty baseline revision) and least-privilege runtime and migration roles;
> - **local PostgreSQL 18 + pgvector stack** (`infra/`);
> - **frontend** (`apps/web`): React, TypeScript and Vite, React Router, and the accessible application shell with four primary destinations (Workspace functional, the others visibly unavailable) and loading, empty and error states;
> - **contract and client:** a generated OpenAPI → TypeScript contract with a drift check, and a typed API client;
> - **verification:** architecture enforcement, unit, PostgreSQL integration and browser tests (including a real browser-to-API test), secret scanning and dependency audits, all running in GitHub Actions.
>
> Stage 2 — Identity & Access is complete: Auth0 sign-in in the frontend (verified against the hosted development tenant), access-token validation, the `users` table, private principals and the first authenticated endpoint, `GET /api/v1/me`; a separate, anonymous public demo session; persistent quota enforcement with issuance limits; insert-only security audit records; and isolation tests of these mechanisms. Nothing is deployed, and completing Stage 2 is not a production deployment approval. No business features exist yet; the capabilities below are planned. Current progress: [Project Status](docs/PROJECT_STATUS.md).
>
> Stage 3 so far is the LLM backend and a first user-facing, LLM-only chat:
> - a Model Registry with dated pricing;
> - an LLM Gateway with OpenAI and Anthropic adapters;
> - token and cost accounting;
> - an atomic budget ledger;
> - paid execution of single chat attempts with claim, settlement, conservative retry and recovery;
> - a controlled live inference verification, after which three models are execution-enabled;
> - the Model Router (Block 3.7), persisted conversations and chat runs with SSE streaming, cancellation and recovery (Block 3.8);
> - the Workspace chat in the browser (Block 3.9, completed 2026-12-23): conversations, model and routing selection from the registry's catalog, streamed answers shown as safe Markdown, a stop action, recovery of interrupted runs, and the measured token usage and run time of an answer.
>
> No model is approved for private data, so only the public demo session can run chats today. There is no document or retrieval feature yet: the chat is LLM-only.

## Planned capabilities

- **Workspace** — chat over document collections in LLM-only and RAG modes, with streamed answers, validated citations and a source inspector.
- **Documents** — secure upload (PDF, Markdown, TXT), versioning, durable ingestion and indexing.
- **Agent Research** — bounded, read-only research runs with an observable tool trace; a single-agent workflow compared against a multi-agent variant.
- **Evaluations** — reproducible retrieval, answer, citation and groundedness measurements, provider comparisons and security experiments.
- **Model selection and routing** — a provider-independent model registry, manual model selection and policy-bounded automatic routing with token and cost accounting, compared across models by measured quality, latency and cost.
- **Access** — an authenticated private workspace and an isolated, bounded public demo on sanitized or synthetic data.

## Engineering tracks

| Track | Focus |
|---|---|
| **A — AI & LLM Systems Engineering** | LLM integration, embeddings, hybrid retrieval, RAG, agents, MCP, evaluations, security and deployment |
| **B — AI Coding Automation & Agentic Engineering** | Measured Claude Code automation: a minimal baseline first, then incremental, evidence-based optimizations |

## Planned architecture and stack

- **Architecture:** domain-oriented modular monolith; separate API and worker processes from one Python codebase; generated OpenAPI → TypeScript contracts; SSE streaming.
- **Frontend:** React, TypeScript, Vite, Tailwind, shadcn/ui, TanStack Query.
- **Backend:** Python, FastAPI, Pydantic, SQLAlchemy, Alembic.
- **Data:** PostgreSQL with pgvector and full-text search; object storage for original files.
- **AI:** provider-isolating LLM Gateway with native OpenAI and Anthropic SDKs first; LangChain/LangGraph after the native baseline; MCP.
- **Tooling:** `corepack pnpm` for JavaScript, `uv` for Python, Docker Compose locally, GitHub Actions for CI.

Details and decision status: [Architecture](docs/ARCHITECTURE.md) · [Tech Stack](docs/TECH_STACK.md) · [ADRs](docs/adr/README.md).

## Documentation

| Document | Purpose |
|---|---|
| [Project Brief](docs/PROJECT_BRIEF.md) | Requirements, scope and completion criteria |
| [Project Status](docs/PROJECT_STATUS.md) | Verified progress and next steps |
| [Implementation Roadmap](docs/IMPLEMENTATION_ROADMAP.md) | Stages, milestones and effort planning |
| [Learning Roadmap](docs/LEARNING_ROADMAP.md) | Learning objectives and depth |
| [Architecture](docs/ARCHITECTURE.md) · [ADRs](docs/adr/README.md) · [Decision Index](docs/adr/DECISION_INDEX.md) | System design, decision records and an index of where each decision is recorded |
| [Tech Stack](docs/TECH_STACK.md) | Technologies, rationale and status |
| [Engineering Standards](docs/ENGINEERING_STANDARDS.md) | Coding, testing, quality gates, Definition of Done |
| [Security](docs/SECURITY.md) | Threat model and planned controls |
| [Benchmarks](docs/benchmarks/README.md) | Track B baseline and benchmark protocol |

## Local backend development

Run from `apps/api` with [uv](https://docs.astral.sh/uv/). Configuration is described in [`apps/api/.env.example`](apps/api/.env.example) (copy it to the git-ignored `apps/api/.env`); the local database stack in [`infra/README.md`](infra/README.md).

| Purpose | Command |
|---|---|
| Install the locked environment | `uv sync --locked` |
| Quality gates | `uv lock --check`, `uv run --locked ruff check`, `uv run --locked ruff format --check`, `uv run --locked mypy`, `uv run --locked pytest`, `uv run --locked lint-imports` (architecture contracts), and `git diff --check` from the repository root |
| Serve the API | `uv run --locked uvicorn --factory app.main_api:create_app` |
| Integration tests (disposable PostgreSQL in Docker, removed afterwards) | `scripts/api-integration-tests.sh` from the repository root |
| Apply database migrations | `uv run --locked alembic upgrade head` (other commands: [Engineering Standards §3.9](docs/ENGINEERING_STANDARDS.md#39-migrations-and-schema-evolution)) |

- **Startup requires `AIEL_DATABASE_URL`** (format `postgresql+psycopg://user:password@host:port/database`, with explicit user name and port). The database itself does not need to be reachable: connections are opened on first use, and `GET /health` never touches the database. Building the application or its OpenAPI document does not need the setting.
- **Startup also requires `AIEL_AUTH_ISSUER`, `AIEL_AUTH_AUDIENCE` and `AIEL_AUTH_CLIENT_ID`** (public values of the Auth0 development tenant, API and SPA; [ADR-0008](docs/adr/0008-auth0-managed-identity-provider.md)). The identity provider is contacted only when an authenticated request arrives, so startup and `GET /health` never depend on it; tests use synthetic keys and never the hosted tenant.
- **Migrations require `AIEL_MIGRATION_DATABASE_URL`** (same format) for every command that connects to the database; they never use `AIEL_DATABASE_URL`, and the API never runs them. Both URLs are loaded and validated by the shared settings in every process, so a malformed migration URL also stops API startup; each process connects only with its own URL. `alembic.ini` contains no credentials.
- **After pulling new revisions, apply them** (`uv run --locked alembic upgrade head`) before using features that need the tables; the first application table is the identity module's `users` (Task 2.3.1).
- **Database roles:** the local stack provisions `aiel_app` (runtime: data access only) and `aiel_migrator` (owns the `aiel` schema, runs migrations); use them in `AIEL_DATABASE_URL` and `AIEL_MIGRATION_DATABASE_URL`, never the bootstrap superuser. Existing volumes need one explicit provisioning step: [`infra/README.md`](infra/README.md#roles-and-privileges).
- **Unit tests** (`uv run --locked pytest`) need no database; the default run covers `tests/unit` only.
- **Integration tests** run against a disposable PostgreSQL only, never against a development database: `scripts/api-integration-tests.sh` creates a uniquely named Compose project with the test-only override `infra/compose.test.yaml` (disposable label, test-only role `aiel_test_admin`, synthetic per-run passwords), runs `uv run --locked pytest tests/integration` and always removes the project. No superuser credential is used. A mandatory guard refuses any target that is not the configured disposable container, also for a direct `pytest` run. Details: [`apps/api/tests/integration/conftest.py`](apps/api/tests/integration/conftest.py) and [Engineering Standards §6.1](docs/ENGINEERING_STANDARDS.md#61-test-types).

## Continuous integration

GitHub Actions (`.github/workflows/ci.yml`) runs every gate on every push to `main`, every pull request to `main` and on manual dispatch, in five jobs:
- backend quality;
- frontend quality and API contract;
- PostgreSQL integration;
- browser E2E;
- security.

Results: [Actions](https://github.com/AndriiKasian/ai-engineering-lab/actions/workflows/ci.yml). Development happens directly on `main`. Run the local quality gates before every push; CI verifies each push afterwards, and a failed run is fixed before further work. Pull requests and required status checks are not enforced (a separate, deferred decision). Details: [Engineering Standards §7.6](docs/ENGINEERING_STANDARDS.md#76-continuous-integration).

## Security checks

From the repository root (details, scope and failure policy: [Engineering Standards §7.5](docs/ENGINEERING_STANDARDS.md#75-security-and-dependency-checks)). Each command exits 0 clean, 1 findings, 2 failed check:

| Purpose | Command |
|---|---|
| Secret scan of the Git history and the current files (Gitleaks 8.30.1) | `scripts/secret-scan.sh` |
| Python dependency audit of `apps/api/uv.lock` (pip-audit) | `scripts/python-dependency-audit.sh` |
| JavaScript dependency audit of `pnpm-lock.yaml` (pnpm audit) | `scripts/javascript-dependency-audit.sh` |

## API contract

The generated contract package `packages/api-contract` (`@aiel/api-contract`) holds the committed OpenAPI document (`openapi.json`) and the TypeScript types generated from it (`src/schema.ts`). Never edit them by hand. Run from the repository root under Node.js 24, after `corepack pnpm install --frozen-lockfile` and `uv sync --locked` in `apps/api`:

| Purpose | Command |
|---|---|
| Regenerate both artifacts after an API change | `corepack pnpm run contract:generate` |
| Check for drift (0 in sync, 1 drift, 2 error) | `corepack pnpm run contract:check` |
| Type-check the package and its type test | `corepack pnpm --filter @aiel/api-contract --fail-if-no-match run typecheck` |

The frontend's typed client lives in `apps/web/src/shared/api` (`createApiClient`). It checks types at compile time only; response bodies are not validated at runtime, and HTTP statuses the contract does not declare can still occur.

Local integration check (Node.js 24, prepared environments as above):

| Step | Command |
|---|---|
| 1. Start the API (`apps/api`; `AIEL_DATABASE_URL` and the `AIEL_AUTH_*` settings set, neither the database nor Auth0 need be reachable for `/health`) | `uv run --locked uvicorn --factory app.main_api:create_app` |
| 2. Start the frontend dev server (`apps/web`; `apps/web/.env.local` created from `.env.example`) | `corepack pnpm run dev` |
| 3. Call the API through the dev proxy | `curl http://localhost:5173/health` → `{"status":"ok"}` |

The frontend requires `VITE_AUTH0_DOMAIN`, `VITE_AUTH0_CLIENT_ID` and `VITE_AUTH0_AUDIENCE` in the git-ignored `apps/web/.env.local` (template: `apps/web/.env.example`; public values matching the backend's `AIEL_AUTH_*` settings); without them it shows a configuration error. Use `http://localhost:5173` for local authentication. The dev server proxies only `/health` and `/api/v1/*`, unchanged, to `http://127.0.0.1:8000`. The production build contains no proxy: production hosting must route `/health` and `/api/v1/*` to the API on the application's origin (Stage 10).

Details: [Engineering Standards §4.4](docs/ENGINEERING_STANDARDS.md#44-contracts) · [Architecture §5.4](docs/ARCHITECTURE.md#54-api-contract-integration).

## Frontend tests

From `apps/web` under Node.js 24: `corepack pnpm run test` (Vitest component tests) and `corepack pnpm run test:e2e` (Playwright browser smoke tests against the production build, the authentication flows against a test-owned simulation of the synthetic Auth0 tenant, plus the browser-to-API test against a test-owned FastAPI on port 8000; install Chromium once with `corepack pnpm exec playwright install chromium`, and prepare `apps/api` with `uv sync --locked`). Commands, requirements and diagnostics: [Engineering Standards §6.1](docs/ENGINEERING_STANDARDS.md#61-test-types).

## Development approach

- Incremental delivery in small, reviewed blocks, each ending with actual verification and a focused commit.
- Baselines first; optimizations are kept only when measurements justify them.
- Deterministic quality gates, architecture-boundary checks and negative security tests.
- Honest reporting: no fabricated metrics, benchmark results or implementation claims.
- AI-assisted development with the developer accountable for decisions and verification.

## License

[MIT](LICENSE)
