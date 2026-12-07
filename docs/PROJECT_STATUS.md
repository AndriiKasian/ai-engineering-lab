# AI Engineering Lab — Project Status

| Field | Value |
|---|---|
| Purpose | Canonical source for verified implementation progress, actual effort, open decisions and the next action |
| Status | Approved through Stage 1, Block 1.2 (TB-001 baseline run `Aborted` — time limit; TB-002 baseline run `Invalid` — acceptance tooling defect); Block 1.3 in progress: Tasks 1.3.1 (ADR-0005 accepted), 1.3.2 (local PostgreSQL + pgvector; TB-003 baseline run `Success`) and 1.3.3 (async engine, pool and sessions) completed and committed; Task 1.3.4 (Alembic and migrations) completed, accepted and committed; next Task 1.3.5; Automatic Model Routing approved as P0 scope with revised estimates and ADR-0006 accepted |
| Version | 1.15 |
| Last updated | 2026-12-07 |
| Related | [Project Brief](PROJECT_BRIEF.md) · [Implementation Roadmap](IMPLEMENTATION_ROADMAP.md) · [Learning Roadmap](LEARNING_ROADMAP.md) |

Only verified work is recorded as completed. Planned work is labeled as planned. Actual effort is recorded only when measured.

## Current checkpoint

| Item | Value |
|---|---|
| Current stage | Stage 1 — Application Foundation (in progress) |
| Current block | Block 1.3 — PostgreSQL, SQLAlchemy & Alembic (in progress): Tasks 1.3.1 — Database Architecture & Secure Configuration (`d9582ff`), 1.3.2 — PostgreSQL, pgvector & Docker Compose (`77cdd71`, measured as TB-003), 1.3.3 — SQLAlchemy Engine, Connection Pool & Async Sessions (`cd19380`, with the routing documentation in `6ef966d`) and 1.3.4 — Alembic & Database Migrations (accepted 2026-12-07; `feat(api): establish Alembic migration infrastructure`) completed; next: Task 1.3.5 (not started), which includes the dedicated runtime and migration roles, their grants and least-privilege integration verification required before Block 1.3 closes |
| Last completed block | Block 1.2 — Python & FastAPI Foundation: Tasks 1.2.1–1.2.3 accepted and integrated (`6a6f82d`, `db60507`, `ab2e24e`); Task 1.2.4 — Integration Verification & Documentation completed at `ec1f609` (7/7 gates, 101 tests, real Uvicorn startup verified); committed and pushed as `d452650` |
| Last completed stage | Stage 0 — Documentation & Governance (completed and Git-verified, `2477229`) |
| Application implementation | Started — FastAPI bootstrap and test infrastructure (Task 1.2.1), typed, validated application settings with fail-fast startup (Task 1.2.2) and an unauthenticated `GET /health` availability endpoint (Task 1.2.3) in `apps/api`, verified together under Uvicorn (Task 1.2.4); asynchronous database engine, connection pool, request sessions and HTTP database error boundary (Task 1.3.3); Alembic migration foundation with separate migration credentials, declarative base and shared metadata and an empty baseline revision (Task 1.3.4); no application tables, business endpoints or frontend code |
| Track B measurements | Three baseline runs. TB-003 / A-R001: `Success`, compliant with observations — first completion after 2.4 min, one correction iteration, final acceptance after 12.3 of 40 min, quality 13/14, token accounting partial; first-pass metrics eligible for comparison with caveats, full lifecycle exploratory only (reviewer-induced confounder); see [TB-003 result](benchmarks/results/TB-003-R001.md). TB-001 / A-R001, `Aborted` — time limit (first completion after about 3 min; final acceptance only after a post-limit continuation); token accounting partial; protocol deviated — retained as historical evidence, not eligible for strict comparison (exploratory comparison only); see [TB-001 result](benchmarks/results/TB-001-R001.md). TB-002 / A-R001: `Invalid` — acceptance tooling defect (two false failures in frozen checks 5 and 8b); first completion after 1.4 min, no corrections or interventions, quality 16/16, terminated after 20.7 of 30 min; token accounting partial; exploratory evidence only; see [TB-002 result](benchmarks/results/TB-002-R001.md) |
| Blockers | None |
| Next milestone | M1 — AI application foundation (end of Stage 3; 58 h cumulative under the approved revised estimates, previously 48 h) |

## Latest verified Git checkpoint

Verified at the start of Task 1.3.1 (2026-12-03), before its changes:

| Item | Value |
|---|---|
| Repository | `AndriiKasian/ai-engineering-lab` |
| Branch | `main` |
| Initial commit | `460f4a1` |
| Latest verified commit | `d452650` — `docs: finalize Python and FastAPI foundation` |
| Previous verified commits | `ec1f609` — `docs(benchmarks): record TB-002 baseline results`; `ab2e24e` — `feat(api): add application health endpoint`; `4a6ce2e` — `docs(benchmarks): freeze TB-002 benchmark definition and run tooling`; `0bf9319` — `docs(benchmarks): record TB-001 baseline results`; `db60507` — `feat(api): implement typed application settings`; `ca78df7` — `docs(benchmarks): freeze TB-001 benchmark definition`; `6a6f82d` — `feat(api): establish FastAPI application foundation`; `25c1dbf` — `chore: establish monorepo and runtime foundation`; `2477229` — `docs: finalize project governance baseline`; `a38a150` — `docs: establish Claude Code baseline and benchmark protocol`; `f0a2227` — `docs: establish engineering and security standards`; `b2703ec` — `docs: establish system architecture and technology stack`; `ee346df` — `docs: establish canonical project documentation`; `95bc5c2` — `chore: configure repository ignore rules` |
| Working tree | Clean |
| Local / remote divergence | 0 / 0 |
| Ignore-rule verification | Stage −1: 53/53 ignored and 56/56 trackable paths passed; Block 1.1: all manifests and lockfiles trackable, `node_modules` and `apps/api/.venv` ignored |
| Private planning material | Excluded from Git by the `/.local/` ignore rule |

Update (2026-12-05, Task 1.3.3 closure): `main` at `726d886` — `docs: finalize PostgreSQL foundation and TB-003 benchmark results`, level with `origin/main` (0 / 0 against the local remote-tracking reference). The Task 1.3.3 implementation and this documentation update are uncommitted working-tree changes; the documentation review is closed and they await commit.

Update (2026-12-07, start of Task 1.3.4): Task 1.3.3 committed and pushed on 2026-12-06 as two commits — `cd19380` — `feat(api): establish async database infrastructure` and `6ef966d` — `docs: establish model routing architecture and update project roadmap`. Before the Task 1.3.4 changes: branch `main` at `6ef966d`, working tree clean, level with `origin/main` (0 / 0 against the local remote-tracking reference).

## Stage progress

| Stage | Name | Status | Planned h | Actual h |
|---|---|---|---:|---|
| −1 | Repository Setup | Completed (verified) | 1 | Not recorded |
| 0 | Documentation & Governance | Completed (verified) | 5 | Not recorded |
| 1 | Application Foundation | In progress | 16 | Not recorded |
| 2 | Identity & Access | Planned | 12 | — |
| 3 | LLM Engineering | Planned | 24 (was 14) | — |
| 4 | Document Ingestion | Planned | 20 | — |
| 5 | Embeddings & Vector Search | Planned | 20 | — |
| 6 | RAG Engineering | Planned | 26 (was 24) | — |
| 7 | Agents & MCP | Planned | 34.5 (was 30) | — |
| 8 | Evaluations & Observability | Planned | 26 (was 22) | — |
| 9 | Security & Reliability | Planned | 16 | — |
| 10 | Deployment & Portfolio | Planned | 14 | — |
| 11 | AI Coding Automation Benchmark | Planned | 14 (was 12) | — |
| 12 | AI System Design & Interviews | Planned | 15 (was 14) | — |
| | **Total** | | **243.5** (was 220; +60 reserve) | — |

