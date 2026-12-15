# AI Engineering Lab — Tech Stack

| Field | Value |
|---|---|
| Purpose | Canonical source for technology selection, responsibilities, rationale, alternatives and decision status |
| Status | Approved (Stage 0, Block 0.2); runtime and package-manager rows approved in Stage 1, Block 1.1; backend dependency notes approved in Task 1.2.1; implementation state verified in Task 1.2.4; local PostgreSQL + pgvector recorded in Task 1.3.2; SQLAlchemy and psycopg locked and verified in Task 1.3.3; model registry and routing scope and ADR-0006 recorded (2026-12-05); frontend toolchain versions approved in Task 1.4.1; React Router version and Data Mode approved in Task 1.4.2; UI conventions (design tokens, fonts) recorded with the UI Design Specification (2026-12-07); UI toolchain installed and accepted in Task 1.4.3 prerequisites; application shell verified in Tasks 1.4.3 and 1.4.4 (2026-12-08); OpenAPI export verified in Task 1.5.1 (2026-12-08); `openapi-typescript` 7.13.0 installed and the generated contract package verified in Task 1.5.2 (TB-005, 2026-12-08); `openapi-fetch` 0.17.0 installed and the typed API client verified in Task 1.5.3 (2026-12-08); Import Linter adopted and frontend boundary rules added to ESLint in Task 1.6.1 (2026-12-08); Playwright installed for browser smoke tests in Task 1.6.2 (2026-12-08); Gitleaks, pip-audit, pnpm audit and Dependabot established in Task 1.6.3 (2026-12-08); Auth0 and the authentication libraries approved in Block 2.1 ([ADR-0008](adr/0008-auth0-managed-identity-provider.md), 2026-12-09); PyJWT, cryptography and runtime httpx installed in Block 2.2 (2026-12-09); `@auth0/auth0-react` installed in Task 2.4.1 (2026-12-10) |
| Version | 1.27 |
| Last updated | 2026-12-15 |
| Baseline | [Project Brief](PROJECT_BRIEF.md) (approved) and Project Brief v2.0 technology requirements |
| Related | [Architecture](ARCHITECTURE.md) · [Project Brief](PROJECT_BRIEF.md) · [Implementation Roadmap](IMPLEMENTATION_ROADMAP.md) · [Project Status](PROJECT_STATUS.md) |

**Implementation state:** Block 1.1 pinned the runtimes and package managers (Node.js, pnpm, uv, Python). Task 1.2.1 added the first backend dependencies to `apps/api` — FastAPI, Uvicorn, Pydantic and pydantic-settings, plus the development tools Ruff, mypy, pytest, pytest-asyncio and httpx — with exact versions in `apps/api/uv.lock`. The pnpm workspace declared no dependencies until Task 1.4.1. All other rows record selections, not installed versions. An installed version means installed and locked: verified functionality is limited to what has been tested (as of Block 1.2: the FastAPI application factory, typed pydantic-settings configuration with fail-fast validation, the `GET /health` endpoint and its response schema, OpenAPI generation, serving with Uvicorn in production and development configurations, and the quality-gate tools); behavior used by later features is verified when that feature is implemented. Task 1.3.2 added the local database infrastructure (`infra/compose.yaml`): PostgreSQL 18.7 with pgvector 0.8.7 from a digest-pinned image, verified locally only. Task 1.3.3 added SQLAlchemy 2.1.9 (asyncio extra, greenlet 3.5.6) and psycopg 3.3.9 (binary extra, psycopg-binary 3.3.9 bundling libpq 18) with the asynchronous engine, connection pool and session infrastructure, verified by unit tests and an integration suite against a disposable local PostgreSQL 18.7. Task 1.3.4 added Alembic 1.20.1 with the migration environment, the declarative base and shared metadata and an empty baseline revision, verified against the same disposable setup. Task 1.3.5 added no dependency; it provisions least-privilege runtime and migration roles in the local PostgreSQL. Not yet verified: ORM models, pgvector over the driver, production deployment. Task 1.4.1 added the frontend toolchain to `apps/web` (exact versions in `pnpm-lock.yaml`): React 19.3.1, TypeScript 6.0.3, Vite 8.4.1 with `@vitejs/plugin-react` 6.3.1, ESLint 10.16.0 with `typescript-eslint` 8.74.0, Prettier 3.10.2, Vitest 5.1.2 with React Testing Library 16.3.3 and jsdom 31.0.1. Verified: strict type checking, linting, formatting checks, smoke tests, production build and the development server's HTTP responses under Node 24.23.0. Task 1.4.2 added React Router 8.5.3 in Data Mode. Routing is verified in jsdom with memory-router and bootstrap tests, plus the production build and the development server's HTTP responses for client-side routes. Task 1.4.3 prerequisites added the UI toolchain: Tailwind CSS 4.3.5, `radix-ui` 1.8.3 with vendored shadcn/ui Button, Sheet and Tooltip, Lucide 1.88.0, Fontsource Inter and JetBrains Mono 5.3.1 and the class utilities. Verified: build output, the dev server, and Radix Sheet and Tooltip behavior in jsdom. Task 1.4.3 added no dependency: it implemented the design tokens and the application shell with these libraries, verified by 41 component and routing tests, the frozen TB-004 acceptance checks and a manual review in Chrome (layout at 390 and 1440 px through an iframe, keyboard, collapsed sidebar, contrast, shell error boundary). Not verified: libraries for later stages and cross-browser behavior beyond Chrome. Task 1.5.1 added no dependency: it exports FastAPI's generated OpenAPI 3.1 document deterministically (verified with Python 3.13.18, FastAPI 0.165.0 and Pydantic 2.14.4 on macOS ARM64); Task 1.5.2 (measured as TB-005, integrated with the drift detection of Task 1.5.4) added `openapi-typescript` **7.13.0** (exact) as a development dependency of the new workspace package `packages/api-contract` (`@aiel/api-contract`), with TypeScript `~6.0.3` as in `apps/web`. Verified: byte-reproducible generation from the exported document, strict type checking of the generated types and the package's type test, `contract:generate` and `contract:check` (including drift, missing-artifact and error exit codes) with network access denied, and a workspace consumer type check through `apps/web`'s compiler settings. Task 1.5.3 added `openapi-fetch` **0.17.0** (`^0.17.0`; one dependency, `openapi-typescript-helpers` 0.1.0; no peer dependencies) as a runtime dependency of `apps/web` for the typed client in `src/shared/api`. Verified: strict type checking with TypeScript 6.0.3 against the generated contract (valid paths and methods accepted, unknown paths and undefined methods rejected), request construction, success, HTTP-error, transport-failure and abort behaviour with a controlled `fetch` in jsdom, and the development proxy against the running API. It performs no runtime validation of response bodies. Compatibility evidence is recorded in [Project Status](PROJECT_STATUS.md#compatibility-findings).