The revised hours add Automatic Model Routing (approved P0 scope, 2026-12-05; estimates approved the same day, with the Anthropic adapter moved from Stage 8 and baseline budget-aware routing moved from Stage 6 into Stage 3 within the unchanged total); breakdown and assumptions in [Implementation Roadmap §1.1](IMPLEMENTATION_ROADMAP.md#11-revision-2026-12-05-automatic-model-routing). Forecasting and capacity assumptions are defined in the [Implementation Roadmap](IMPLEMENTATION_ROADMAP.md#3-forecast).

## Completed work (verified)

### Stage −1 — Repository Setup

| Block | Name | Status |
|---|---|---|
| −1.1 | Repository Initialization | Completed |
| −1.2 | Repository Hygiene & Security | Completed |
| −1.3 | Final Verification & Commit | Completed |

Outcome: public repository on `main` with MIT license, minimal README and repository-wide ignore rules covering dependencies, build outputs, caches, environment files, credentials, local runtime artifacts, private datasets, private evaluation artifacts and machine-specific Claude Code settings. Verified as described in [Latest verified Git checkpoint](#latest-verified-git-checkpoint).

### Stage 0 — Documentation & Governance

| Block | Name | Work status | Review status | Planned h | Actual h |
|---|---|---|---|---:|---|
| 0.1 | Canonical Project Documentation | Completed — committed and pushed (`ee346df`) | Approved | 1.5 | Not recorded |
| 0.2 | Architecture & Technology Stack | Completed — committed and pushed (`b2703ec`) | Approved | 1.0 | Not recorded |
| 0.3 | Engineering Standards, ADR & Security | Completed — committed and pushed (`f0a2227`) | Approved | 1.0 | Not recorded |
| 0.4 | Claude Code Baseline & Benchmark Protocol | Completed — committed and pushed (`a38a150`) | Approved | 0.75 | Not recorded |
| 0.5 | Documentation Review & Git Checkpoint | Completed — committed and pushed (`2477229`) | Approved | 0.75 | Not recorded |
| | **Total** | | | **5.0** | Not recorded |

Outcome: approved canonical documentation baseline — [Project Brief](PROJECT_BRIEF.md), [Implementation Roadmap](IMPLEMENTATION_ROADMAP.md), [Learning Roadmap](LEARNING_ROADMAP.md), [Architecture](ARCHITECTURE.md), [Tech Stack](TECH_STACK.md), [Engineering Standards](ENGINEERING_STANDARDS.md), [Security](SECURITY.md), [ADRs](adr/README.md), [Track B benchmarks](benchmarks/README.md), root [`CLAUDE.md`](../CLAUDE.md) and [`README.md`](../README.md). Final integrated checkpoint `2477229`; synchronization verified (0/0). All application security controls remain Planned. **No benchmark has been executed and no baseline measurements exist.**

#### Stage 0 final review findings (Block 0.5)

| Area | Finding |
|---|---|
| Cross-document consistency | Product scope, architecture, technology statuses, ADRs, standards, security controls, roadmaps, learning depths and Track B methodology are consistent. No contradictions requiring a decision were found. |
| Governance | Already established by existing documents: canonical sources and conflict handling ([Project Brief §13](PROJECT_BRIEF.md#13-working-model-and-governance)); ADR creation and supersession ([ADR index](adr/README.md)); documentation and status updates, Definition of Done and per-block Git checkpoints ([Engineering Standards §8](ENGINEERING_STANDARDS.md#8-definition-of-done-and-git-workflow), [Implementation Roadmap §9](IMPLEMENTATION_ROADMAP.md#9-block-execution-protocol)). No additional governance document is needed. |
| Implementation claims | No document presents a planned control, feature or measurement as implemented or verified. |
| Mermaid rendering | All 9 diagrams (all in [Architecture](ARCHITECTURE.md)) rendered successfully with `@mermaid-js/mermaid-cli` 11.17.1 using the local Chrome, from a temporary installation outside the repository; no syntax or rendering errors. Three diagrams (§2.2, §7.3, §10.3) were also inspected visually. **Limitation:** GitHub-specific rendering has not been verified. One caption defect fixed: §2.2 described trust zones as "dashed", but they render as labeled shaded boxes. |
| Effort tracking | Actual effort was not recorded for any Stage −1 or Stage 0 block (`Not recorded`), so the reforecasting policy has no actuals yet. Actual development effort is recorded from Stage 1 onward. |
| Stage 1 readiness | Ready to begin after the Stage 0 Git verification; no documentation blockers. |

## Current work

### Stage 1 — Application Foundation

Working block decomposition of [Implementation Roadmap — Stage 1](IMPLEMENTATION_ROADMAP.md#stage-1--application-foundation-16-h-cumulative-22-h) (16 h). It covers the approved deliverables (monorepo; uv; FastAPI/Pydantic; PostgreSQL/Docker; SQLAlchemy/Alembic; React shell; generated API contracts; tests and CI) and the acceptance criterion (a working vertical slice) without changing scope, estimate or learning depths. Track B candidate tasks are mapped to the blocks whose work they draw on.

| Block | Name | Work status | Review status | Planned h | Actual h | Track B candidate |
|---|---|---|---|---:|---|---|
| 1.1 | Environment & Monorepo Foundation | Completed — committed and pushed (`25c1dbf`) | Approved | 1.5 | Not recorded | — |
| 1.2 | Python & FastAPI Foundation | Completed — Tasks 1.2.1 (`6a6f82d`), 1.2.2 (`db60507`) and 1.2.3 (`ab2e24e`) committed and pushed; Task 1.2.4 integration verification passed at `ec1f609`; closure committed as `d452650` | Tasks 1.2.1–1.2.4 accepted; TB-001 run `Aborted` — time limit; TB-002 run `Invalid` — acceptance tooling defect | 3 | Not recorded | TB-001, TB-002 |
| 1.3 | PostgreSQL, SQLAlchemy & Alembic | In progress — Task 1.3.1 (database architecture and secure configuration) committed (`d9582ff`); Task 1.3.2 (local PostgreSQL + pgvector) integrated (`77cdd71`); Task 1.3.3 (async engine, pool and sessions) committed (`cd19380`, routing documentation `6ef966d`); Task 1.3.4 (Alembic and migrations) accepted and committed; Task 1.3.5 next (not started) | Task 1.3.1 accepted after architecture and security review; ADR-0005 accepted; Task 1.3.2 accepted after independent review; TB-003 run `Success` (compliant with observations; first-pass metrics eligible with caveats, full lifecycle exploratory only); Task 1.3.3 implementation and review corrections accepted; Task 1.3.4 accepted after independent source review | 3 | Not recorded | TB-003 |
| 1.4 | React Application Foundation | Planned | — | 2 | — | TB-004 |
| 1.5 | OpenAPI & Type-Safe API Integration | Planned | — | 2 | — | TB-005 |
| 1.6 | Architecture Enforcement, Testing & CI | Planned | — | 3 | — | — |
| 1.7 | Vertical Slice & Final Verification | Planned | — | 1.5 | — | — |
| | **Total** | | | **16** | Not recorded | |

Block 1.1 scope (committed in `25c1dbf`): runtime compatibility verification, monorepo and package-manager configuration, Python project configuration with a uv-managed interpreter, lockfiles, Track B baseline task proposals and effective-configuration inspection. No application code and no application dependencies.

The Block 1.1 subsections below (environment, compatibility findings, Block 1.1 decisions) record the state at `25c1dbf`. Where Task 1.2.1 changed it, the change is noted inline; the current backend state is described in [Task 1.2.1](#task-121--backend-bootstrap).

#### Verified local environment (2026-12-02, Block 1.1 final verification)

| Tool | Version | Source |
|---|---|---|
| OS / architecture | macOS, arm64 (Apple Silicon) | `uname -m`; Docker reports `aarch64` |
| Node.js | 24.23.0 (selected via `.nvmrc`) | `node --version` |
| npm | 11.21.3 (bundled with Node; not used for project installs) | `npm --version` |
| Corepack | 0.36.0 | `corepack --version` |
| pnpm via Corepack | 10.34.9 | `corepack pnpm --version` |
| uv | 0.13.12 | `uv --version` |
| Python for the project | CPython 3.13.18 (uv-managed, arm64) — interpreter of `apps/api/.venv` | `uv run --locked python` and `uv python find` in `apps/api`; installed in Block 1.1 with `uv python install 3.13` (user scope) |
| Other Python interpreters present (not used) | 3.13.3 (python.org), 3.12.7 (Anaconda), 3.9.6 (system) | `uv python list` |
| Docker Engine / Compose | 29.8.2 / 5.5.1 | `docker info`, `docker compose version` |
| Git | 2.54.0 | `git --version` |

These are installed runtimes and tools, not application dependencies. At Block 1.1 neither the pnpm workspace nor the uv project declared dependencies; Task 1.2.1 later added the backend dependencies to `apps/api` (the pnpm workspace still declares none). Other installed Node versions (including 22.x) remain; the global nvm default is unchanged and still points to Node 22, so the project version is selected with `nvm use` (reads `.nvmrc`). The exact Python patch is recorded here at each verified environment checkpoint; `uv.lock` records only the compatible range (`==3.13.*`).

Observations: a separate global `pnpm` 12.8.1 is on `PATH` and shadows Corepack's pnpm — always use `corepack pnpm`. The python.org 3.13.3 framework build has no CA certificates configured (HTTPS from its `urllib` failed), which is one more reason to use the uv-managed interpreter.

#### Compatibility findings

| Check | Result | Evidence type |
|---|---|---|
| Declared Python support (24 approved packages: FastAPI, Pydantic, Pydantic Settings, Uvicorn, SQLAlchemy, psycopg, Alembic, httpx, Tenacity, OpenAI, Anthropic, tiktoken, pypdf, LangChain, LangGraph, MCP, Ragas, Langfuse, OpenTelemetry API/SDK, Ruff, mypy, pytest, pytest-asyncio) | All `requires_python` ranges include 3.13 (and 3.12); 22 declare the 3.13 classifier, tiktoken and Ragas do not declare classifiers | PyPI metadata (latest releases, 2026-12-02) |
| Joint dependency resolution, wheels only | 136 packages resolve for Python 3.13 and 3.12 on macOS arm64, and for 3.13 on Linux arm64 and x86_64; no source builds required | `uv pip compile --only-binary :all:` |
| Native wheels | tiktoken, SQLAlchemy, mypy, Ruff and psycopg-binary provide macOS arm64 wheels for 3.13 | PyPI files; resolution above |
| Installation and import | All 23 top-level modules import on uv-managed CPython 3.13.18 arm64; psycopg uses the binary implementation; tiktoken and SQLAlchemy native extensions load | Temporary virtual environment outside the repository |
| Runtime behavior beyond import | Not verified | Deferred to the stages that use each library |
| Node.js and frontend toolchain | Vite 8.4.1 and `@vitejs/plugin-react` 6.3.1 require Node `^20.19.0 \|\| >=22.12.0`; Vitest 5.1.2 requires `^22.12.0 \|\| ^24.0.0 \|\| >=26.0.0`; TypeScript 7.0.2 requires `>=16.20.0`. Every Node 24 release satisfies them, so no minimum above `24.0.0` is needed | npm registry `engines` metadata (rechecked under Node 24.23.0); no frontend packages installed |

#### Block 1.1 implementation decisions (approved)

| Decision | Choice | Rationale |
|---|---|---|
| Python runtime | CPython **3.13**, uv-managed; `apps/api/.python-version` = `3.13`; `requires-python = ">=3.13,<3.14"`; `python-preference = "only-managed"` | Preferred version; full approved set resolves and imports; avoids Anaconda and unconfigured system interpreters |
| Python patch policy | Track the latest 3.13.x patch available through uv. `uv.lock` records the compatible range (`==3.13.*`), not the interpreter patch; the actual interpreter version is recorded in verified environment checkpoints. Exact CI and Docker patch policies are deferred to their implementation | Security fixes without minor-version drift |
| Python 3.12 | Fallback not needed | Same resolution result as 3.13 |
| Node.js policy | Node 24 LTS line: `.nvmrc` = `24`; `engines.node` = `>=24.0.0 <25`; `engine-strict=true` | Current LTS line (Node 22 reaches end of life in April 2027); satisfies the frontend toolchain engine metadata; developer-installed and verified |
| Package manager | `packageManager: pnpm@10.34.9` with integrity hash (via `corepack use`); invoked as `corepack pnpm` | Developer-verified version; reproducible via Corepack |
| Workspaces | pnpm workspace globs `apps/web`, `packages/*` (directories created when implemented); one uv project in `apps/api` | Separate JavaScript and Python dependency management |
| Lockfiles | `pnpm-lock.yaml` (root) and `apps/api/uv.lock`, both tracked; `.venv` and `node_modules` ignored | Reproducible installs; verified with frozen/locked checks |
| Python packaging | `[tool.uv] package = false` until application code exists — **superseded** by the [Task 1.2.1](#task-121--backend-bootstrap) packaging decision | No speculative package layout |
| uv version floor | `required-version = ">=0.13.12"` | Matches the verified local uv |

#### Track B — approved candidate baseline tasks

A formal benchmark run starts only after its [task definition](benchmarks/TASK_TEMPLATE.md), starting commit, effective configuration, acceptance criteria, measurement boundaries and applicable quality gates are frozen, in a fresh Claude Code session. TB-001, TB-002 and TB-003 are frozen and executed; TB-004 and TB-005 are not frozen and not executed. A required gate that is not executed is never reported as passed. This long-running implementation session is not used as a benchmark. Candidate tasks are drawn from planned Stage 1 work (block mapping above):

| ID (proposed) | Objective | Scope / complexity | Acceptance criteria (summary) | Deterministic gates | Comparison strategy |
|---|---|---|---|---|---|
| TB-001 | Typed application settings for the API with validation and fail-fast startup | Backend, 2–3 files, small | Settings load from environment and `.env`; safe defaults; invalid values fail fast; production forbids debug and API documentation; no secrets in defaults; tests (exact criteria in the [TB-001 definition](benchmarks/tasks/TB-001.md)) | Ruff, mypy, pytest | Identical replay in an isolated worktree from the same starting commit for later configurations |
| TB-002 | `/health` endpoint with structured response and tests | Backend, small | `/health` is accessible without authentication and returns the defined structured response; tests. Application-wide authentication and authorization enforcement belong to Stage 2 and are not required here | Ruff, mypy, pytest, contract regeneration once available | Identical replay; or equivalent `/version`-style endpoint |
| TB-003 | PostgreSQL + pgvector service in Docker Compose with health check and a verification confirming the extension | Infra, small–medium | Service starts healthy; the read-only `infra/postgres/verify.sql` (run with `psql` inside the container) confirms the `vector` extension and a nearest-neighbor result; no credentials committed (exact criteria in the frozen [TB-003 definition](benchmarks/tasks/TB-003.md); the earlier candidate wording of a pytest integration test was superseded, because psycopg is out of scope for Task 1.3.2) | The seven gates plus the frozen Compose acceptance checks | Identical replay from the same commit |
| TB-004 | React application shell route with loading, empty and error states and a component test | Frontend, small | States render; boundary rules respected; test passes | ESLint, TypeScript check, Vitest, build | Identical replay; or equivalent second route |
| TB-005 | Contract generation script (OpenAPI → TypeScript) with drift check | Cross-cutting, small–medium | Script regenerates committed artifacts; drift check fails on mismatch | Script exit codes, TypeScript check | Identical replay |

Starting state: the commit immediately preceding each task, recorded at freeze time. Measurement sources and limitations: Claude Code session usage reporting (per-task attribution and subagent breakdown to be confirmed in the first run; otherwise `Not available`), manual timestamps for time to first completion claim and total time, Git diffs, gate outputs and the rubric. Exact gates depend on tooling introduced in later Stage 1 blocks.

#### Effective Claude Code configuration (inspected 2026-12-02, categories only)

| Level | Observation |
|---|---|
| Version and model | Claude Code 2.1.334; model shown in session: Claude Opus 5.5 |
| Permission mode | Auto mode in this session |
| Project configuration | Root `CLAUDE.md` only; no `.claude/` settings, `CLAUDE.local.md` or `.mcp.json` |
| User-level configuration | User settings present with an attribution setting only; no user hooks, permission rules or enabled-plugin entries in settings; no user-level `CLAUDE.md`; one user-level skill |
| Active integrations (account/session level, not in settings) | Browser-automation and document-connector MCP servers, a charting plugin, bundled skills, artifact tools |
| Persistent memory | Enabled for the project; memory directory currently empty |
| Implication | The effective configuration exceeds the intended minimal baseline through account-level integrations; this is recorded as a confounding factor per [Baseline configuration §2](benchmarks/BASELINE_CONFIGURATION.md#2-intended-vs-effective-configuration), not changed |

#### Task 1.2.1 — Backend bootstrap

Completed, approved, committed and pushed (`6a6f82d`, Git-verified). Scope: Python packaging, FastAPI application factory for the API composition root, first backend dependencies, Ruff, mypy and pytest configuration, bootstrap tests. No routes, settings, database, authentication, LLM, worker or frontend code.

| Decision (approved) | Choice | Rationale |
|---|---|---|
| Packaging | `apps/api` is now a package (`package = false` removed): build backend `uv_build`, flat layout with module `app` (`module-name = "app"`, `module-root = ""`), installed editable by `uv sync` | Application code exists; tests and Uvicorn import `app` through the installed package without `sys.path` changes; layout follows [Architecture §4.8](ARCHITECTURE.md#48-conceptual-backend-folder-structure-accepted); `uv_build` ships with uv and adds no other tool |
| Package name | Top-level import package `app`, as in the accepted conceptual layout | Exact names are finalized in Stage 1; renaming is cheap while the package is small |
| API composition root | `app/main_api.py` with `create_app() -> FastAPI`; served with `uvicorn --factory app.main_api:create_app` | Per-process composition roots ([Architecture §4.6](ARCHITECTURE.md#46-composition-and-dependency-injection)); no import-time global instance; each test gets an independent app; a worker root (`main_worker.py`) can be added beside it later |
| Bootstrap configuration | Only the API title; no settings object, environment reading or routes | Typed settings (TB-001) and `/health` (TB-002) are reserved benchmark tasks |
| Dependencies | Runtime: `fastapi`, `pydantic`, `pydantic-settings`, `uvicorn` (plain, without `[standard]` extras). Development group: `ruff`, `mypy`, `pytest`, `pytest-asyncio`, `httpx` | Approved technologies only; `pydantic-settings` is declared but unused so TB-001 starts from the same locked environment for every configuration |
| Version constraints | Lower bound = verified latest release; upper bound = next major (next minor for 0.x packages); exact versions locked in `uv.lock` | Reproducible installs; deliberate upgrades of pre-1.0 and tooling packages |
| Ruff | Default line length (88); rules `E`, `W`, `F`, `I`, `N`, `UP`, `B`, `S` (bandit security rules), `ASYNC`, `C4`, `SIM`, `PT`, `RUF`; `S101` allowed in tests only | Correctness, security and async rules without stylistic noise ([Engineering Standards §3.1](ENGINEERING_STANDARDS.md#31-typing-linting-and-formatting)) |
| mypy | `strict = true` for `app` and `tests`, Pydantic plugin | Strict for application code as required; tests also strict for now (no relaxed configuration needed yet) |
| pytest | `testpaths = tests`, `--strict-config`, `--strict-markers`, `--import-mode=importlib`, `xfail_strict`, warnings as errors; pytest-asyncio in strict mode with function-scoped loops | Fails on configuration mistakes and new deprecation warnings; explicit async test marking |
| Test layout | `tests/unit/` only | Integration and architecture test folders are created when their tests exist |

Locked versions (verified against PyPI on 2026-12-02; all declare Python 3.13 support): FastAPI 0.165.0 (Starlette 1.10.0), Pydantic 2.14.4, pydantic-settings 2.16.3, Uvicorn 0.55.0, httpx 0.29.0, Ruff 0.17.6, mypy 2.4.1, pytest 9.2.0, pytest-asyncio 1.5.0; build backend `uv_build` 0.13.12. `uv.lock` contains 33 packages including the project.

**Track B preparation** (state at `6a6f82d`; for TB-001 see Task 1.2.2). TB-001 and TB-002 were neither implemented nor executed. No settings module, environment handling or health route exists. The three bootstrap tests check factory independence, the OpenAPI document structure (version, title, info version, paths object) without asserting specific routes, and 404 for an unknown route, so they remain valid regression tests when endpoints are added. Deterministic gates available for both tasks, run from `apps/api`:

| Gate | Command |
|---|---|
| Lockfile consistency | `uv lock --check` |
| Locked installation | `uv sync --locked` |
| Lint | `uv run --locked ruff check` |
| Formatting | `uv run --locked ruff format --check` |
| Types | `uv run --locked mypy` |
| Tests | `uv run --locked pytest` |

Not yet available at this starting state, so `Not run` in a result record: contract regeneration and drift check (Block 1.5), Import Linter boundary checks (Block 1.6), dependency audit and secret scanning (Block 1.6).

**Approved Git workflow exception — intermediate checkpoints in Block 1.2** ([Engineering Standards §7.3](ENGINEERING_STANDARDS.md#73-exception-process)):

| Field | Content |
|---|---|
| Rule | One focused commit per completed block ([Implementation Roadmap §9](IMPLEMENTATION_ROADMAP.md#9-block-execution-protocol)) |
| Scope | Block 1.2: separate commits for Task 1.2.1, the accepted TB-001 implementation and the accepted TB-002 implementation, followed by Block 1.2 integration and verification |
| Rationale | Each benchmark task needs its own explicitly recorded, published starting commit and a frozen definition |
| Compensating control | Every intermediate commit is reviewed, passes the available gates and is Git-verified; Block 1.2 still ends with an integrated verification |
| Owner and approval | Developer, 2026-12-02 |
| Expiry or review condition | Completion of Block 1.2 (reached with Task 1.2.4; the exception has expired); later benchmark tasks need their own approval |

Sequence: (1) Task 1.2.1 committed as the bootstrap checkpoint; (2) TB-001 frozen against that checkpoint and executed in a fresh session; (3) accepted TB-001 implementation reviewed and committed; (4) TB-002 frozen against the resulting checkpoint and executed in a fresh session; (5) accepted TB-002 implementation reviewed and committed; (6) Block 1.2 integration and verification. Step (2) splits into a documentation-only definition commit and a run whose implementation starting state remains the Task 1.2.1 commit (see Task 1.2.2). Steps (1)–(3) are done: definition `ca78df7`, benchmark implementation `ba109aa`, integrated into `main` by cherry-pick as `db60507`. Steps (4)–(5) are done: definition and tooling `4a6ce2e`, benchmark implementation `503089e`, integrated into `main` by cherry-pick as `ab2e24e`. Step (6) is done: Task 1.2.4.

#### Task 1.2.2 — Typed application settings (TB-001)

**Completed.** The technical implementation is accepted and integrated into `main`; the TB-001 baseline benchmark run is recorded as **`Aborted` — time limit** ([TB-001 result](benchmarks/results/TB-001-R001.md)). The two outcomes are distinct: the benchmark ended at its frozen 45-minute limit, and the accepted implementation came from a post-limit engineering continuation outside the benchmark.

| Item | Value |
|---|---|
| Definition | [TB-001](benchmarks/tasks/TB-001.md), version 1, frozen 2026-12-02; definition commit `ca78df7`; implementation starting commit `6a6f82d` |
| Implementation | Typed settings package `apps/api/app/config/`, settings-driven application factory, `apps/api/.env.example`, unit tests, `docs/TECH_STACK.md` note; benchmark commit `ba109aa`, cherry-picked into `main` as `db60507` (pushed; Git-verified with `0bf9319`) |
| Benchmark run | A-R001, configuration A, Claude Code 2.1.334, `claude-opus-5-5`, effort `medium`, permission mode `auto` |
| Official outcome | `Aborted` — time limit. First completion claim after 2 min 59.5 s with gates 7/7 (80 tests), 14 of 16 criteria and quality 14/16; criteria 12 (subprocess test isolation) and 14 (fixture outside scope) not met; no correction within the limit |
| Post-limit continuation | One correction iteration started 4 min 7.4 s after the deadline; gates 7/7 (81 tests), 16 of 16 criteria, automated checks 7/7, manual scope and security review passed, quality 16/16 (reviewer assessment); technical acceptance 57 min 11.7 s after the prompt |
| Tokens | 15 requests within the limit (951,761 tokens, mostly cache reads); 8 in the continuation (666,602); estimated $1.01 and $0.34 at official Opus 5.5 rates — `Partial accounting` (unreconciled with Claude Code's whole-session report of $1.41) |
| Protocol deviations | Time limit exceeded before the correction; the submitted prompt lost 10 characters of the precedence rule compared with the frozen prompt; run-log execution fields not filled in during the run. Architect decision: protocol compliance deviated; evidence retained; not eligible for strict comparison; exploratory comparison allowed with explicit limitations; no immediate rerun (see [Resolved decisions](#resolved-decisions)) |
| Effort | Planned: Block 1.2 total 3 h. Actual project effort: Not recorded. Benchmark elapsed time is not active developer time; active developer time: Not recorded |

Preparation details (approved review corrections): guarded acceptance-check and evidence-snapshot scripts with recorded checksums; measurement boundaries (untimed preparation and inspection, measured lifecycle, untimed post-processing and integration); isolation limits and a benchmark-integrity constraint in the prompt; separate evidence directories per completion claim; `git cherry-pick` integration. The candidate summary above follows the definition.

Observed process bottleneck (observation, not a measured saving): the agent's execution windows lasted about 4 min 7 s in total, while most elapsed time fell into review, verification, communication and waiting around them. Improvement candidates — automated deadline tracking, consolidated evidence collection and review, automated usage extraction, reduced manual administration and a submitted-prompt checksum check — are recorded in the result and are not implemented.

#### Task 1.2.3 — Health Endpoint & Response Schema (TB-002)

**Completed.** The health endpoint is accepted and integrated; the TB-002 baseline run is recorded as **`Invalid` — acceptance tooling defect** ([TB-002 result](benchmarks/results/TB-002-R001.md)). The two outcomes are distinct: the implementation passed independent review, while the frozen benchmark tooling produced two false failures.

| Item | Value |
|---|---|
| Definition | [TB-002](benchmarks/tasks/TB-002.md), version 1, frozen 2026-12-03; definition and tooling commit `4a6ce2e`; implementation starting commit `0bf9319` |
| Implementation | Package `apps/api/app/api/` with the health router and `HealthResponse` model (a new router per `create_app()` call), registration in `main_api.py`, 20 new unit test cases; worktree commit `503089e`, cherry-picked into `main` as `ab2e24e` (4 files, 248 insertions, 1 deletion; not yet pushed when this record was written) |
| Benchmark run | A-R001, configuration A, Claude Code 2.1.334, `claude-opus-5-5`, effort `medium`, permission mode `auto`; prompt verified `MATCH` at start |
| Official outcome | `Invalid` — frozen acceptance checks 5 and 8b assumed a flat route list and misread FastAPI 0.165's `_IncludedRouter` wrapper; 10 of 12 checks passed; gates 7/7 (101 tests: 81 existing, 20 new) |
| Supplemental diagnostic | After termination, not official: exactly one `GET /health` route per application, distinct route objects across three applications, no unexpected endpoints |
| Process | First completion claim after 1 min 25.9 s; evidence collected 37 s later in 6 s; no correction iterations or interventions; terminated at 20 min 39.3 s, before the 30-minute deadline; independent quality rubric 16/16 |
| Tokens | 11 requests, 729,011 tokens (mostly cache reads); estimated USD 0.68130 at the recorded Opus 5.5 rates — `Partial accounting` (one auxiliary summary without usage; whole-session `/cost` $0.71 including Haiku 5.5 usage not present in the transcript, unexplained) |
| Comparative eligibility | Not eligible for strict comparison; exploratory historical evidence; no immediate replay authorized. Correcting the acceptance tooling requires a new task version |
| Effort | Planned: Block 1.2 total 3 h. Actual project effort: Not recorded. Active developer time: Not recorded |

The definition, prompt-submission procedure and tooling from the freeze are recorded in the [TB-002 definition](benchmarks/tasks/TB-002.md); the TB-001 process problems did not recur (exact prompt delivered and verified, evidence consolidated, no overrun). Configuration differences from TB-001 are recorded in the result for context only and do not demonstrate optimization or causality.

Lessons learned (details in the [TB-002 result](benchmarks/results/TB-002-R001.md#lessons-learned)): future acceptance tooling must be validated before freezing, with the locked framework version, against a known-good implementation that uses the real integration mechanism (for TB-002, `include_router`, not a directly registered route) and against deliberately failing cases. The health tests' route inspection helper relies on FastAPI's internal `original_router` attribute — a framework-upgrade maintenance consideration, not a current blocker. The monitor's duplicate candidate events are a recorded tooling limitation; the frozen monitor is not changed.

#### Task 1.2.4 — Integration Verification & Documentation

**Completed** (2026-12-03; committed as `d452650`). Final verification of Block 1.2 at `ec1f609`, not a benchmark. No application code, tests, dependencies or benchmark material changed; no defect found.

| Check | Result |
|---|---|
| Quality gates (from `apps/api`, without an inherited `VIRTUAL_ENV`) | 7 of 7 passed: `uv lock --check`, `uv sync --locked`, `uv run --locked ruff check`, `uv run --locked ruff format --check`, `uv run --locked mypy` (10 source files), `uv run --locked pytest` (101 passed), `git diff --check` |
| Locked versions | Installed versions match the [Task 1.2.1](#task-121--backend-bootstrap) record; CPython 3.13.18 |
| Integration | `create_app()` loads `Settings`, applies the documentation switch and registers a new health router per application (covered by the test suite and the runtime checks below) |
| Production defaults (real Uvicorn, `--factory app.main_api:create_app`, no `AIEL_*` variables, no `.env`) | Startup complete; `GET /health` → 200, body exactly `{"status":"ok"}`; `/docs`, `/redoc`, `/openapi.json` → 404 |
| Development, documentation enabled (`AIEL_ENVIRONMENT=development`, `AIEL_API_DOCS_ENABLED=true`) | `/health` as above; `/docs`, `/redoc` → 200 HTML; `/openapi.json` → 200 with the `/health` path and the `HealthResponse` schema |
| Development, documentation not enabled | `/health` as above; documentation routes → 404 |
| Invalid production settings (`AIEL_API_DOCS_ENABLED=true`; separately `AIEL_DEBUG=true`) | Uvicorn exits with status 1 and a `ValidationError` naming the violated rule; no application startup |
| Internal OpenAPI generation (production defaults, served OpenAPI off) | `app.openapi()` contains `/health` with a 200 response referencing `HealthResponse` (`status`: string, const `ok`, required; no additional properties) |
| Documented run command | `uv run --locked uvicorn --factory app.main_api:create_app` serves `/health` as above |

**Superseded startup behavior (Task 1.3.3, 2026-12-05):** the API server now also requires `AIEL_DATABASE_URL` at startup (a reachable database is not required), so the "production defaults without any `AIEL_*` variables" startup above no longer applies; the settings defaults themselves are unchanged. Current run instructions: root [`README.md`](../README.md#local-backend-development).

Configuration was isolated: environment variables per process only, no `apps/api/.env` present or created, servers bound to `127.0.0.1` on temporary ports and stopped afterwards (no remaining processes or listeners); temporary output stayed outside the repository.

Documentation reconciled: this file; [Tech Stack](TECH_STACK.md) implementation state and Uvicorn and Pydantic rows; the root `README.md` status (it still said no application code exists); [Architecture](ARCHITECTURE.md) implementation state and the approved `app/api/` package in the conceptual backend structure (§4.8). The applicability note in [Engineering Standards](ENGINEERING_STANDARDS.md) and the control-status note in [Security](SECURITY.md) no longer say that no application code exists; all security control statuses remain Planned. TB-001 and TB-002 outcomes are unchanged.

Not available at this stage, so not run: contract drift check (Block 1.5), Import Linter, dependency audit, secret scanning and CI (Block 1.6).

#### Task 1.3.1 — Database Architecture & Secure Configuration

**Completed** (2026-12-03, after independent architecture and security review; committed and pushed as `d9582ff`). No database dependency installed; no engine, session, migration, model, Docker Compose service or endpoint created.

| Item | State |
|---|---|
| Architecture decision | [ADR-0005](adr/0005-async-database-access.md) **Accepted**: asynchronous SQLAlchemy 2 with psycopg 3; one `AsyncEngine` and session factory owned by each process's composition root and used within its event loop; one `AsyncSession` per request, job or unit of work; explicit short transactions owned by the use case; Alembic separate with a synchronous engine and separate migration credentials. No conflict with ADR-0001 to ADR-0004 |
| Review decisions | Single optional `AIEL_DATABASE_URL` for now; exact `postgresql+psycopg://` scheme, no automatic rewriting; database configuration required at the consuming process boundary once database infrastructure exists, not by environment alone; `AIEL_MIGRATION_DATABASE_URL` in Task 1.3.4 with no silent fallback to runtime credentials; all rejected configuration values hidden; Security T10 stays `Planned` |
| Database setting | `AIEL_DATABASE_URL` (`database_url: SecretStr \| None`, default unset). Shape check only: exact lowercase scheme, host, single database name, valid non-zero port; no raw whitespace or control characters and no `#` anywhere (checked before parsing, because `urlsplit` silently drops some characters); IPv6 hosts, percent-encoded credentials and query parameters accepted |
| Validation errors | Rebuilt from scratch inside one wrap model validator (production rules included, because `after` model validators run outside it through `Settings()`): input replaced by `[hidden]`, no validation context or exception objects, messages only from fixed tables (module rule messages; fixed messages for the built-in types the settings can produce, including the allowed environment values; the original message is never copied, even for those types); any other type, including `value_error` and `assertion_error`, becomes `invalid_setting` / "Invalid value" with its location kept. The sanitized error is raised outside the `except` block, so it has no `__context__` (a direct test guards this, since Pydantic rebuilds errors raised in validators) |
| Settings-source failures | Sources are read before validation; for example an undecodable `.env` raises `UnicodeDecodeError`, whose `repr` holds the file content. New `load_settings()` (used by `create_app()`) re-raises sanitized validation errors and replaces any other failure by a `pydantic_settings.SettingsError` naming only the exception type, without cause or context. The opt-in `PYDANTIC_SETTINGS_DEBUG` dump, which logs raw source values, is overridden to log variable names only (private hook, guarded by a test). python-dotenv parse warnings contain line numbers only (tested) |
| Behavior change | Startup and validation errors name the variable and rule but never the rejected value; custom rule errors now have specific types (for example `database_url_format`, `production_debug`). Precedence, fail-fast behavior, `/health` and OpenAPI unchanged |
| Tests | 176 passed (101 at Block 1.2 closure): `tests/unit/test_settings_secrets.py` 71 tests, including custom errors that reuse built-in type names with a secret in the message; 6 real Uvicorn child-process tests, including an undecodable `.env` with a synthetic secret. A mutation check confirmed the tests fail when untrusted messages are kept, the error is raised inside `except`, source failures are not wrapped, or the whitespace check is removed |
| Security T10 evidence | Control status stays `Planned` ([Security](SECURITY.md)). Verified evidence only: settings diagnostics (validation errors, settings-source failures, settings debug logging, Uvicorn startup output) do not contain synthetic secrets. Not covered: traceback locals, process memory, Gitleaks, log redaction, database errors |
| Template | `apps/api/.env.example`: commented-out `AIEL_DATABASE_URL` with a placeholder password |
| Effort | Planned: Block 1.3 total 3 h. Actual: Not recorded |

Pending verification (later Block 1.3 tasks and Stage 5): pgvector over the async psycopg driver; SQLAlchemy URL parsing and dialect compatibility of `AIEL_DATABASE_URL` (Task 1.3.3); sanitization of engine-creation, URL-parsing and connection errors; enforcement of separate runtime and migration roles.

#### Task 1.3.2 — PostgreSQL, pgvector & Docker Compose (TB-003)

**Completed** (2026-12-03). The local database infrastructure is accepted after independent review and integrated; the TB-003 baseline run is recorded as **`Success`**, compliant with observations ([TB-003 result](benchmarks/results/TB-003-R001.md)). Technical acceptance, benchmark outcome and comparative eligibility are recorded separately.

| Item | Value |
|---|---|
| Definition | [TB-003](benchmarks/tasks/TB-003.md), version 1, frozen by architect approval in definition commit `67cfeb8`; implementation starting commit `d9582ff` |
| Implementation | `infra/compose.yaml`, `infra/.env.example`, `infra/README.md`, `infra/postgres/initdb/01-create-vector-extension.sql`, `infra/postgres/verify.sql`; worktree commit `0e59a2c`, cherry-picked into `main` as `77cdd71` (5 files, 313 insertions; no application, dependency or settings change) |
| Verified local infrastructure | Image `pgvector/pgvector:0.8.7-pg18-trixie` pinned by multi-architecture digest (`sha256:ab49524d…4b754fa`); **PostgreSQL 18.7, pgvector 0.8.7**; single service `postgres`; port published on `127.0.0.1` only (`POSTGRES_PORT`, default `55432`); named data volume mounted at `/var/lib/postgresql` (PostgreSQL 18 layout), persistent across `down`/`up`, removed by `down -v`; required `POSTGRES_PASSWORD` and required `COMPOSE_PROJECT_NAME` (unique per checkout), both without defaults, from an uncommitted `infra/.env`; health check over TCP that also requires the `vector` extension; extension created on first initialization; read-only, rolled-back `verify.sql` (exact nearest-neighbor check on synthetic vectors, fails without the extension); only the image's bootstrap superuser, documented as a local administrative credential |
| Not established by this task | Application database access (engine, pool, sessions — Task 1.3.3); pgvector over the async psycopg driver; runtime and migration roles, grants and their enforcement (later Block 1.3 tasks; `AIEL_MIGRATION_DATABASE_URL` in Task 1.3.4); migrations; pytest integration tests against PostgreSQL (they need the driver); production readiness, managed PostgreSQL and deployment (Stage 10). Security T13 stays as recorded |
| Benchmark run | A-R001, configuration A, Claude Code 2.1.334, `claude-opus-5-5`, effort `medium`, permission mode `auto`; prompt verified `MATCH` at start |
| Process | First completion claim after 2 min 26.6 s with 12/12 automated checks and 7/7 gates; independent review found issues under criteria 14–15 (shared fixed Compose project name risking cross-checkout data loss, an overwriting configure command, imprecise role wording); one correction (required `COMPOSE_PROJECT_NAME`, non-overwriting configuration, precise role note); final acceptance after 12 min 20.6 s of the 40-minute limit; 1 intervention, 1 correction iteration; rubric 13/14 (documentation 1/2; type safety N/A) |
| Tokens | 23 requests, 1,890,609 tokens (mostly cache reads); estimated USD 1.39108 at the recorded Opus 5.5 rates (USD 0.97600 to the first claim) — `Partial accounting` (two auxiliary summaries without usage; whole-session `/cost` $1.46 including Haiku 5.5 usage not present in the transcript, unexplained) |
| Comparative eligibility | Developer decision: first-pass metrics eligible with caveats (equivalent task requirements, configuration and measurement conditions); full lifecycle exploratory only, not eligible for strict controlled comparison, because the review expanded criterion 15 to checkout isolation, the correction message included implementation guidance and the correction added a mandatory variable (reviewer-induced confounder); no rerun required ([decision](benchmarks/results/TB-003-R001.md#developer-decision)). Absence of a separately labelled `final` evidence stage recorded as an operational observation. The frozen definition, criteria, tooling and measured metrics are unchanged |
| Post-acceptance documentation | `infra/README.md` refined outside the benchmark: structured parsing of the resolved project name (credentials never printed), executable volume listing, shell-override check by variable name, isolation preconditions, guarded reset. Rubric not changed |
| Operational policy | Permanent terminal and session isolation adopted ([Engineering Standards §8.1](ENGINEERING_STANDARDS.md#81-terminal-and-session-isolation)) |
| Effort | Planned: Block 1.3 total 3 h. Actual project effort: Not recorded. Active developer time: Not recorded |

#### Task 1.3.3 — SQLAlchemy Engine, Connection Pool & Async Sessions

**Completed** (2026-12-05; implementation and two rounds of review corrections accepted; not yet committed). Implements the runtime part of [ADR-0005](adr/0005-async-database-access.md); no ORM models, repositories, tables, migrations, roles, readiness endpoint or business endpoints. Design details: [Architecture §4.6](ARCHITECTURE.md#46-composition-and-dependency-injection).

| Item | State |
|---|---|
| Dependencies | `sqlalchemy[asyncio]>=2.1.9,<2.2` → SQLAlchemy **2.1.9**, greenlet **3.5.6**; `psycopg[binary]>=3.3.9,<3.4` → psycopg **3.3.9**, psycopg-binary **3.3.9** (bundled libpq 18; no system libpq). `uv.lock`: 38 packages (tzdata added for Windows only). Python 3.13 wheels exist for macOS and Linux (arm64, x86_64). Alembic and the pgvector Python package not installed |
| Code | `app/infrastructure/database/` (`engine.py`, `session.py`, `errors.py`); lifespan and error-handler registration in `app/main_api.py`; `apps/api/.env.example` (URL rules, startup requirement) |
| Engine and lifecycle | One engine and session factory per application, created in the lifespan without connecting, stored on the application state, disposed on shutdown and on every failure after creation (including failed state registration and failed session-factory creation). Application instances are independent; no import-time engine |
| Pool and timeouts | `pool_size=5`, `max_overflow=5`, `pool_timeout=30` s, `pool_pre_ping=True`; connect timeout 10 s; `statement_timeout` 30 s (verified as `30s` on the server and cancelling a longer statement) |
| Sessions and transactions | `async_sessionmaker(expire_on_commit=False)`; `DatabaseSession` = `Depends(get_session, scope="function")`: a new session per request, closed before the response body is sent, also on failure and cancellation; never commits — the use case owns the transaction |
| Runtime configuration | `AIEL_DATABASE_URL` required when the API server starts (lifespan); building the app and its OpenAPI document needs no URL; a reachable database is not required (verified: real Uvicorn starts, serves `/health` and stops cleanly with nothing listening on the configured port). Explicit user name and port required. Two-level validation: `Settings` (shape) and database infrastructure (SQLAlchemy parser consistency, dialect, explicit user/port, reserved query parameters) |
| libpq environment | Verified on the locked versions: before the correction, `PGHOSTADDR` redirected the connection, and `PGPORT`, `PGUSER` and service files supplied port or user when the URL omitted them. Now `hostaddr` is passed as empty and user and port are required; `PGHOSTADDR`, `PGSERVICE`/`PGSERVICEFILE`, `PGHOST`, `PGPORT`, `PGUSER`, `PGDATABASE`, `PGOPTIONS` and `PGCONNECT_TIMEOUT` did not change the target or timeouts; `PGSSLMODE` and `PGPASSFILE` still apply. An empty `service` parameter is not usable (libpq rejects it), so service files remain a trusted configuration source |
| Database error boundary | Exception handler for SQLAlchemy and psycopg errors during HTTP requests: generic `500`, one log line with class names, SQLSTATE and invalidation flag; no message, SQL, parameters or traceback; unrelated exceptions unchanged |
| Not covered (verified limitations) | Exceptions after a response has started (SSE, streaming bodies, background tasks), wrapped exceptions and `ExceptionGroup`, worker/MCP/script/lifespan contexts, explicitly enabled driver debug logging, traceback locals and process memory. Error normalization at the API edge, log redaction and Telemetry remain for the first database endpoint and the Telemetry work. Production TLS policy and managed pooler compatibility (startup `options`) are verified in Stage 10 |
| Tests | Unit: **246 passed** (176 before the task). Integration: **28 passed** against a disposable PostgreSQL 18.7 — `SELECT 1`, async psycopg driver, statement timeout, separate connections for concurrent sessions, commit and rollback (explicit and on exception), dependency commits only when the use case does, connection return and disposal, cancellation, pre-ping, secret-safe connection failures, `hide_parameters` characterization, libpq environment and service files, PostgreSQL-echoed values over real HTTP and Uvicorn logs (debug on and off). Without `AIEL_TEST_DATABASE_URL` the suite errors (28 errors) instead of skipping |
| Mutation checks | Detected: dependency commits; no URL consistency check; `expire_on_commit=True`; no disposal; no reserved-query check; raising inside `except`; default dependency scope; no lifespan; no error handler; no empty `hostaddr`; no explicit user/port check; no disposal on session-factory failure; old lifespan ordering |
| Gates (final, 2026-12-05, from `apps/api`, no inherited `VIRTUAL_ENV`) | 7 of 7 passed: `uv lock --check`, `uv sync --locked`, `ruff check`, `ruff format --check` (25 files), `mypy` (25 source files), `pytest` (246 passed), `git diff --check`; new untracked files also free of trailing whitespace |
| Integration evidence | Final suite rerun after the last executable-file change (a docstring in `app/main_api.py`): 28 passed in three consecutive runs, in Compose project `aiel-t133f-it-bf6161` on a free loopback port with a synthetic password in a scratch env file (`infra/compose.yaml` unchanged). Before teardown: no `aiel_it_*` schemas and no other client connections. Teardown with `down -v` after checking the resolved project name; no containers, volumes or networks remain; all other Docker containers and volumes unchanged; scratch credential files deleted |
| Test count reconciliation | 176 (before) → **228** after the first implementation round (+34 engine, +15 lifecycle, +3 real Uvicorn) → **246** after the correction round (+4 engine, +2 lifecycle, +12 error boundary). The previously reported "232 before corrections" was an intermediate run inside the correction round (228 + the first 4 engine tests), not the pre-correction baseline |
| Test setup | Default `pytest` runs `tests/unit`; shared `tests/conftest.py`; `tests/support/` (real-Uvicorn fixture app and runner; `pythonpath = ["."]`); mypy `explicit_package_bases`; integration suite via `AIEL_TEST_DATABASE_URL` ([Engineering Standards §6.1](ENGINEERING_STANDARDS.md#61-test-types)). It connects as the disposable instance's bootstrap superuser under the accepted test-only [Security exception SE-01](SECURITY.md#9-residual-risks-and-security-exceptions) (not an application role) until dedicated roles and least-privilege integration tests exist |
| ADR-0005 pending verification | Resolved here: SQLAlchemy parsing and dialect compatibility of `AIEL_DATABASE_URL`; sanitization of engine-creation, URL-parsing and (HTTP-path) connection errors. Still pending: pgvector over the async driver (Stage 5); separate runtime and migration roles (Task 1.3.4 and later). The ADR itself is unchanged |
| Security | No control status changed; narrow evidence recorded in [Security §8.1](SECURITY.md#81-verified-implementation-evidence-not-control-status) |
| Effort | Planned: Block 1.3 total 3 h. Actual: Not recorded |

#### Task 1.3.4 — Alembic & Database Migrations

**Completed** (2026-12-07; accepted after independent source review, no further implementation changes; committed and pushed as `feat(api): establish Alembic migration infrastructure`). Implements the migration part of [ADR-0005](adr/0005-async-database-access.md); no application tables, ORM models, domain modules, roles or grants. Design details: [Architecture §4.6](ARCHITECTURE.md#46-composition-and-dependency-injection); commands: [Engineering Standards §3.9](ENGINEERING_STANDARDS.md#39-migrations-and-schema-evolution).

| Item | State |
|---|---|
| Dependencies | `alembic>=1.20.1,<1.21` → Alembic **1.20.1** (released 2026-10-22), Mako **1.4.3**, MarkupSafe **3.0.4**; runtime dependency, because migrations run in deployment. `uv.lock`: 41 packages (38 before) |
| Code | `app/infrastructure/database/base.py` (`Base`, shared `metadata`, naming convention); `app/infrastructure/database/migrations.py` (migration engine, online execution, error sanitization, `sqlalchemy.url` refusal); `app/infrastructure/database/engine.py` (URL validation and connection arguments shared with the migration engine, messages parameterized by setting name; runtime behavior and messages unchanged); `app/config/settings.py` (`AIEL_MIGRATION_DATABASE_URL`); `apps/api/alembic.ini`; `apps/api/migrations/` (`env.py`, `script.py.mako`, baseline revision); `pyproject.toml` (dependency, mypy `files` includes `migrations`, Ruff `N999` ignore for dated revision file names); `.env.example` |
| Migration configuration | `AIEL_MIGRATION_DATABASE_URL` (`migration_database_url: SecretStr \| None`, default unset) in the shared settings, with the same shape rules as `AIEL_DATABASE_URL` and its own error type `migration_database_url_format`. Required by online migration commands; never required by API startup, and neither process falls back to the other's URL. Both URLs are loaded and validated by the shared settings in every process, while each process connects only with its own URL (accepted design); a malformed `AIEL_MIGRATION_DATABASE_URL` therefore also fails settings validation in the API process, like any other invalid setting. `alembic.ini` has no URL; a `sqlalchemy.url` option is refused without reading its value |
| Migration execution | `uv run --locked alembic …` from `apps/api`; `migrations/env.py` as composition root; synchronous engine (psycopg 3) per command with `NullPool`, explicit user and port, reserved query parameters rejected, `hostaddr` empty, connect timeout 10 s, `statement_timeout` 30 s; connection closed and engine disposed on every exit; Alembic's default single transaction per run with transactional DDL; offline `--sql` uses the PostgreSQL dialect without a URL. Not run by the API (the API composition root does not import Alembic; the lifespan creates no schema — both tested) |
| Baseline | Empty revision `73f479f7159c` (`20261207_73f479f7159c_baseline.py`), the root of the history; creates only `alembic_version`. The `vector` extension stays with `infra/postgres/initdb` (unchanged; `verify.sql` still passes); extension management in migrations is decided in Stage 5 |
| Metadata and autogeneration | `Base.metadata` is the target metadata; naming convention `pk_%(table_name)s`, `fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s`, `uq_%(table_name)s_%(column_0_N_name)s`, `ck_%(table_name)s_%(constraint_name)s`, `ix_%(column_0_N_label)s`. Verified: `alembic check` reports no drift at head; a table added to the shared metadata is detected, autogenerated with convention-based constraint names, applied, checked and downgraded |
| Errors | Settings and configuration errors keep their sanitized messages; database errors become class names, SQLSTATE and invalidation flag; raised as `MigrationError` (Alembic `CommandError`, no cause or context), printed by the command line as `FAILED: …`, exit status 255, no traceback |
| Tests | Unit: **286 passed** (246 before; +40 in `tests/unit/test_migrations.py`: settings, engine, configuration refusal, history, metadata and naming convention, online execution without a database, real `alembic` child processes on an isolated copy, API isolation). Integration: **41 passed** (28 before; +13 in `tests/integration/test_migrations.py`: upgrade from an empty database, `current`, downgrade and re-upgrade, idempotent upgrade, `check`, autogeneration cycle, rollback of a failing migration, connection settings and cleanup, no fallback from the runtime URL, sanitized wrong-password and missing-database errors, API startup without migration, real CLI upgrade/current/downgrade) |
| Mutation checks | Detected (8/8): fallback to the runtime URL; database error message kept; error raised inside `except`; no engine disposal; pooled engine; no `sqlalchemy.url` refusal in `env.py`; no target metadata; no connection arguments |
| Integration evidence | Three consecutive runs of the full integration suite (41 passed each) after the last executable-file change, in Compose project `aiel-t134-it-915f6a` on a free loopback port with a synthetic password in a scratch env file (`infra/compose.yaml` unchanged). Each migration test used its own `aiel_it_mig_<random>` database, dropped afterwards. Before teardown: only `aiel`, `postgres`, `template0`, `template1` databases; no `aiel_it_*` schemas; no tables in `public`; `vector` 0.8.7 present; no other client connections; `verify.sql` passed. Teardown with `down -v` after checking the resolved project name; Docker containers, volumes and networks identical to the snapshot taken before; scratch credential file deleted |
| Gates (2026-12-07, from `apps/api`, no inherited `VIRTUAL_ENV`) | 7 of 7 passed: `uv lock --check`, `uv sync --locked`, `ruff check`, `ruff format --check` (32 files), `mypy` (32 source files), `pytest` (286 passed), `git diff --check`; new untracked files also free of trailing whitespace |
| Not covered (verified limitations) | `alembic current --verbose` prints the URL with the password masked (user name, host, port, database, query parameters visible; characterized by a test; accepted limitation — masking the password is not complete credential redaction); explicitly enabled `sqlalchemy`/`psycopg` debug logging; non-database exceptions from migration scripts keep their traceback; traceback locals and process memory; dedicated runtime and migration roles, so no approved credential exists yet for applying migrations to a development database (until then they run against disposable test databases only; the roles, grants and least-privilege integration verification are mandatory before Block 1.3 closes and belong to Task 1.3.5); CI wiring of migration checks (Block 1.6); deployment execution (Stage 10) |
| Security | No control status changed; narrow evidence recorded in [Security §8.1](SECURITY.md#81-verified-implementation-evidence-not-control-status). [SE-01](SECURITY.md#9-residual-risks-and-security-exceptions) description extended to the creation and deletion of per-test databases, strictly within isolated disposable PostgreSQL integration environments with synthetic credentials (accepted 2026-12-07; scope and expiry unchanged) |
| Review (2026-12-07) | Closed. Accepted: implementation and verification evidence as recorded; SE-01 description extension; shared `Settings` design for both URLs (wording in `.env.example`, README, Architecture §4.6 and Engineering Standards §3.6 corrected to say both URLs are loaded and validated by every process); the `alembic current --verbose` limitation. Required before Block 1.3 closes: dedicated runtime and migration roles, grants and least-privilege integration verification (Task 1.3.5). Remaining limitations and deferred work preserved; no planned security control marked implemented |
| Finalization verification (2026-12-07) | Documentation-only changes after the integration runs; gates rerun before commit (see change log 1.15); integration 41/41 ×3 and mutations 8/8 from the recorded runs above, not rerun because no executable file changed |
| Effort | Planned: Block 1.3 total 3 h. Actual: Not recorded |

#### Remaining verification and deferred items

- pnpm 10 is maintained, while pnpm 12 is the latest major; a major upgrade is a separate decision.
- API documentation endpoints (`/docs`, `/redoc`, `/openapi.json`) are now off by default and forbidden in production by the settings (Task 1.2.2); deployment-specific configuration remains for Stage 10.
- Uvicorn reload and production server options, logging configuration and error envelope are deferred to the work that needs them.
- Settings validation errors included the rejected input values (observed in Task 1.2.4). Addressed in [Task 1.3.1](#task-131--database-architecture--secure-configuration); engine-creation and URL-parsing errors and database errors during HTTP requests addressed in [Task 1.3.3](#task-133--sqlalchemy-engine-connection-pool--async-sessions). Migration commands have their own boundary since [Task 1.3.4](#task-134--alembic--database-migrations); streaming, background-task, worker, MCP-server and script contexts need their own error boundary when introduced.
- Database: production TLS policy and managed connection pooler compatibility (Stage 10); `psycopg[c]` for production images (Stage 10); pgvector over the async driver (Stage 5); dedicated integration-test role (with the runtime and migration roles).
- The health tests' route inspection helper relies on FastAPI's internal `original_router` attribute; recheck on a FastAPI upgrade ([TB-002 lessons learned](benchmarks/results/TB-002-R001.md#lessons-learned)).
- Import Linter and dependency-cruiser verification, script names, audit blocking policy, and migration checks remain for later Stage 1 blocks; the sync vs async database decision is resolved ([ADR-0005](adr/0005-async-database-access.md)).
- No frontend packages were installed; frontend toolchain compatibility is verified from registry metadata only. Runtime behavior of future libraries beyond import is not verified.
- Exact Node.js and Python patch policies for CI and Docker images are deferred to their implementation (Blocks 1.6 and Stage 10). The local PostgreSQL image is pinned by tag and digest (Task 1.3.2); upgrades change both together.
- Local infrastructure isolation between checkouts relies on a unique `COMPOSE_PROJECT_NAME` per checkout and correct configuration; Docker does not enforce it ([`infra/README.md`](../infra/README.md#project-isolation)).

## Open decisions and blockers

### Blockers

None recorded.

### Open questions for review

None. The Task 1.3.4 review questions (SE-01 wording, development-database migrations before dedicated roles) were resolved on 2026-12-07; see [Resolved decisions](#resolved-decisions).

The Task 1.3.3 documentation review questions (revised estimates, ADR-0006, Anthropic adapter timing, integration-test database role) were resolved on 2026-12-05; see [Resolved decisions](#resolved-decisions).

The TB-001 / A-R001 prompt-fidelity question and the Block 0.3 questions are recorded under [Resolved decisions](#resolved-decisions).

### Pending decisions (approved as pending verification at implementation)

| Decision | Current state |
|---|---|
| Identity provider | Supabase Auth is a candidate |
| Portfolio hosting | Vercel (frontend), Render (API/worker), managed Postgres/auth/object storage are candidates; prices, streaming, worker and pgvector support not yet verified |
| Exact library versions and model IDs | To be verified at implementation |
| Boundary enforcement tooling | Import Linter and dependency-cruiser are candidates |
| SSE client | Fetch-based client or fetch-event-source |
| Database schema and endpoint details | To be defined before the first table migration / implementation (the migration foundation exists since Task 1.3.4) |
| Model routing mechanisms | Registry storage and pricing updates, routing policy representation and authorization, task-profile contract, escalation triggers and limits, budget reservation and reconciliation mechanism, provider data-handling verification for OpenAI and Anthropic — Stage 3 onward ([Architecture §13](ARCHITECTURE.md#13-deferred-decisions)) |
| Production database connection | TLS policy and managed connection pooler compatibility — Stage 10 |
| Further architecture-level deferrals | Listed in [Architecture §13](ARCHITECTURE.md#13-deferred-decisions), including ownership of the reusable citation/evidence-validation contract (Stage 6; retrieval is a candidate) |
| Security Lab placement | Implementation proposal (subsection of Evaluations or separate navigation item) |
| Historical citation lifecycle after deletion | Deferred (Stage 4–6); deletion itself follows the accepted design in [Architecture §7.6](ARCHITECTURE.md#76-authorized-deletion-and-cleanup) |

## Resolved decisions

| Date | Decision | Recorded in |
|---|---|---|
| 2026-12-02 | **Multi-agent scope.** Single-agent research workflow: P0. One comparative single-agent vs multi-agent experiment on equivalent research tasks with documented criteria (quality, task success, latency, tokens, estimated cost, reliability, orchestration complexity): P0, required for completion; a negative result is valid evidence. Additional production multi-agent capabilities: P1, only where justified by evidence. Distributed multi-agent platform: out of scope. Learning depth: multi-agent practice P; agent architecture and design D. Resolves the conflict between Project Brief v2.0 (completion criteria) and Learning Roadmap v1.1 ("planned extension"). | [Project Brief §5.5](PROJECT_BRIEF.md#55-agent-research), [Learning Roadmap §3](LEARNING_ROADMAP.md#3-competencies-and-required-depth) |
| 2026-12-02 | **Stage 0 deliverable ownership.** Block 0.4 owns `CLAUDE.md` and `docs/benchmarks/`; Block 0.5 owns the initial project-level `README.md` update and the final integrated documentation review; the portfolio-ready README remains in Stage 10. | [Implementation Roadmap — Stage 0](IMPLEMENTATION_ROADMAP.md#stage-0--documentation--governance-5-h-cumulative-6-h) |
| 2026-12-02 | **Git workflow.** Every completed and verified block gets its own focused commit and push. Block 0.5 is the final integrated Stage 0 checkpoint, not the first documentation commit. Block 0.1 is committed separately after final document approval. | [Implementation Roadmap §9](IMPLEMENTATION_ROADMAP.md#9-block-execution-protocol) |
| 2026-12-02 | **Knowledge–Retrieval data access** (Block 0.2 review). Knowledge publishes a controlled read-only search contract; Retrieval never imports Knowledge internals or writes its tables; authorization scope (owner, collection, active version, deletion state) is enforced inside the query; a read-only view alone is not authorization. Mechanism deferred to Stage 5 and an ADR. | [Architecture §4.5](ARCHITECTURE.md#45-cross-module-communication-and-data-access) |
| 2026-12-02 | **RAG orchestration and citations** (Block 0.2 review). Conversations owns chat-specific RAG orchestration, messages and chat citations; no separate RAG module; Research and Evaluations consume retrieval and citation validation without creating user conversations; ownership of the reusable citation/evidence-validation contract deferred to Stage 6. | [Architecture §4.5](ARCHITECTURE.md#45-cross-module-communication-and-data-access) |
| 2026-12-02 | **Usage, quotas and security audit** (Block 0.2 review). LLM Gateway captures usage; telemetry records it; identity/application policies own authorization and quota decisions; concurrency-safe budget reservation with reconciliation; durable, restricted security audit persistence. No new module. | [Architecture §11.3](ARCHITECTURE.md#113-usage-quotas-and-security-audit) |
| 2026-12-02 | **MCP knowledge server** (Block 0.2 review). Separate restricted API-client process; no database credentials; scoped, revocable credentials; read-only authorized capabilities; server-side authorization on every request. Mechanisms deferred to Stage 7; P0 minimum vs P1 extended scope preserved. | [Architecture §9.4](ARCHITECTURE.md#94-mcp-isolation) |
| 2026-12-02 | **JavaScript dependency audit** (Block 0.2 review). `corepack pnpm audit` is the intended command; behavior, coverage, severity policy and CI integration verified in Stage 1. | [Tech Stack §12](TECH_STACK.md#12-security-tooling) |
| 2026-12-02 | **Architecture baselines and corrections** (Block 0.2 review). Accepted: jobs via shared infrastructure (no knowledge → ingestion dependency), per-process composition roots, conceptual folder layouts, committed generated contracts with drift checks, minimal feature-to-feature imports through public APIs, no event bus, no sensitive prompt/response content in logs. Corrected: at-least-once jobs with leases and fencing, document-version invariants, transaction scope and orphan cleanup, best-effort SSE with authoritative run status, agent tool-call sequence. | [Architecture](ARCHITECTURE.md) |
| 2026-12-02 | **No silent provider fallback** (Block 0.3 review, Accepted). Fallback must be explicitly permitted by configuration, satisfy data-handling policy, pass authorization, policy and budget checks, record the actual provider and model, and never be concealed. A constraint, not a requirement to implement fallback. | [Architecture §11.2](ARCHITECTURE.md#112-principal-failure-scenarios) |
| 2026-12-02 | **Safe Markdown rendering** (Block 0.3 review, Accepted). No raw HTML execution; no `dangerouslySetInnerHTML` for untrusted content; safe link protocols and external-link handling; no automatic loading of remote images or resources; source previews and tool results as text; negative rendering tests required. | [Architecture §6.5](ARCHITECTURE.md#65-provisional-vs-validated-final-content) |
| 2026-12-02 | **No model-driven tools in ordinary chat** (Block 0.3 review, Accepted). LLM-only and chat RAG flows expose no model-driven tools; application-controlled retrieval and embedding remain allowed; unexpected model tool requests in chat are never executed; model-driven tools only in Agent Research. | [Architecture §9.1](ARCHITECTURE.md#91-components-and-boundaries), [Security §6](SECURITY.md#6-ai-security) |
| 2026-12-02 | **Block 0.3 review corrections.** Per-tool audit blocking policy defined in Stage 1; cancellation races yield one authoritative terminal state; budget reservation bounds admission, not exact billing; compile-time vs runtime API validation clarified; developer-approved exceptions only; prompt-injection residual risk restated; demo-wide budget required; approval revalidation before execution; per-provider data-handling verification; verification methods distinguished in the threat matrix; ADR clarifications. | [Engineering Standards](ENGINEERING_STANDARDS.md), [Security](SECURITY.md), [ADR index](adr/README.md) |
| 2026-12-02 | **Claude Agent SDK** (Block 0.4 review). A future experimental candidate for Track B headless execution, not mandatory. Adoption requires a concrete use case, demonstrated practical value and an explicit Tech Stack decision before implementation. Headless execution remains part of the approved Track B direction; technology statuses unchanged. | [Benchmark protocol §2](benchmarks/BENCHMARK_PROTOCOL.md#2-experimental-configurations) |
| 2026-12-02 | **Block 0.4 methodology corrections.** Available vs active vs used configuration, including persistent memory and inherited context (fresh sessions do not guarantee isolation); time to first completion claim vs total task time vs active developer time; full-lifecycle token accounting without double-counting subagents, per-category cost rates and partial-accounting labels; outcomes including `Invalid` with no selective repetition; rubric `N/A` with reasons and explicit denominators; unexecuted gates never `Passed`; frozen equivalent run limits; whole-configuration vs single-optimization attribution. | [Benchmark protocol](benchmarks/BENCHMARK_PROTOCOL.md), [Baseline configuration](benchmarks/BASELINE_CONFIGURATION.md) |
| 2026-12-02 | **Runtimes and package managers** (Block 1.1 review). Python 3.13.x, uv-managed CPython only (verified 3.13.18), uv ≥0.13.12; Node.js 24 LTS line (`>=24.0.0 <25`, `engine-strict`), replacing Node 22; pnpm 10.34.9 via Corepack with integrity hash. Resolves the pending Python version decision. CI and Docker patch policies deferred. | [Tech Stack](TECH_STACK.md), [Current work](#block-11-implementation-decisions-approved) |
| 2026-12-02 | **Stage 1 working decomposition** (Block 1.1 review). Blocks 1.1–1.7 totalling 16 h, consistent with the approved roadmap; Track B candidates TB-001–TB-005 mapped to Blocks 1.2–1.5; TB-002 scoped to unauthenticated `/health` only. | [Current work](#stage-1--application-foundation) |
| 2026-12-02 | **Backend packaging and bootstrap** (Task 1.2.1 review). `apps/api` installed editable with `uv_build`, flat layout, package `app`; application factory in the API composition root `app/main_api.py`; dependencies and Ruff/mypy/pytest configuration approved; `pydantic-settings` preinstalled for comparable TB-001 environments; httpx as a development dependency. | [Task 1.2.1](#task-121--backend-bootstrap) |
| 2026-12-02 | **Intermediate Git checkpoints in Block 1.2** (approved exception). Separate commits for Task 1.2.1, TB-001 and TB-002, each with its own recorded starting commit and frozen benchmark definition. | [Task 1.2.1](#task-121--backend-bootstrap) |
| 2026-12-02 | **TB-001 definition approved and frozen** (Task 1.2.2 review). Version 1 frozen with configuration contract, 16 acceptance criteria, seven required gates, 45-minute limit, two correction iterations, one repetition; run settings: current model (exact identifier recorded before execution), effort `medium`, permission mode `auto`, global and user-level configuration unchanged; accepted implementation integrated into `main` by cherry-pick. | [TB-001](benchmarks/tasks/TB-001.md) |
| 2026-12-02 | **TB-001 / A-R001 outcome** (Task 1.2.2 closure). Official benchmark outcome `Aborted` — time limit; the post-limit correction is a protocol deviation recorded separately as an engineering continuation and never counted as `Success`; the accepted implementation is integrated as project code. | [TB-001 result](benchmarks/results/TB-001-R001.md) |
| 2026-12-02 | **TB-001 / A-R001 comparative eligibility** (architect decision). The received prompt differed from the frozen prompt by 10 characters; the precedence requirement was implemented correctly and its criteria passed, but semantic equivalence cannot be established conclusively. Technical implementation accepted; recorded outcome `Aborted` — time limit; protocol compliance deviated; historical evidence and metrics retained unchanged; not eligible for strict comparison; exploratory comparison allowed with explicit limitations; no immediate rerun. A separately identified controlled TB-001 baseline run from `6a6f82d` may be authorized in Stage 11 if a strictly comparable baseline is needed; this run is preserved regardless. | [TB-001 result](benchmarks/results/TB-001-R001.md) |
| 2026-12-03 | **TB-002 definition approved and frozen** (architect review). Package `app/api/` for process-level HTTP endpoints; 30 minutes for the complete measured lifecycle including review, corrections and acceptance, two correction iterations; exact frozen prompt as the command-line argument with inspection in a separate session; tooling tracked in `docs/benchmarks/tools/` and run from a private copy; all eight rubric criteria (maximum 16); a prompt-integrity mismatch stops the run as `Invalid`, evidence retained, separately identified replacement run permitted. | [TB-002 definition](benchmarks/tasks/TB-002.md) |
| 2026-12-03 | **Database access and configuration** (Task 1.3.1 review). [ADR-0005](adr/0005-async-database-access.md) accepted: async SQLAlchemy 2 with psycopg 3, engine per process composition root, separate synchronous Alembic engine. Single optional `AIEL_DATABASE_URL` with the exact `postgresql+psycopg://` scheme (no rewriting); required at the consuming process boundary once database infrastructure exists; `AIEL_MIGRATION_DATABASE_URL` in Task 1.3.4 without fallback to runtime credentials; all rejected configuration values hidden; Security T10 stays `Planned`. | [ADR-0005](adr/0005-async-database-access.md), [Task 1.3.1](#task-131--database-architecture--secure-configuration) |
| 2026-12-03 | **TB-002 / A-R001 classification** (Task 1.2.3 closure). Application implementation accepted; official benchmark outcome `Invalid` — acceptance tooling defect (frozen checks 5 and 8b misread FastAPI 0.165's `_IncludedRouter` wrapper; the defect is in the measurement tooling, not the implementation). Frozen check results preserved, not retroactively passed; the post-termination diagnostic is recorded separately and is not an official acceptance event. Not eligible for strict comparison; exploratory historical evidence; no immediate replay authorized. | [TB-002 result](benchmarks/results/TB-002-R001.md) |
| 2026-12-03 | **TB-003 / A-R001 classification** (Task 1.3.2 closure). Technical acceptance: accepted. Outcome `Success`; protocol compliance: compliant with observations. First-pass comparative eligibility: eligible with caveats, subject to equivalent task requirements, configuration and measurement conditions. Full lifecycle: exploratory only — the review expanded criterion 15 to checkout isolation (not explicit in the frozen contract), the correction message included implementation-relevant guidance and the correction added a mandatory configuration variable (reviewer-induced confounder). Rubric 13/14. `correction-01` evidence represents the accepted implementation; no separately labelled `final` stage (operational observation). No immediate rerun. Future benchmarks: record checkout isolation requirements explicitly before freezing infrastructure tasks; keep correction prompts to unmet criteria and factual findings. | [TB-003 result](benchmarks/results/TB-003-R001.md#developer-decision) |
| 2026-12-05 | **Task 1.3.3 implementation and review corrections accepted.** Dependencies (SQLAlchemy 2.1.9 asyncio, psycopg 3.3.9 binary), pool settings, timeouts, lazy connections, runtime `AIEL_DATABASE_URL` requirement without mandatory database availability, explicit user name and port, function-scoped session dependency, separate integration suite, HTTP database error boundary, libpq environment handling (deployment configuration trusted; explicit target and timeouts take precedence) and lifecycle cleanup. Supersedes the Task 1.2.4 record that the API starts without any configuration. | [Task 1.3.3](#task-133--sqlalchemy-engine-connection-pool--async-sessions), [Architecture §4.6](ARCHITECTURE.md#46-composition-and-dependency-injection) |
| 2026-12-05 | **Automatic Model Routing approved as mandatory P0** for implementation and learning: Model Registry, manual selection, automatic rule-based and budget-aware routing, LLM-based and evaluation-driven routing as comparative experiments, bounded escalation, token and cost accounting, cross-model evaluation, multi-model agent orchestration; advanced adaptive routing P1. Architecture and security constraints recorded; single-agent-first policy preserved; capacity 40–45 h/week and 60 h reserve unchanged; no other scope reduced. Revised estimates were pending review at this point; approved in the next entry. | [Project Brief §5.11](PROJECT_BRIEF.md#511-model-selection-and-routing), [Implementation Roadmap §1.1](IMPLEMENTATION_ROADMAP.md#11-revision-2026-12-05-automatic-model-routing), [Learning Roadmap §3](LEARNING_ROADMAP.md#3-competencies-and-required-depth), [Architecture §9.5](ARCHITECTURE.md#95-model-selection-and-routing), [Security §8](SECURITY.md#8-threats-controls-and-verification) |
| 2026-12-05 | **Task 1.3.3 documentation review closed; routing estimates and ADR-0006 accepted.** Estimates approved: baseline 243.5 h, reserve 60 h, planning scenario 303.5 h, capacity 40–45 h/week, +18.5 implementation and +5.0 learning hours, no scope reduced. Anthropic adapter moved from Stage 8 to Stage 3 (immediately after the OpenAI adapter) and baseline budget-aware routing with atomic budget reservation and reconciliation placed in Stage 3; Stage 6 extends routing and budgets to RAG workloads; hours redistributed within the unchanged baseline (Stage 3 = 24, Stage 6 = 26, Stage 8 = 26; M1 58 h, M2 124 h). [ADR-0006](adr/0006-model-registry-and-routing.md) accepted with clarifications: mandatory policy enforcement for every invocation including manual selection, authorization and quota owned by Identity and owning modules, atomic budget reservation and reconciliation, LLM-based classifier as a gateway invocation without recursive routing, no gateway-initiated model or provider switch, fallback and escalation through new decisions, provider data-handling verification. Bootstrap-superuser use accepted as [Security exception SE-01](SECURITY.md#9-residual-risks-and-security-exceptions) for isolated disposable integration tests only. | [Implementation Roadmap §1.1](IMPLEMENTATION_ROADMAP.md#11-revision-2026-12-05-automatic-model-routing), [ADR-0006](adr/0006-model-registry-and-routing.md), [Architecture §9.5](ARCHITECTURE.md#95-model-selection-and-routing), [Security §9](SECURITY.md#9-residual-risks-and-security-exceptions) |
| 2026-12-07 | **Task 1.3.4 accepted after independent source review.** SE-01 description extended to the creation and deletion of per-test databases, strictly within isolated disposable PostgreSQL integration environments with synthetic credentials; scope and expiry unchanged. Shared `Settings` design accepted: both database URLs are loaded and validated by every process, each process connects only with its own URL. `alembic current --verbose` limitation accepted (user name, host, port, database and query parameters visible; password masking is not complete credential redaction). Dedicated runtime and migration roles, their grants and least-privilege integration verification are mandatory before Block 1.3 closes and are part of Task 1.3.5; until then migrations are applied only to disposable test databases. | [Task 1.3.4](#task-134--alembic--database-migrations), [Security §9](SECURITY.md#9-residual-risks-and-security-exceptions) |
| 2026-12-02 | **Capacity update.** Target 40–45 h/week, subject to availability; scope and B/P/D depth preserved. | [Implementation Roadmap §2](IMPLEMENTATION_ROADMAP.md#2-capacity-and-delivery-approach) |

## Next implementation action

1. Task 1.3.5 (not started): includes the dedicated runtime and migration roles, their grants and least-privilege integration verification, mandatory before Block 1.3 closes.

Block 1.2 is completed; Block 1.3 and Stage 1 are in progress. Track B: three baseline runs recorded ([TB-001 result](benchmarks/results/TB-001-R001.md), [TB-002 result](benchmarks/results/TB-002-R001.md), [TB-003 result](benchmarks/results/TB-003-R001.md)); TB-001 and TB-002 are not eligible for strict comparison; TB-003's first-pass metrics are eligible with caveats and its full lifecycle is exploratory only; no comparisons yet.

## Change log

| Date | Version | Change |
|---|---|---|
| 2026-12-02 | 1.0 | Initial status document created in Block 0.1 (pending review). |
| 2026-12-02 | 1.0 | First-review corrections: multi-agent scope resolved, Stage 0 block breakdown added (pending final review). |
| 2026-12-02 | 1.0 | Stage 0 deliverable ownership and per-block Git workflow recorded (pending final review). |
| 2026-12-02 | 1.0 | Block 0.1 documents approved in final review; Block 0.1 completed — pending Git checkpoint. |
| 2026-12-02 | 1.0 | Block 0.1 committed and Git-verified (`ee346df`); Block 0.2 in progress — Architecture and Tech Stack drafted, open questions recorded (pending review). |
| 2026-12-02 | 1.0 | Block 0.2 review corrections applied: five design questions resolved, job/version/transaction/streaming guarantees corrected, agent sequence corrected (pending final review). |
| 2026-12-02 | 1.0 | Block 0.2 final approval: evidence-validation ownership deferred to Stage 6, SSE cancellation and approval branches corrected; Architecture and Tech Stack approved (v1.0); Block 0.2 completed — pending Git checkpoint. |
| 2026-12-02 | 1.0 | Block 0.2 committed and Git-verified (`b2703ec`); Block 0.3 in progress — Engineering Standards, Security and ADR-0001 to ADR-0004 drafted (pending review). |
| 2026-12-02 | 1.0 | Block 0.3 review corrections applied; three architectural constraints accepted; Engineering Standards, Security, ADR index and ADR-0001 to ADR-0004 approved (v1.0); Block 0.3 completed — pending Git checkpoint. |
| 2026-12-02 | 1.0 | Block 0.3 committed and Git-verified (`f0a2227`); Block 0.4 in progress — minimal `CLAUDE.md` and Track B benchmark documentation drafted (pending review); no measurements. |
| 2026-12-02 | 1.0 | Block 0.4 review corrections applied; Agent SDK recorded as a future candidate; benchmark documents approved (v1.0) and `CLAUDE.md` approved as the minimal baseline; Block 0.4 completed — pending Git checkpoint; no benchmark executed. |
| 2026-12-02 | 1.0 | Block 0.4 committed and Git-verified (`a38a150`); Block 0.5 integrated review completed, all 9 Mermaid diagrams rendered successfully, README updated, §2.2 caption corrected, Stage 1 readiness recorded (pending independent review); no benchmark executed. |
| 2026-12-02 | 1.0 | Block 0.5 approved; Block 0.5 and Stage 0 completed — pending Git checkpoint; actual effort not recorded; no Track B benchmark executed. |
| 2026-12-02 | 1.1 | Stage 0 Git-verified (`2477229`); Stage 1 started; Block 1.1 environment and monorepo foundation implemented (pending independent review); compatibility findings, runtime decisions, Track B task proposals and effective configuration recorded. |
| 2026-12-02 | 1.1 | Block 1.1 review: Node.js 24 LTS approved (replacing 22) and re-verified under 24.23.0; Python 3.13 / uv-managed configuration approved; `uv.lock` patch statement corrected; TB-002 criteria corrected; Stage 1 working decomposition (1.1–1.7, 16 h) recorded; Block 1.1 completed — pending Git checkpoint; actual effort not recorded; no benchmark executed. |
| 2026-12-02 | 1.2 | Block 1.1 committed and Git-verified (`25c1dbf`); Block 1.2 started; Task 1.2.1 backend bootstrap implemented — packaging, FastAPI application factory, dependencies, Ruff/mypy/pytest configuration, bootstrap tests (pending independent review); TB-001 and TB-002 unimplemented and unexecuted; actual effort not recorded. |
| 2026-12-02 | 1.2 | Task 1.2.1 review: OpenAPI bootstrap test changed to structural validation; packaging, bootstrap and dependency decisions approved; intermediate Git checkpoints for Block 1.2 approved as a recorded exception; Task 1.2.1 completed — pending Git checkpoint; TB-001 and TB-002 unimplemented, not frozen and unexecuted; actual effort not recorded. |
| 2026-12-02 | 1.3 | Task 1.2.1 committed and Git-verified (`6a6f82d`); Task 1.2.2 started: TB-001 benchmark definition drafted (version 1, Draft — pending approval, not frozen) with configuration contract, acceptance criteria, gates, run limits, prompt and measurement procedure; no benchmark executed, no measurements; actual effort not recorded. |
| 2026-12-02 | 1.4 | TB-001 definition reviewed (approved with minor procedural corrections): guarded acceptance-check and evidence-snapshot scripts, measurement boundaries and task-scoped token accounting, isolation limits and a benchmark-integrity constraint in the prompt, separate evidence directories per completion claim, final-acceptance timing, cherry-pick integration; version 1 frozen with prompt and script checksums, pending documentation Git checkpoint; Task 1.2.2 in progress; no benchmark executed, no measurements; actual effort not recorded. |
| 2026-12-02 | 1.5 | TB-001 executed (A-R001): official outcome `Aborted` — time limit; typed application settings accepted after a post-limit continuation and integrated (`ba109aa` → `db60507`); sanitized result recorded with partial token accounting, validated cost estimate and protocol deviations (time limit, prompt fidelity); Task 1.2.2 completed; next Task 1.2.3 (TB-002); Block 1.2 in progress; actual effort and active developer time not recorded. |
| 2026-12-02 | 1.5 | Architect decision on TB-001 / A-R001: protocol compliance deviated, evidence retained, not eligible for strict comparison, exploratory comparison allowed with explicit limitations, no immediate rerun; prompt-fidelity open question resolved; Task 1.2.2 remains completed; Task 1.2.3 next. |
| 2026-12-02 | 1.6 | Task 1.2.2 pushed and Git-verified (`0bf9319`); Task 1.2.3 started: TB-002 definition drafted (version 1, not frozen) with health endpoint contract, package placement proposal, 13 acceptance criteria, proposed 30-minute limit and an execution procedure with prompt verification, deadline monitoring, consolidated evidence and usage extraction tooling; no endpoint implemented, nothing executed or measured; actual effort not recorded. |
| 2026-12-03 | 1.7 | TB-002 definition approved and frozen with prompt, acceptance-script and tool checksums after pre-freeze verification (CLI prompt rehearsal, live monitor, altered-prompt detection, short deadline window, evidence and usage tooling); runbook added; pending documentation Git checkpoint; nothing executed or measured; actual effort not recorded. |
| 2026-12-03 | 1.8 | TB-002 executed (A-R001): prompt verified, first completion claim after 1.4 min, no corrections; official outcome `Invalid` — acceptance tooling defect; health endpoint accepted and integrated (`503089e` → `ab2e24e`); sanitized result recorded with partial token accounting; configuration record and lessons learned added (acceptance-tooling validation before freezing, `original_router` upgrade consideration, monitor duplicate candidates); Task 1.2.3 completed; Block 1.2 in progress; next Task 1.2.4 — Integration Verification & Documentation; actual effort and active developer time not recorded. |
| 2026-12-03 | 1.9 | Task 1.2.4 — Integration Verification & Documentation at `ec1f609`: 7/7 gates (101 tests), real Uvicorn startup verified for production defaults, development with documentation, invalid production settings and internal OpenAPI generation; no defect, no code change; Tech Stack, Architecture, Security and Engineering Standards status notes, README and status reconciled; Block 1.2 completed (pending review and Git checkpoint); Block 1.2 Git exception expired; next Block 1.3 — PostgreSQL, SQLAlchemy & Alembic; TB-001 and TB-002 outcomes unchanged; actual effort not recorded. |
| 2026-12-03 | 1.10 | Block 1.2 closure committed and pushed (`d452650`); Block 1.3 started. Task 1.3.1 completed after independent architecture and security review: ADR-0005 accepted (async SQLAlchemy 2 with psycopg 3; separate synchronous Alembic engine and migration credentials); secret `AIEL_DATABASE_URL` with shape validation (no raw whitespace, control characters or fragment); validation errors rebuilt with allowlisted messages, no inputs, contexts or exception chain; settings-source failures and the settings debug dump sanitized; 176 tests including real Uvicorn startup; Architecture, Engineering Standards, Tech Stack and ADR index updated; T10 stays Planned; no database dependency, engine, migration or endpoint; actual effort not recorded. |
| 2026-12-03 | 1.11 | Task 1.3.1 committed and pushed (`d9582ff`). Task 1.3.2 prepared as TB-003 (version 1, proposed for freeze, pending review): image `pgvector/pgvector:0.8.7-pg18-trixie` pinned by multi-architecture digest (PostgreSQL 18.7, pgvector 0.8.7; arm64 native and amd64 emulated runs verified); infrastructure contract, acceptance criteria, 40-minute limit and prompt; acceptance script validated in disposable infrastructure against the starting state, a scratch known-good (12/12, gates 7/7, 21 s), 17 deliberately failing variants and a health-check race control; existing run tooling reused unchanged; no infrastructure implemented, no benchmark executed. |
| 2026-12-03 | 1.12 | Task 1.3.2 — PostgreSQL, pgvector & Docker Compose completed: TB-003 frozen (`67cfeb8`) and executed (A-R001); implementation accepted after independent review and one correction iteration (`0e59a2c` → `77cdd71`); local PostgreSQL 18.7 + pgvector 0.8.7 with pinned image, loopback port, named volume, required project identity, health check and read-only SQL verification; TB-003 result recorded: `Success`, compliant with observations (12.3 min, gates 7/7, checks 12/12, rubric 13/14, partial token accounting); developer decision: first-pass metrics eligible with caveats, full lifecycle exploratory only (reviewer-induced confounder), no rerun; post-acceptance `infra/README.md` refinements; terminal and session isolation policy added (Engineering Standards §8.1, run tooling); Tech Stack updated; TB-003 candidate wording corrected (verification via `verify.sql`, not pytest); next Task 1.3.3 — SQLAlchemy Engine, Connection Pool & Async Sessions; actual effort not recorded. |
| 2026-12-05 | 1.13 | Task 1.3.3 — SQLAlchemy Engine, Connection Pool & Async Sessions completed (not yet committed): SQLAlchemy 2.1.9 (asyncio) and psycopg 3.3.9 (binary); engine and session factory per application lifespan with lazy connections and cleanup on every exit path; pool 5 + 5, pool timeout 30 s, pre-ping; connect timeout 10 s, statement timeout 30 s; function-scoped session dependency without implicit commit; runtime `AIEL_DATABASE_URL` requirement with explicit user and port and two-level validation; libpq environment handling; HTTP database error boundary; gates 7/7 (246 unit tests), integration suite 28/28 on a disposable PostgreSQL 18.7, cleanup verified; test-count reconciliation (228 → 246). Automatic Model Routing approved as P0: Project Brief §5.11, Implementation Roadmap §1.1 (243.5 h baseline, 303.5 h with reserve; pending review), Learning Roadmap, Architecture §9.5, Security T30–T32 and §8.1 evidence, Engineering Standards, Tech Stack, ADR-0006 proposed; README run and test instructions; next Task 1.3.4; actual effort not recorded. |
| 2026-12-05 | 1.13 | Task 1.3.3 documentation review closed: routing estimates approved (243.5 h baseline, 303.5 h with reserve); Anthropic adapter moved from Stage 8 to Stage 3 and baseline budget-aware routing with budget reservation placed in Stage 3 within the unchanged total (Stage 3 = 24, Stage 6 = 26, Stage 8 = 26 h; M1 58 h, M2 124 h); ADR-0006 accepted with clarifications and synchronized across Project Brief, Roadmaps, Architecture, Security, Engineering Standards and Tech Stack; bootstrap-superuser use recorded as Security exception SE-01 (test-only); Project Brief benchmark inventory corrected; documentation only, no executable files changed; next Task 1.3.4. |
| 2026-12-07 | 1.14 | Task 1.3.3 commits recorded (`cd19380`, `6ef966d`, pushed 2026-12-06). Task 1.3.4 — Alembic & Database Migrations completed (pending review, not committed): Alembic 1.20.1; `AIEL_MIGRATION_DATABASE_URL` as a separate validated secret without fallback in either direction; `migrations/env.py` with a short-lived `NullPool` psycopg 3 engine sharing the runtime URL validation and connection arguments; sanitized `FAILED:` errors; `sqlalchemy.url` in `alembic.ini` refused; declarative base and shared metadata with a naming convention; empty baseline revision `73f479f7159c`; offline SQL without a URL. Unit 286 passed (+40), integration 41 passed ×3 (+13) on a disposable PostgreSQL 18.7 with per-test databases; 8/8 mutations detected; 7/7 gates. Architecture §4.6/§4.8 (directory `migrations/`), Engineering Standards §3.6/§3.9/§6.1/§7, Security §8.1 and SE-01 description, Tech Stack, README, `infra/README.md` and `.env.example` updated. |
| 2026-12-07 | 1.15 | Task 1.3.4 review closed and accepted (no further implementation changes): SE-01 description extension, shared `Settings` design (wording corrected in `.env.example`, README, Architecture, Engineering Standards) and `alembic current --verbose` limitation accepted; dedicated roles, grants and least-privilege integration verification assigned to Task 1.3.5 and required before Block 1.3 closes; gates 7/7 rerun; integration 41/41 ×3 and mutations 8/8 as recorded; committed and pushed; next Task 1.3.5 (not started). |