## Decision status legend

| Status | Meaning |
|---|---|
| **Approved** | Approved baseline technology; replacing it requires explicit approval |
| **Candidate** | Preferred option, not final until verified or decided at implementation |
| **Optional** | Optional extension or "where useful / where justified" technology |
| **Pending verification** | Selection approved in principle; version, compatibility, pricing or capability must be verified at implementation |
| **Out of scope** | Deliberately not used |

General rules:

- Exact dependency versions, model IDs, prices and hosting capabilities are **not** recorded until verified at implementation.
- JavaScript package management uses **`corepack pnpm`** (for example `corepack pnpm install`); Python uses **`uv`** (for example `uv sync`, `uv run`).
- A technology is added only when a concrete use case exists.

## 1. Repository and package management

| Technology | Responsibility | Rationale | Status | Stage | Notes / alternatives |
|---|---|---|---|---|---|
| Git + GitHub | Version control, public portfolio, CI host | Public portfolio requirement | Approved | −1 | — |
| Monorepo (pnpm workspace + uv project) | Single repository for `apps/web`, `apps/api`, `packages/api-contract` and supporting folders | Shared contracts and docs; one CI | Approved | 1 | Structure in [Architecture §3](ARCHITECTURE.md#3-repository-architecture) |
| Corepack + pnpm | JavaScript package management and workspace | Reproducible, pinned package manager; `pnpm-lock.yaml` tracked | Approved | 1 | npm/yarn not used. Pinned to pnpm 10.34.9 with integrity hash via `packageManager` (Block 1.1); always invoked as `corepack pnpm`. A pnpm major upgrade is a separate decision |
| uv | Python environment, dependency and lockfile management | Fast, reproducible; `uv.lock` tracked | Approved | 1 | pip/poetry not used. uv-managed interpreters only (`python-preference = "only-managed"`); `required-version >=0.13.12` (Block 1.1). Build backend `uv_build` (`>=0.13.12,<0.14`) for the editable `apps/api` package (Task 1.2.1) |
| Nx, Turborepo | Monorepo build orchestration | Unnecessary for two apps and one generated package | Out of scope | — | — |

## 2. Frontend

| Technology | Responsibility | Rationale | Status | Stage | Notes / alternatives |
|---|---|---|---|---|---|
| Node.js 24 LTS line | JavaScript runtime for the workspace and frontend toolchain | Current LTS line; satisfies the Vite, `@vitejs/plugin-react` and Vitest engine requirements (registry metadata) | Approved | 1 | `.nvmrc` = `24`; `engines.node` = `>=24.0.0 <25` with `engine-strict=true` (Block 1.1). Replaces the Node 22 line (end of life April 2027). Minimum raised to `>=24.15.0 <25` in Task 1.4.1 (approved), because jsdom 31 requires `^24.15.0`; `.nvmrc` stays `24`. Verified with 24.23.0; versions below the minimum are rejected at install |
| React + TypeScript | UI framework and language | Existing strength; focus learning effort elsewhere | Approved | 1 | React **19.3.1** (`react`, `react-dom`; `@types/react` 19.3.3, `@types/react-dom` 19.3.0) and TypeScript **6.0.3** (`~6.0.3`), installed in Task 1.4.1 with strict compiler settings. TypeScript 7.0.2 is the latest stable release, but stable `typescript-eslint` 8.74.0 supports only `typescript <6.1.0`; TypeScript 6.0.3 is approved. Moving to 7.x waits for a stable typescript-eslint release that supports it; no prerelease tooling |
| Vite | Build tool and dev server | Fast SPA tooling; no SSR needed | Approved | 1 | **8.4.1** with `@vitejs/plugin-react` **6.3.1** (Task 1.4.1). Next.js not required |
| Tailwind CSS | Styling | Fast, consistent dark-first UI | Approved | 1 | Semantic design tokens as CSS variables mapped to Tailwind and shadcn/ui theme names: the brand palette plus functional accessibility tokens, per the [UI Design Specification](UI_DESIGN_SPECIFICATION.md#3-design-system-vd); **4.3.5** with `@tailwindcss/vite` 4.3.5 (Task 1.4.3 prerequisites). CSS-first configuration: `src/app/index.css` defines the 18 approved tokens and maps them in `@theme inline` (Task 1.4.3); `tw-animate-css` 1.4.0 for shadcn/ui animations. Unknown color utility names produce no CSS and no error; Task 1.4.3 found and replaced several in the vendored primitives |
| Inter + JetBrains Mono | UI and monospace typefaces | Approved visual direction (UI Design Specification) | Approved | 1 | Locally bundled variable fonts from Fontsource: `@fontsource-variable/inter` and `@fontsource-variable/jetbrains-mono` (approved 2026-12-07); no third-party font CDN; system font fallbacks. **5.3.1** each (OFL-1.1), installed in Task 1.4.3 prerequisites; variable `wght` axis, normal style; local assets only (12 `woff2` subset files, about 303 kB emitted, downloaded per `unicode-range`); OFL-1.1 license texts shipped in `apps/web/public/licenses/` and the build output. A full third-party distribution-license review is required before public deployment |
| shadcn/ui + Radix | Accessible component primitives | Accessible, owned component code | Approved | 1 | `radix-ui` **1.8.3** (umbrella package, as used by current shadcn/ui components; approved). shadcn/ui components are vendored into `src/shared/ui` via the `shadcn` CLI **4.24.1** (`--dry-run --view`; not a dependency), with provenance headers (full registry-content SHA-256 and a reference to the shadcn/ui MIT notice in `apps/web/public/licenses/shadcn-ui.txt`): Button, Sheet, Tooltip; Button and Sheet adapted to the approved tokens in Task 1.4.3 (recorded in their local-change headers). Approved: acquisition through registry preview, without the CLI writing or installing anything. The registry's `cn` import was replaced by the local `cn()` (`class-variance-authority` 0.7.1, `clsx` 2.1.1, `tailwind-merge` 3.7.3); the `cn` npm package is not used |
| Lucide | Icons | Consistent with shadcn/ui | Approved | 1 | `lucide-react` **1.88.0** (Task 1.4.3 prerequisites) |
| TanStack Query | Server state, caching, invalidation | Approved server-state owner | Approved | 1 | Redux not required |
| TanStack Table | Tables (documents, evaluations) | Headless, typed tables | Approved | 4 / 8 | — |
| React Router | Routing and URL state | Approved URL-state owner | Approved | 1 | **8.5.3** (`react-router`, `^8.5.3`; approved in Task 1.4.2) in **Data Mode** (approved): `createBrowserRouter` with `RouterProvider` from `react-router/dom`, one central route configuration in `apps/web/src/app/routes.ts`, tested with `createMemoryRouter`. `react-router-dom` is not used. Framework Mode is not used (single-page application, no SSR) |
| React Hook Form + Zod | Forms and client-side validation | Typed forms with schema validation | Approved | 2+ | — |
| Zustand | Shared client state where React state is insufficient | Only if justified | Optional | As needed | — |
| Recharts | Evaluation and usage charts | Simple React charting | Approved | 8 | — |
| react-markdown | Rendering model output and sources | Safe Markdown rendering without raw HTML | Approved | 3 | Sanitization rules in [Security §5](SECURITY.md#5-application-security) |
| openapi-typescript + openapi-fetch | Generated types and typed API client | Contract-first integration with drift detection | Approved | 1 | `openapi-typescript` **7.13.0** (exact; development dependency of `packages/api-contract`, Task 1.5.2), default options. It declares the peer `typescript ^5.x`; TypeScript 6.0.3 is **empirically verified** with it in this repository (generation, determinism, consumer type checks), not declared as supported upstream. Narrow exception in `pnpm-workspace.yaml`: `peerDependencyRules.allowedVersions` with the single entry `openapi-typescript>typescript: 6.0.3`; other peer warnings stay visible. Recheck on any upgrade of either package. `openapi-fetch` **0.17.0** (`^0.17.0`, runtime dependency of `apps/web`, Task 1.5.3): no peer dependencies, so no compatibility exception; typed with the generated `paths`; types only, no runtime validation |
| SSE client: fetch-based streaming or fetch-event-source | Typed SSE consumption with auth headers and cancellation | Native `EventSource` cannot send `Authorization` headers or request bodies | Candidate | 3 | Decided in [ADR-0009](adr/0009-llm-execution-budget-reservation-and-streaming.md) D14 (accepted 2026-12-15, Block 3.1): project-owned `fetch` + `ReadableStream` parser, no dependency; fetch-event-source not adopted |

## 3. Backend

| Technology | Responsibility | Rationale | Status | Stage | Notes / alternatives |
|---|---|---|---|---|---|
| Python 3.13 | Backend language | Primary learning priority; AI ecosystem | Approved | 1 | uv-managed CPython 3.13.x only; `requires-python = ">=3.13,<3.14"`; latest 3.13.x patch via uv (Block 1.1). Compatibility evidence: approved package set resolves and imports on 3.13 ([Project Status](PROJECT_STATUS.md#compatibility-findings)); runtime behavior verified per stage. 3.12 fallback not needed. CI and Docker patch policies deferred to their implementation |
| FastAPI | HTTP API, SSE, OpenAPI generation, dependency injection | Typed, async-capable, OpenAPI-native | Approved | 1 | 0.165.0 (Starlette 1.10.0); plain `fastapi`, without the `[standard]` extras. Locked in Task 1.2.1 |
| Pydantic + pydantic-settings | Schemas, validation, configuration | Native to FastAPI; typed settings | Approved | 1 | Pydantic 2.14.4, pydantic-settings 2.16.3 (typed application settings in `apps/api/app/config/`, TB-001; `HealthResponse` schema in `apps/api/app/api/`, TB-002); mypy Pydantic plugin enabled. Locked in Task 1.2.1 |
| Uvicorn | ASGI server | Standard FastAPI server | Approved | 1 | 0.55.0; plain `uvicorn`, without the `[standard]` extras. Locked in Task 1.2.1; serves the application factory (`--factory app.main_api:create_app`), verified in Task 1.2.4. Reload and production server options deferred |
| SQLAlchemy 2 | ORM and SQL construction | Mature; explicit sessions and transactions | Approved | 1 | **2.1.9** with the `asyncio` extra (`sqlalchemy[asyncio]>=2.1.9,<2.2`; greenlet 3.5.6, Python 3.13 wheels for macOS and Linux). Asynchronous access with psycopg 3 ([ADR-0005](adr/0005-async-database-access.md)); engine, pool (`AsyncAdaptedQueuePool`) and sessions verified in Task 1.3.3 against PostgreSQL 18.7. Declarative base and shared metadata with a constraint naming convention since Task 1.3.4; no ORM models yet |
| psycopg 3 | PostgreSQL driver | Modern driver with sync and async support | Approved | 1 | **3.3.9** with the `binary` extra (`psycopg[binary]>=3.3.9,<3.4`; psycopg-binary 3.3.9 bundles libpq 18, so no system libpq or compiler is needed; Python 3.13 wheels for macOS arm64/x86_64 and Linux). Async runtime and synchronous Alembic use the same driver ([ADR-0005](adr/0005-async-database-access.md); synchronous use verified in Task 1.3.4). `AIEL_DATABASE_URL` requires the exact scheme `postgresql+psycopg`; SQLAlchemy parsing and dialect compatibility verified in Task 1.3.3. The compiled `psycopg[c]` distribution for production images is reconsidered in Stage 10. pgvector over the driver is verified in Stage 5 |
| Alembic | Migrations | Standard with SQLAlchemy | Approved | 1 | **1.20.1** (`alembic>=1.20.1,<1.21`; adds Mako 1.4.3 and MarkupSafe 3.0.4), installed in Task 1.3.4. Runs separately from the application processes with a synchronous psycopg 3 engine without a pool and separate migration credentials (`AIEL_MIGRATION_DATABASE_URL`) without fallback to runtime credentials ([ADR-0005](adr/0005-async-database-access.md)). Upgrade, downgrade, current, check and autogeneration verified against PostgreSQL 18.7; configuration `apps/api/alembic.ini`, scripts `apps/api/migrations/` |
| httpx | Outbound HTTP (identity provider keys, external services) | Sync/async client; testable | Approved | 2 | From Stage 1 also a development dependency for ASGI application tests: 0.29.0. Locked in Task 1.2.1. **Runtime dependency since Block 2.2** (`httpx>=0.29.0,<0.30`, locked 0.29.0): asynchronous retrieval of the Auth0 key set ([ADR-0008](adr/0008-auth0-managed-identity-provider.md)) |
| Tenacity | Bounded retries with backoff | Explicit, testable retry policies | Approved | 3 | Provider SDK built-in retries disabled (`max_retries=0`). Not installed in Stage 3: the only automatic retry is a bounded connection-establishment retry ([ADR-0009](adr/0009-llm-execution-budget-reservation-and-streaming.md) D8, proposed) |
| Universal queue framework (for example Celery) | Background jobs | Replaced by durable PostgreSQL-backed jobs | Out of scope | — | See [Architecture §8](ARCHITECTURE.md#8-background-processing) |
| Microservices, Kubernetes | Service decomposition and orchestration | Modular monolith is sufficient | Out of scope | — | — |

## 4. Database and storage

| Technology | Responsibility | Rationale | Status | Stage | Notes / alternatives |
|---|---|---|---|---|---|
| PostgreSQL | System of record, job queue, usage and evaluation results | One operational database for all needs | Approved | 1 | **18.7** locally (Task 1.3.2), image `pgvector/pgvector:0.8.7-pg18-trixie` pinned by multi-architecture index digest (`linux/amd64`, `linux/arm64`; arm64 verified natively, amd64 under emulation before the freeze). Loopback-only port, named volume, required per-checkout project name, health check; only the bootstrap superuser exists besides the predefined `pg_*` roles. Application access through the async engine verified in Task 1.3.3 (integration suite against a disposable instance); runtime and migration roles, migrations and the managed production version are not yet verified |
| pgvector | Vector storage, exact cosine search, HNSW index | Keeps vectors next to relational data and authorization filters | Approved | 5 | **0.8.7** in the local image; extension created on first initialization (superuser-only: not a trusted extension); a read-only SQL verification checks an exact L2 and cosine nearest neighbor on synthetic vectors (Task 1.3.2). Use over the async psycopg driver, schema, indexes (HNSW) and retrieval are not yet verified. Dedicated vector database not part of the approved stack |
| PostgreSQL full-text search | Lexical retrieval and input to hybrid fusion | Hybrid retrieval without another service | Approved | 5 | Does not by itself guarantee exact identifier matching; configuration for Russian + English content deferred to Stage 5 |
| Object storage — local adapter | Original files in development | Simple local setup | Approved | 4 | — |
| Object storage — managed | Original files in deployment | Durable storage outside the database | Candidate | 10 | Provider pending verification; AWS S3 is a natural option given the IAM/S3 practice requirement |

## 5. LLM and embeddings

| Technology | Responsibility | Rationale | Status | Stage | Notes / alternatives |
|---|---|---|---|---|---|
| Official OpenAI SDK | First LLM provider behind the LLM Gateway | Native SDK first, before frameworks | Approved | 3 | Verified 2026-12-15 (Block 3.1): `openai` 3.69.1 on PyPI (Apache-2.0, Python ≥3.10, depends on `httpx2`); Responses API recommended; proposed models `gpt-6-luna`, `gpt-6.2-sol` ([ADR-0009](adr/0009-llm-execution-budget-reservation-and-streaming.md)); installed in Block 3.3 after per-block approval |
| OpenAI embeddings | First embedding provider behind the embedding contract | Same provider for the baseline | Approved | 5 | Model and dimensions pending verification |
| Official Anthropic SDK | Second LLM provider behind the LLM Gateway | Required for routing across providers, provider comparison and completion | Approved | 3 | Adapter added immediately after the OpenAI adapter (moved from Stage 8, 2026-12-05); verified 2026-12-15 (Block 3.1): `anthropic` 2.21.0 on PyPI (Apache-2.0, Python ≥3.10, depends on `httpx2` and `opentelemetry-api`); proposed models `claude-haiku-5-5`, `claude-sonnet-5-5`; account settings confirmed and credentials verified by Models API listing 2026-12-15, inference not yet verified ([ADR-0009](adr/0009-llm-execution-budget-reservation-and-streaming.md)); installed in Block 3.4 after per-block approval |
| tiktoken | Token counting for budgets and chunking | Accurate counts where the tokenizer is supported | Approved (where supported) | 3 | Other providers use estimates or provider-reported counts; measured vs estimated values are distinguished. Block 3.1 finding (2026-12-15): tiktoken 0.14.0 maps no `gpt-6*` model and depends on `requests` with runtime encoding downloads; Stage 3 admission uses a conservative byte-based estimate instead and tiktoken is not installed in Stage 3 ([ADR-0009](adr/0009-llm-execution-budget-reservation-and-streaming.md) D5, proposed); chunking use reassessed in Stage 4–5 |
| Project-owned Model Registry and Model Router | Model metadata (identifiers, capabilities, context limits, versioned pricing), manual selection and policy-bounded automatic routing (P0, approved 2026-12-05) | Routing is a learning objective and must stay explainable, provider-independent and policy-enforced | Approved (scope and design, [ADR-0006](adr/0006-model-registry-and-routing.md)) | 3, 6–8 | Implemented in project code with no new dependency; model IDs and prices pending verification at implementation ([Architecture §9.5](ARCHITECTURE.md#95-model-selection-and-routing)) |
| Universal model-routing framework or third-party routing service | Cross-provider routing delegated to an external framework or gateway | The project-owned router is sufficient and keeps policy enforcement in application code | Out of scope | — | Not the project-owned router above |

## 6. Document processing

| Technology | Responsibility | Rationale | Status | Stage | Notes / alternatives |
|---|---|---|---|---|---|
| pypdf | Text extraction from PDFs with extractable text | Pure-Python, sufficient for text PDFs | Approved | 4 | — |
| Markdown / TXT parsing | Extraction and structure detection for Markdown and plain text | Structure-aware chunking | Approved | 4 | Exact parsing library, if any, decided at implementation |
| python-docx | DOCX extraction | Planned extension | Optional | After Stage 4 | — |
| OCR, multimodal processing | Scanned documents, images | Not required | Out of scope | — | — |

## 7. Retrieval and RAG

| Technology / technique | Responsibility | Rationale | Status | Stage | Notes / alternatives |
|---|---|---|---|---|---|
| Exact cosine search (pgvector) | Retrieval baseline | Correctness reference before optimization | Approved | 5 | — |
| HNSW (pgvector) | Approximate nearest-neighbor index | Compared against the exact baseline | Approved | 5 | Parameters tuned from measurements |
| Hybrid search with Reciprocal Rank Fusion | Combine vector and full-text results | Combines lexical and semantic relevance | Approved | 5–6 | Implemented in application code |
| Exact identifier lookup | Reliable matching of identifiers such as ADR numbers | Approved retrieval requirement | Approved (requirement) | 5 | Mechanism deferred to Stage 5; PostgreSQL full-text search alone is not assumed to be sufficient |
| Reranking and deduplication | Improve precision of the final context | Measured optimization | Approved | 6 | Reranking approach (LLM-based or dedicated model/service) pending decision and measurement |
| Query rewriting | Improve recall for ambiguous queries | Measured optimization | Approved (as a measured optimization) | 6 | Applied conditionally where measurements justify it; not a mandatory step for every RAG request |
| Caching | Reduce latency/cost | Only when justified by measurements | Optional | As needed | — |

## 8. Agents and MCP

| Technology | Responsibility | Rationale | Status | Stage | Notes / alternatives |
|---|---|---|---|---|---|
| Native provider tool calling | First agent loop with a validated tool registry | Understand fundamentals before frameworks | Approved | 7 | — |
| LangChain | Framework fundamentals | Learning and comparison after the native baseline | Approved | 7 | Used only where it adds value |
| LangGraph | Stateful research workflow, checkpoints, human-in-the-loop, multi-agent comparison | Explicit state graphs with checkpoints | Approved | 7 | — |
| MCP Python SDK | MCP client and server | Official protocol implementation | Approved | 7 | Minimum integration P0; extended client and server P1 |
| Distributed multi-agent platform | — | Not justified | Out of scope | — | — |

## 9. Authentication

| Technology | Responsibility | Rationale | Status | Stage | Notes / alternatives |
|---|---|---|---|---|---|
| Managed identity provider | Sign-in and token issuance | Avoid building credential management | Approved | 2 | Auth0 selected ([ADR-0008](adr/0008-auth0-managed-identity-provider.md)) |
| Auth0 (Free plan) | Identity provider: Universal Login, email and password, token issuance | Managed authentication; RFC 9068 access tokens; Free plan covers the Stage 2 needs | Approved | 2 | Selected in Block 2.1 (2026-12-09). One hosted Free **development** tenant; production tenant, custom domain and environment separation in Stage 10. Public self-registration disabled; Google and GitHub login deferred. Free plan: one tenant included, custom domain needs credit-card verification. Tenant inactivity and deletion policy **not verified**. Development tenant configured by the developer (Block 2.2); its discovery document and key set were fetched and accepted by the backend (2026-12-09). Hosted login and user-token verification completed manually in Task 2.4.4 (2026-12-11): RFC 9068 RS256 tokens, Refresh Token Rotation, self-registration disabled |
| Supabase Auth | Identity provider | Managed auth with token validation support | Rejected | — | Rejected by the developer (Stage 2): free-tier inactivity and project-suspension policy |
| `@auth0/auth0-react` | SPA authentication: Authorization Code Flow with PKCE, in-memory token cache, Refresh Token Rotation | Official Auth0 SDK for React; preserves `state`, nonce and PKCE protections | Approved | 2 | **Installed in Task 2.4.1 (2026-12-10):** `^2.31.0`, locked 2.31.0 (latest stable on 2026-12-10, released 2026-12-01). Peer range `^16.11.0 \|\| ^17 \|\| ^18 \|\| ~19.0.1 \|\| ~19.1.2 \|\| ^19.2.1` covers the locked React 19.3.1; bundled TypeScript types, checked with TypeScript 6.0. Resolved runtime dependencies (10 packages in total): `@auth0/auth0-spa-js` 2.31.0, `@auth0/auth0-auth-js` 1.18.0, `browser-tabs-lock` 1.3.0, `dpop` 2.2.0, `es-cookie` 1.3.2, `jose` 6.3.1, `lodash` 4.18.1, `oauth4webapi` 3.8.9, `openid-client` 6.9.1. `pnpm audit`: no known vulnerabilities (386 dependencies). The `browser-tabs-lock` postinstall script (prints a message) stays blocked by pnpm's default build-script policy. Production bundle 439.31 kB → 677.40 kB (gzip 140.50 → 207.06 kB); no bundle budget is defined yet. Verified against the hosted development tenant in Task 2.4.4 (2026-12-11) |
| Server-side token validation | Issuer, audience, signature, expiry checks | Never trust client-side auth | Approved | 2 | Plus `iat`, `sub`, `client_id`, `jti`, `nbf` when present and `typ: at+jwt`; RS256 only ([ADR-0008](adr/0008-auth0-managed-identity-provider.md)) |
| `PyJWT[crypto]` | JWT signature and claim validation | Maintained, explicit algorithm allowlist and required claims; no custom cryptography | Approved | 2 | **Installed in Block 2.2:** `pyjwt[crypto]>=2.15.1,<3`, locked 2.15.1. Used for `jwt.decode` (RS256 only, required claims) and RSA JWK parsing; its synchronous `PyJWKClient` is not used — keys are fetched with `httpx` |
| `cryptography` | RSA signature verification backend for PyJWT | Resolved dependency of `PyJWT[crypto]` | Approved | 2 | Resolved by `pyjwt[crypto]` (Block 2.2): locked 51.0.1, with `cffi` 2.1.1 and `pycparser` 3.12; not declared directly |
| Application resource authorization | Ownership and collection scope | Provider cannot express domain ownership | Approved | 2 | — |
| Enterprise multi-tenancy, billing | — | Not required | Out of scope | — | — |

## 10. Evaluations and observability

| Technology | Responsibility | Rationale | Status | Stage | Notes / alternatives |
|---|---|---|---|---|---|
| Custom evaluation runner and versioned datasets | Reproducible runs over the reviewed question set | Full control over metrics and storage | Approved | 8 | Datasets and configs in `evaluations/` |
| LLM-as-judge with manual checks and deterministic assertions | Correctness, groundedness, citation attribution | Judge alone is insufficient | Approved | 8 | — |
| Ragas | Standard RAG metrics | Comparison with an established library | Optional (after minimal baseline) | 8 | — |
| Langfuse | LLM tracing and inspection | Useful for prompt/trace analysis | Optional (after minimal baseline) | 8 | Hosting/self-hosting pending verification |
| OpenTelemetry | Distributed tracing and metrics | Vendor-neutral instrumentation | Optional (after minimal baseline) | 8 | — |
| Structured logging with redaction | Operational logs | Required from the first features | Approved | 1+ | Library decided at implementation |
| Results in PostgreSQL + dashboard (Recharts) | Store and display real results | No fabricated metrics | Approved | 8 | — |

## 11. Testing and quality gates

| Technology | Responsibility | Rationale | Status | Stage | Notes / alternatives |
|---|---|---|---|---|---|
| pytest + pytest-asyncio | Backend unit and integration tests | Standard Python testing | Approved | 1 | pytest 9.2.0, pytest-asyncio 1.5.0 (strict mode). Locked in Task 1.2.1. The default run is `tests/unit`; the PostgreSQL integration suite (`tests/integration`) runs explicitly against a guarded disposable instance through `scripts/api-integration-tests.sh` (Task 1.3.3; runner, test-only role and guard since Task 1.6.2) |
| Ruff | Python linting and formatting | Fast, single tool | Approved | 1 | 0.17.6; rule set recorded in [Project Status](PROJECT_STATUS.md#task-121--backend-bootstrap). Locked in Task 1.2.1 |
| mypy | Python static type checking | Typed backend | Approved | 1 | 2.4.1, strict mode for `app` and `tests`. Locked in Task 1.2.1 |
| Vitest + React Testing Library | Frontend unit and component tests | Vite-native | Approved | 1 | Vitest **5.1.2**, `@testing-library/react` **16.3.3** with `@testing-library/dom` 10.4.2, DOM environment jsdom **31.0.1** (Task 1.4.1); no Vitest globals; `@testing-library/user-event` **14.6.14** added in Task 1.4.3 prerequisites (keyboard tests); inert `ResizeObserver` shim for Radix in jsdom; `@testing-library/jest-dom` not installed |
| Playwright | End-to-end tests | Cross-browser E2E | Approved | 1+ | `@playwright/test` **1.65.2** (`^1.65.2`, development dependency of `apps/web`, Task 1.6.2). Chromium only so far, using the full Chromium build (`channel: "chromium"`, new headless mode; build 1255), installed per machine with `corepack pnpm exec playwright install chromium`. Browser smoke tests of the built shell, plus a browser-to-API test (Task 1.7.2): the real typed client against the real FastAPI through the development proxy. Other browsers are added later |
| ESLint + Prettier | Frontend linting and formatting | Standard tooling | Approved | 1 | ESLint **10.16.0** (flat config) with `@eslint/js` 10.0.1, `typescript-eslint` **8.74.0** (`strictTypeChecked`, `stylisticTypeChecked`), `eslint-plugin-react-hooks` 7.1.1, `eslint-plugin-react-refresh` 0.5.8 and `globals` 17.15.0; Prettier **3.10.2** with default options (Task 1.4.1) |
| Import Linter | Backend module and layer boundary enforcement | Declarative import contracts in CI | Approved | 1 | **2.17** (`import-linter>=2.17,<3`, development group; adds grimp 3.20, rich 15.0.0, markdown-it-py 4.3.0 and mdurl 0.1.2). It declares Python 3.13 support and is verified on 3.13.18. Adopted and verified in Task 1.6.1: three contracts (process layers, no migration tooling in the API runtime, no cycles), checked with positive and negative controls. Command `uv run --locked lint-imports` from `apps/api`; cache `.import_linter_cache/` (git-ignored). In CI since Task 1.6.4 |
| dependency-cruiser | Frontend boundary enforcement | Enforces `app` / `features` / `shared` rules | Candidate | 1 | ESLint import rules are an alternative. Task 1.6.1 uses that alternative: the existing core ESLint and `typescript-eslint` rules, with no new dependency. dependency-cruiser remains the candidate for what those rules cannot check, resolved-path rules and cycle detection; not installed |
| OpenAPI contract drift check | Detect divergence between backend and generated client | Contract-first integration | Approved | 1 | — |
| Mocked LLM vs real-provider checks | Deterministic tests separate from paid checks | Cost control and reliability | Approved | 3+ | Paid evaluations never run per commit |

## 12. Security tooling

| Technology | Responsibility | Rationale | Status | Stage | Notes / alternatives |
|---|---|---|---|---|---|
| Gitleaks | Secret scanning | Prevent committed secrets | Approved | 1 | **8.30.1**, exact version required by `scripts/secret-scan.sh`. Installed with Homebrew locally (not a project dependency); the matching release binary in CI (Task 1.6.4). Git history (all refs) and current files; default rules; reviewed fingerprints in `.gitleaksignore` (Task 1.6.3) |
| pip-audit | Python dependency vulnerability scanning | Supply-chain checks | Approved | 1 | **2.10.1** (`pip-audit>=2.10.1,<3`, development group of `apps/api`; adds 21 locked packages (pip-audit and 20 dependencies), none at runtime). Declares Python 3.13. Audits the `uv export --locked --all-groups` list with hashes, without resolving or installing (`scripts/python-dependency-audit.sh`, Task 1.6.3) |
| `corepack pnpm audit` | JavaScript dependency vulnerability scanning for the pnpm workspace | Fulfils the approved dependency-audit requirement ("npm audit" in Project Brief v2.0) for a pnpm workspace | Approved | 1 | Verified in Task 1.6.3 with pnpm 10.34.9: the workspace lock file (376 packages, production and development) through the registry's bulk advisory endpoint; JSON report classified by `scripts/javascript-dependency-audit.sh` (every severity fails; registry errors fail). CI integration in Task 1.6.4 |
| Dependabot | Dependency update PRs | Continuous patching | Approved | 1 | `.github/dependabot.yml` (Task 1.6.3): weekly `uv` (`/apps/api`), `npm` for the pnpm workspace (`/`, lockfile v9) and `github-actions` (`/`) jobs, at most 5 open pull requests each, no automatic merging. Repository settings confirmed by the owner on 2026-12-08: dependency graph, Dependabot alerts and security updates, malware alerts. Runs observed for `32fb679`: the uv dependency-graph update succeeded; the version-update jobs failed. The `github-actions` failure was `dependency_file_not_found` (no workflow existed yet); the `uv` and `npm` causes are unknown; no successful version-update run confirmed yet (non-blocking follow-up) |
| Security negative tests | Authorization, injection, leakage, tool and MCP abuse | Required evidence | Approved | 2+ / 9 | Detailed in [Security §8](SECURITY.md#8-threats-controls-and-verification) |

## 13. Infrastructure and deployment

| Technology | Responsibility | Rationale | Status | Stage | Notes / alternatives |
|---|---|---|---|---|---|
| Docker + Docker Compose | Local web/API/worker/PostgreSQL+pgvector/storage environment | Reproducible local stack | Approved | 1 | `infra/compose.yaml` holds the `postgres` service only (Task 1.3.2); verified with Docker 29.8.2 and Compose 5.5.1 on macOS ARM64. API, worker, web and storage services are added with their stages |
| GitHub Actions | CI/CD | Integrated with the repository | Approved | 1 | CI workflow `.github/workflows/ci.yml` (Task 1.6.4): five parallel jobs on `ubuntu-24.04`, actions pinned to full commit SHAs, `contents: read`; no deployment. Four consecutive successful runs (Task 1.6.4). Required status checks are not enabled, by decision (Task 1.6.5). Details: [Engineering Standards §7.6](ENGINEERING_STANDARDS.md#76-continuous-integration) |
| Vercel | Frontend hosting | Simple static/SPA hosting | Candidate | 10 | Pending verification |
| Render | API and worker hosting | Supports long-running web and worker services | Candidate | 10 | Streaming and worker support pending verification |
| Managed PostgreSQL with pgvector | Production database | — | Candidate | 10 | pgvector support and pricing pending verification |
| Managed auth and object storage | Production identity and file storage | — | Candidate | 10 | Identity provider decided (Auth0, §9); production tenant configuration and object storage remain Stage 10 |
| AWS IAM + S3 | Practical cloud permissions and object storage | Learning requirement | Approved (practice) | 10 | — |
| AWS RDS, ECS/Fargate, CloudWatch, Bedrock | Alternative managed services | Awareness or justified extension | Optional | 10–12 | Full AWS redeployment not required |
| Kubernetes, microservices | — | Not justified | Out of scope | — | — |

## 14. AI coding automation (Track B)

| Technology | Responsibility | Rationale | Status | Stage | Notes / alternatives |
|---|---|---|---|---|---|
| Claude Code | Scoped implementation, testing and documentation | Track B subject and delivery accelerator | Approved | 0+ | — |
| `CLAUDE.md` (minimal baseline) | Project context for Claude Code | Baseline for measured comparisons | Approved | 0 (Block 0.4) | — |
| Modular rules, focused skills, deterministic hooks | Optimized automation | Added only when measured as useful | Approved (incremental) | 1–11 | Skills: backend, API contract, review, security |
| Specialized subagents (one or two) | Focused delegated tasks | Only where justified | Optional | As justified | — |
| Git worktrees | Isolated parallel experiments | Comparable, isolated task runs | Optional | As useful | — |
| MCP for Claude Code | Project knowledge access via the MCP knowledge server | Links Track A and Track B | Approved (P1 extended scope) | 7 | — |
| Headless / CI review | Controlled automated review | Quality gates | Approved | 11 | No unbounded autonomous loops |
| Benchmark records | Tokens, estimated cost, time, interventions, correction iterations, quality-gate pass rate, success | Evidence-based comparison | Approved | 0 (Block 0.4) / 11 | Stored in `docs/benchmarks/` |
