# AI Engineering Lab — Architecture

| Field | Value |
|---|---|
| Purpose | Canonical source for system architecture: components, responsibilities, dependencies, boundaries and data flows |
| Status | Approved (Stage 0, Block 0.2; three constraints accepted in the Block 0.3 review); implementation details recorded through Stage 1 (completed 2026-12-08) (Block 1.4 completed 2026-12-08; OpenAPI export 2026-12-08; generated contract package and drift check 2026-12-08; typed API client 2026-12-08; Block 1.5 integration verified 2026-12-08; architecture enforcement 2026-12-08); application shell, navigation and Security Lab placement recorded with the UI Design Specification (2026-12-07); identity architecture decided in Block 2.1 ([ADR-0008](adr/0008-auth0-managed-identity-provider.md), 2026-12-09); backend access-token validation implemented in Block 2.2 (2026-12-09; hosted end-to-end verification completed manually in Task 2.4.4, 2026-12-11); identity user persistence implemented in Task 2.3.1 (2026-12-09); private principal and just-in-time provisioning implemented in Task 2.3.2 (completed 2026-12-09); first protected endpoint `GET /api/v1/me` and resource-authorization rules in Task 2.3.3 (completed 2026-12-09); Block 2.3 completed 2026-12-09 (integrated review, Task 2.3.4); frontend Auth0 configuration and provider in Task 2.4.1 (completed 2026-12-10); authentication UI and Workspace route protection in Task 2.4.2 (completed 2026-12-10); authenticated API client and application identity in Task 2.4.3 (completed 2026-12-10); Block 2.4 completed 2026-12-11 with manual hosted verification (Task 2.4.4); demo principal and demo sessions in Block 2.5 (completed 2026-12-14); quota foundation and durable security audit in Block 2.6 (completed 2026-12-14); identity isolation verification in Block 2.7 and Stage 2 completed (2026-12-14); Stage 3 LLM execution, budget reservation and streaming design accepted in Block 3.1 ([ADR-0009](adr/0009-llm-execution-budget-reservation-and-streaming.md), 2026-12-15); model registry, LLM Gateway and provider adapters, token and cost accounting, the Identity budget ledger and chat-attempt execution implemented in Blocks 3.2–3.6 (completed 2026-12-16); statements aligned with ADR-0009 after the architecture documentation audit (2026-12-17) |
| Version | 1.44 |
| Last updated | 2026-12-23 |
| Baseline | [Project Brief](PROJECT_BRIEF.md) (approved) and Project Brief v2.0 architecture requirements |
| Related | [Tech Stack](TECH_STACK.md) · [UI Design Specification](UI_DESIGN_SPECIFICATION.md) · [Project Brief](PROJECT_BRIEF.md) · [Implementation Roadmap](IMPLEMENTATION_ROADMAP.md) · [Project Status](PROJECT_STATUS.md) |

**Implementation state:** from Block 2.2, the first domain module, `app/modules/identity/`, validates Auth0 access tokens ([§6.2](#62-authentication-and-authorization-boundaries)); from Task 2.3.1 it owns the first application table, `users`, and from Task 2.3.2 it resolves verified callers into a `PrivatePrincipal` ([§6.2](#62-authentication-and-authorization-boundaries)); from Task 2.3.3 it serves the first authenticated endpoint, `GET /api/v1/me`, and the resource-authorization rules are documented ([§6.2](#62-authentication-and-authorization-boundaries)); resource-specific authorization has nothing to enforce yet because no business resource exists; from Block 2.5 it serves the demo principal, and from Block 2.6 it owns quota counters (`quota_counters`) while shared telemetry (`app/infrastructure/telemetry/`) persists security audit records (`security_audit_events`) ([§11.3](#113-usage-quotas-and-security-audit)). The backend foundation of Stage 1 is implemented: the API composition root (`app/main_api.py`), typed settings (`app/config/`), the process-level `GET /health` endpoint (`app/api/`) and, from Task 1.3.3, the shared database infrastructure (`app/infrastructure/database/`: async engine, pool, session factory, request-scoped session dependency and the HTTP database error boundary; [§4.6](#46-composition-and-dependency-injection)) and, from Task 1.3.4, the migration foundation (Alembic in `apps/api/migrations/`, the declarative base and shared metadata, a short-lived migration engine and an empty baseline revision; [§4.6](#46-composition-and-dependency-injection)). The application tables are the identity module's `users` (Task 2.3.1), `demo_sessions` (Block 2.5) and `quota_counters` (Block 2.6), and shared telemetry's `security_audit_events` (Block 2.6); Block 2.7 verified the isolation of these identity and access mechanisms and completed Stage 2 (2026-12-14). Stage 3 (in progress) added the LLM infrastructure in `app/infrastructure/llm/` (Model Registry and catalog, LLM Gateway, OpenAI and Anthropic adapters, token and cost accounting; Blocks 3.2–3.5) and, in Block 3.6, Identity's budget ledger (`budget_windows`, `budget_reservations`, `budget_reservation_scopes`), the first part of the Conversations module (`chat_attempts` and the `ChatExecutor`) and Telemetry's insert-only `llm_usage_records` ([§9.5](#95-model-selection-and-routing), [§11.3](#113-usage-quotas-and-security-audit)). From Block 3.8 (Task 3.8.1, approved) the conversations module owns `conversations`, `chat_runs` and `chat_messages` and serves the conversation endpoints ([ADR-0009 C1–C4](adr/0009-llm-execution-budget-reservation-and-streaming.md#block-38-implementation-record)). Task 3.8.2 (accepted) adds run admission as a use case, `ChatRunAdmission`: idempotency, owner concurrency limits, completed-exchange context with a versioned system prompt, and one atomic transaction for the run, the user message, attempt 1, the quota unit and the reservation ([ADR-0009 C5–C7](adr/0009-llm-execution-budget-reservation-and-streaming.md#block-38-implementation-record)). The run endpoints are registered and implemented: streaming with atomic finalization (Task 3.8.3), and run status, cancellation and stale-run recovery (Task 3.8.4); Block 3.8 is completed (2026-12-22) and Block 3.9 (the Workspace LLM-only chat, [§5.3](#53-state-management-approved)) is completed (2026-12-23). From Block 3.7 (completed and accepted 2026-12-17) every admission goes through the pure Model Router (`ChatExecutor.route`, then decision-based `ChatExecutor.admit`), with the decision recorded on `chat_attempts` and `llm_usage_records`. From Block 3.8 it serves the chat API: conversations, streaming runs with atomic finalization, run status, cancellation and stale-run recovery ([§6.1](#61-rest-api-approved-scope), [§6.4](#64-streaming-lifecycle-cancellation-and-errors)). Everything else described here is planned and is built according to the [Implementation Roadmap](IMPLEMENTATION_ROADMAP.md); nothing is deployed. Verified state: [Project Status](PROJECT_STATUS.md).

### Decision labels

Every architectural statement belongs to one of these categories:

| Label | Meaning |
|---|---|
| **Approved** | Approved requirement or constraint from the [Project Brief](PROJECT_BRIEF.md); changes require explicit approval |
| **Accepted** | Design decision accepted in an approved architecture review (first in Block 0.2, then in later reviews) as an architectural baseline; the implementation mechanism may still be Deferred |
| **Proposed** | Recommended design not yet accepted; becomes binding only after review, and may be refined by an ADR |
| **Deferred** | Decided during the relevant implementation stage or in a future ADR (see [§13](#13-deferred-decisions)) |

Unlabeled content restates or directly applies approved requirements. Design choices that go beyond the Project Brief are marked **Accepted**, **Proposed** or **Deferred**. An accepted principle and its deferred mechanism are stated separately; the same decision never carries two labels.

Requirements are defined in the [Project Brief](PROJECT_BRIEF.md). Technology selections and their status are defined in [Tech Stack](TECH_STACK.md). Detailed security controls and the threat model are defined in [Security](SECURITY.md); engineering rules in [Engineering Standards](ENGINEERING_STANDARDS.md); decision rationale in [ADRs](adr/README.md).

## 1. Architecture goals and constraints

### 1.1 Architectural drivers

1. **Grounded, verifiable answers** over private documents, with citations that map to authorized, retrieved passages.
2. **Strict data isolation** between owners, collections and the public demo.
3. **Measurability:** every AI capability is comparable through evaluations, usage and cost data.
4. **Bounded AI behavior:** limits on iterations, tools, tokens, cost and time; read-only tools by default.
5. **Incremental learning path:** each optimization is added on top of a working, measured baseline.
6. **Operational simplicity:** a single deployable codebase per runtime, operable by one developer.

### 1.2 Functional scope (summary)

Collections and versioned documents; durable ingestion; LLM-only and RAG chat with streaming, citations and usage; bounded agent research with observable tool events; restricted MCP integration; evaluations and dashboards; authenticated private workspace and isolated public demo. Full requirements: [Project Brief §5](PROJECT_BRIEF.md#5-functional-requirements).

### 1.3 Quality attributes

| Attribute | Architectural response |
|---|---|
| Security and isolation | Server-side authorization before retrieval and tool execution; isolated demo; least-privilege tools and MCP ([§11](#11-security-reliability-and-observability)) |
| Correctness and traceability | Stable source/version/chunk identifiers; citation validation; version activation only after successful indexing ([§7](#7-data-and-persistence-architecture)) |
| Reliability | Durable PostgreSQL jobs, bounded retries, stale-job recovery, idempotent steps, explicit partial-failure handling ([§8](#8-background-processing)) |
| Observability | Usage, latency, cost and traces captured from the first LLM feature; redacted telemetry |
| Evolvability | Modular monolith with enforced boundaries; provider isolation through gateway contracts |
| Cost control | Token/cost budgets per run, quotas, no paid evaluations per commit, bounded demo |
| Testability | Deterministic tests with mocked LLM; real-provider checks as a separate, bounded workflow |
| Usability | Responsive, accessible UI; provisional vs final streaming states; meaningful empty, loading and error states |

### 1.4 Approved architectural constraints

- Domain-oriented **modular monolith** with pragmatic layering and ports/adapters where useful.
- **Separate API and worker processes** from one Python codebase.
- **PostgreSQL** for relational data, pgvector and full-text search; **object storage** for original files.
- Durable **PostgreSQL-backed jobs**; no universal queue framework.
- Feature-based frontend (`app` / `features` / `shared`) with the dependency constraints in [§5.2](#52-dependency-rules-approved).
- Generated **OpenAPI → TypeScript** contracts with CI drift checks; separately typed **SSE** events.
- **Managed identity provider** plus the application's own resource authorization.
- Small **LLM Gateway** and separate **embedding provider contract**; a project-owned **Model Registry** and **Model Router** keep model selection policy separate from provider execution ([§9.5](#95-model-selection-and-routing)); no universal (third-party) model-routing framework.
- **MCP isolated** from the core RAG pipeline.
- **Local Docker Compose** and a managed deployment for the portfolio.

### 1.5 Explicitly excluded complexity

Microservices; Kubernetes; Nx/Turborepo; Next.js; Redux; a universal queue framework; a universal (third-party) model-routing framework or routing service; a distributed multi-agent platform; a dedicated vector database alongside PostgreSQL; enterprise multi-tenancy and billing; mandatory full AWS redeployment; OCR and complex multimodal processing; mandatory four-layer boilerplate for trivial modules.

## 2. System context and container architecture

### 2.1 System context

```mermaid
flowchart LR
    owner(["Workspace owner<br/>authenticated"])
    visitor(["Public demo visitor<br/>unauthenticated or demo access"])
    claude(["Claude Code<br/>MCP client of the knowledge server"])

    system["AI Engineering Lab"]

    idp[["Managed identity provider"]]
    openai[["OpenAI API<br/>LLM and embeddings"]]
    anthropic[["Anthropic API<br/>LLM"]]
    extmcp[["Restricted external MCP servers<br/>optional, allowlisted"]]

    owner -->|"HTTPS: documents, chat, research, evaluations"| system
    visitor -->|"HTTPS: bounded demo over pre-indexed data"| system
    claude -->|"MCP: authorized knowledge search and metadata"| system
    system -->|"token validation"| idp
    owner -->|"sign-in"| idp
    system -->|"prompts, context, embedding inputs"| openai
    system -->|"prompts, context"| anthropic
    system -->|"restricted tool calls"| extmcp
```

### 2.2 Containers, processes and external services

Shapes distinguish independently running processes (rectangles), data stores (cylinders) and external services (boxes with side bars). The labeled grouping boxes are the principal trust zones.

```mermaid
flowchart TB
    subgraph clients["Untrusted clients - internet"]
        browser["Browser running the React web app<br/>static assets"]
        cc["Claude Code<br/>developer machine"]
    end

    subgraph app["Application trust zone - one Python codebase"]
        api["API process<br/>FastAPI, REST /api/v1, SSE"]
        worker["Worker process<br/>durable job execution"]
        mcpsrv["MCP knowledge server process<br/>planned P1, restricted"]
    end

    subgraph data["Data zone - private network or managed services"]
        pg[("PostgreSQL<br/>relational data, pgvector, full-text search, jobs")]
        obj[("Object storage<br/>original files")]
    end

    subgraph ext["External services"]
        idp[["Managed identity provider"]]
        llm[["OpenAI and Anthropic APIs"]]
        extmcp[["Allowlisted external MCP servers<br/>optional"]]
    end

    browser -->|"HTTPS + bearer token"| api
    browser -->|"sign-in"| idp
    cc -->|"MCP with scoped credential"| mcpsrv
    mcpsrv -->|"HTTPS /api/v1 with scoped token"| api
    api -->|"verify tokens and keys"| idp
    api --> pg
    api --> obj
    api -->|"chat, structured output, query embeddings"| llm
    api -->|"restricted MCP client calls"| extmcp
    worker --> pg
    worker --> obj
    worker -->|"batch embeddings"| llm
```

| Element | Kind | Responsibility | Status |
|---|---|---|---|
| React web app | Static frontend served to the browser | UI, client state, typed API access, SSE consumption | Approved |
| API process | Independently running process | REST and SSE endpoints, authentication, authorization, synchronous use cases, job enqueueing | Approved |
| Worker process | Independently running process, same codebase | Claims and executes durable jobs (ingestion, indexing, cleanup, evaluation runs where long-running) | Approved |
| MCP knowledge server | Independently running process, same codebase | Exposes authorized knowledge search, metadata and project context to Claude Code | Approved as P1 scope; separate restricted API-client process **Accepted** |
| PostgreSQL | Data store | System of record, vector and full-text indexes, job queue | Approved |
| Object storage | Data store | Original uploaded files | Approved |
| Identity provider | External service | User sign-in, token issuance | Approved — Auth0 ([ADR-0008](adr/0008-auth0-managed-identity-provider.md)); integrated in Stage 2 (Blocks 2.2–2.4, hosted verification in Task 2.4.4) |
| OpenAI / Anthropic | External services | LLM completions, tool calls, embeddings (OpenAI) | Approved |
| External MCP servers | External services | Restricted tools consumed by the MCP client | Approved as P1 extended scope |

Logical modules (identity, knowledge, ingestion, retrieval, conversations, research, evaluations) are **not** processes; they are packages inside the Python codebase and run in whichever process loads them ([§4](#4-backend-architecture)).

### 2.3 Principal trust boundaries

| # | Boundary | Main concern |
|---|---|---|
| TB1 | Browser / Claude Code ↔ API or MCP server | Untrusted input, authentication, authorization, rate limiting, abuse |
| TB2 | Application ↔ identity provider | Token issuer, audience, signature and expiry validation |
| TB3 | Application ↔ LLM providers | Data egress of private content; untrusted model output; cost |
| TB4 | Document content → prompts | Uploaded and retrieved text is untrusted (indirect prompt injection, poisoning) |
| TB5 | Agent / MCP client ↔ tools and external MCP servers | Excessive agency, tool permissions, untrusted tool results |
| TB6 | Private workspace ↔ public demo | Isolation of data, operations and cost |
| TB7 | Application ↔ data zone | Credentials, least-privilege database and storage access |

The detailed threat model for each boundary is in [Security §4](SECURITY.md#4-trust-boundaries).

## 3. Repository architecture

### 3.1 Monorepo structure (approved)

| Path | Responsibility |
|---|---|
| `apps/web` | React frontend application |
| `apps/api` | Python backend: API process, worker process and MCP server entry points, modules, migrations, backend tests |
| `packages/api-contract` | Generated OpenAPI document and generated TypeScript types consumed by `apps/web` (the typed client built on them lives in `apps/web/src/shared/api`) |
| `evaluations` | Evaluation infrastructure: public fixtures and datasets, configurations, runner entry points and public results; private and local artifacts are git-ignored |
| `infra` | Docker Compose and deployment configuration |
| `scripts` | Repository-level developer and CI scripts (for example contract generation) |
| `docs` | Canonical documentation, ADRs (`docs/adr/`) and benchmark results (`docs/benchmarks/`) |
| `.claude` | Shared Claude Code configuration: rules, skills, hooks, subagents |
| `.github/workflows` | CI/CD pipelines |

Rules:

- Folders are created only when implementation requires them.
- JavaScript tooling uses `corepack pnpm` with a pnpm workspace; Python uses `uv`.
- No Nx or Turborepo.
- `packages/api-contract` is generated from the backend and never edited by hand (**Accepted:** generated artifacts are committed to Git and CI fails on drift). Implemented in Task 1.5.2 as the private workspace package `@aiel/api-contract`; the drift check runs locally and, since Task 1.6.4, in CI ([§5.4](#54-api-contract-integration)).

## 4. Backend architecture

### 4.1 Modular monolith (approved)

The backend is one deployable codebase organized into domain-oriented modules plus shared infrastructure. The module and shared-infrastructure names are approved; the responsibility and data-ownership assignment below is **Accepted**.

| Module | Responsibility | Owns (conceptual data) |
|---|---|---|
| **Identity** | Principal resolution from validated tokens, ownership checks, private vs demo access, request quotas, the monetary budget ledger (reserve, settle, release, recover; [ADR-0009](adr/0009-llm-execution-budget-reservation-and-streaming.md) D1, D6–D7) | Users, demo sessions, quota counters, budget windows, reservations and reservation scopes |
| **Knowledge** | Collections, documents, document versions, active-version selection, chunks and their embeddings as persisted content, source provenance, authorized deletion | Collections, documents, versions, chunks, embeddings |
| **Ingestion** | Validation, extraction, normalization, chunking, batch embedding and activation pipeline executed as durable jobs; ingestion status and retry | Ingestion jobs and step state |
| **Retrieval** | Query processing and embedding, exact and approximate vector search, full-text search, exact identifier lookup, hybrid fusion, reranking, deduplication; evidence provenance (stable IDs of the authorized passages actually retrieved); always scoped by authorization context | No primary data; consumes the Knowledge search contract ([§4.5](#45-cross-module-communication-and-data-access)) |
| **Conversations** | Conversations and messages, chat-specific LLM-only and RAG orchestration, context building, chat citations, streaming chat runs; paid execution of chat attempts (admission, claim, finalization, retry, recovery) | Conversations, messages, chat citations, chat runs, chat attempts (attempts since Block 3.6; conversations, runs and messages since Block 3.8; citations Stage 6) |
| **Research** | Bounded agent research runs: tool registry, loop/graph execution, state, checkpoints, approvals, traces, single- vs multi-agent variants | Agent runs, tool executions |
| **Evaluations** | Datasets, run configurations, execution of evaluation runs through other modules' public interfaces, metrics and results | Evaluation datasets, runs, results |

| Shared infrastructure | Responsibility |
|---|---|
| **Database** | Engine and session management, unit-of-work/transaction helpers, migrations integration |
| **LLM** | LLM Gateway and embedding provider contract with provider adapters; Model Registry and Model Router ([§9.5](#95-model-selection-and-routing)); token and cost accounting; captures provider usage and normalized invocation information. Reserves, retries and settles nothing: that is the calling application's work ([ADR-0009](adr/0009-llm-execution-budget-reservation-and-streaming.md) D1) |
| **Storage** | Object storage port with local and managed adapters |
| **MCP** | MCP client adapter and MCP server wiring; credentials, allowlists and validation |
| **Telemetry** | Structured logging, tracing, metrics; records usage, latency, estimated cost and operational events (insert-only LLM usage history `llm_usage_records`, Block 3.6); durable, restricted security audit recording; redaction. Owns no business policy and no financial state |
| **Jobs** | Durable job queue primitives: enqueue, atomic claim, lease and heartbeat, fencing, retry, stale-job recovery, handler registry |

Shared infrastructure contains **no domain rules** and never depends on domain modules.

### 4.2 Layering (approved principle, pragmatic application)

| Layer | Contains | May depend on |
|---|---|---|
| API | FastAPI routers, request/response schemas, SSE adapters, dependency wiring for the request | Application layer of the same module |
| Application | Use cases, transaction boundaries, orchestration, authorization enforcement | Domain of the same module; public interfaces of other modules; shared infrastructure ports |
| Domain | Entities, value objects, domain rules, ports (interfaces) where useful | Nothing outside the module except standard library and shared kernel types |
| Infrastructure | Repositories, ORM mappings, provider/storage adapters implementing ports | Domain of the same module; shared infrastructure |

Pragmatism rule: a trivial module may collapse layers (for example API → application → repository) without empty domain classes or ports. A port is introduced only when there is a real reason: an external system, a test seam that matters, or more than one implementation.

### 4.3 Dependency rules

**Approved:** modules communicate through public interfaces; no circular dependencies; no uncontrolled cross-module database access; boundaries enforced by automated checks.

**Accepted module dependency direction** (follows the resolved decisions in [§4.5](#45-cross-module-communication-and-data-access)):

```mermaid
flowchart TB
    evaluations["evaluations"]
    research["research"]
    conversations["conversations"]
    retrieval["retrieval"]
    ingestion["ingestion"]
    knowledge["knowledge"]
    identity["identity"]
    infra[["shared infrastructure<br/>database, llm, storage, mcp, telemetry, jobs"]]

    evaluations --> conversations
    evaluations --> research
    evaluations --> retrieval
    research --> retrieval
    research --> knowledge
    conversations --> retrieval
    conversations --> knowledge
    retrieval --> knowledge
    ingestion --> knowledge
    knowledge --> identity
    retrieval --> identity
    conversations --> identity
    research --> identity
    evaluations --> identity
    ingestion -.-> infra
    knowledge -.-> infra
    retrieval -.-> infra
    conversations -.-> infra
    research -.-> infra
    evaluations -.-> infra
    identity -.-> infra
```

- Arrows point from the dependent module to the module it uses. The graph is acyclic.
- `identity` and `knowledge` sit at the bottom; `evaluations` sits at the top and nothing depends on it.
- **Accepted:** `knowledge` does **not** depend on `ingestion`: uploading a version enqueues an ingestion job through the shared `jobs` infrastructure, and the worker dispatches it to the ingestion handler. This avoids a knowledge ↔ ingestion cycle.
- Shared infrastructure never imports from modules.
- `research` and `evaluations` use retrieval directly through `retrieval`'s public contract and never need to create user conversations. The owner of the reusable citation/evidence-validation contract is **Deferred** to Stage 6; whichever module owns it, the graph must stay acyclic.
- Enforcement of layers, module independence and forbidden imports runs in CI (approved; in CI since Task 1.6.4). **Implemented (Task 1.6.1):** Import Linter contracts in `apps/api/pyproject.toml`, run locally and in CI with `uv run --locked lint-imports`, for the packages that exist. They enforce the process layers `app.openapi_export` > `app.main_api` > `app.api` | `app.modules` > `app.infrastructure` > `app.config` (each may import only lower layers; `app.api` and `app.modules` are independent of each other, Block 2.2), keep Alembic and the migration helpers out of the API runtime and the modules, keep the identity module's persistence and provisioning out of the composition roots and process-level endpoints (Task 2.3.2), keep LLM infrastructure free of domain-module, HTTP-edge and database imports (Block 3.2), keep provider SDKs (`openai`, `anthropic`, `httpx2`) inside the provider adapters (Block 3.3), keep each adapter free of the other provider's SDK (Block 3.4), and forbid cycles between sibling packages and modules. Since Block 3.6, with the second module, Conversations may use Identity only through its public interface, Identity never depends on Conversations, and each module's persistence stays private (`conversations-internals-private`, `identity-without-conversations`, `identity-internals-private`): ten contracts in total. Further rules of the module graph above are added as modules are introduced; the identity module's public interface is also checked by a unit test ([Engineering Standards §7.4](ENGINEERING_STANDARDS.md#74-architecture-enforcement-as-implemented)).

### 4.4 Public module interfaces and ownership

- Each module exposes a small public interface exporting application services and DTOs. **Decided:** the module package's `__init__.py` with an explicit `__all__` (identity since Block 2.2, conversations since Block 3.6); everything else in the module, in particular `infrastructure/`, is private, and Import Linter rejects direct imports of it from the listed consumers ([§4.3](#43-dependency-rules)).
- Other modules may import only that public interface — never internal repositories, ORM models or domain internals.
- Each table is owned by exactly one module. Only the owning module writes to it.
- DTOs crossing module boundaries are plain, immutable data objects, not ORM entities.

### 4.5 Cross-module communication and data access

| Mechanism | Use |
|---|---|
| Synchronous in-process calls to public application services | Default for queries and commands across modules |
| Durable jobs (shared `jobs` infrastructure) | Long-running or retryable work, and decoupling where a direct call would create a cycle |
| Read models published by the owning module | Performance-critical reads across a boundary |

**Accepted — Knowledge search contract.** Knowledge publishes a controlled, read-only search contract that Retrieval consumes:

- Knowledge remains the sole owner of documents, versions, chunks and embeddings.
- Retrieval never imports Knowledge's internal repositories or ORM models and never writes Knowledge-owned tables.
- Authorization scope — owner, collection, active version and deletion state — is enforced **inside** the search query, not filtered afterwards.
- A read-only SQL view alone is not an authorization mechanism; the contract always requires an explicit authorization scope.
- **Deferred to Stage 5 and an ADR:** the mechanism (SQL view, query adapter or another published read model), verified for security and for query performance, including compatibility of the authorization filters with vector indexes.

**Accepted — RAG and evidence contracts.**

- Conversations owns chat-specific RAG orchestration, message persistence and chat citations. There is no separate RAG module.
- Research and Evaluations consume retrieval and citation validation without creating user conversations.
- Three distinct concerns are kept separate:
  1. **Retrieval authorization and evidence provenance** — Retrieval returns only authorized passages, with stable source, version and chunk IDs (Accepted, owned by Retrieval).
  2. **Citation validation** — deterministic check that every cited ID belongs to the authorized evidence actually retrieved for that run.
  3. **Groundedness evaluation** — assessment of whether generated claims are supported by the cited evidence; performed by evaluations (judges, manual checks, assertions), not by citation validation.
- **Deferred to Stage 6:** ownership and placement of the reusable citation/evidence-validation contract. Retrieval is a candidate location, not an accepted ownership decision.
- **Deferred to Stage 8:** a non-persistent chat RAG execution contract exposed by Conversations for Evaluations, so that evaluations reuse the real RAG pipeline rather than duplicating its implementation. No further shared abstractions are introduced in advance.

**Accepted:** no in-process event bus; one is introduced only if a concrete decoupling need appears.

### 4.6 Composition and dependency injection

- **Accepted:** each process (API, worker, MCP server) has its own composition root that builds configuration, infrastructure adapters and module services.
- FastAPI's dependency injection is used at the HTTP edge (request-scoped session, authenticated principal, services). No separate DI container framework is required.
- Tests replace adapters (LLM, embeddings, storage, identity) at the composition root.
- **Accepted — database access ([ADR-0005](adr/0005-async-database-access.md)):** asynchronous SQLAlchemy 2 with psycopg 3. Each process's composition root owns one `AsyncEngine` and session factory, used within that process's event loop and disposed at shutdown; an independent `AsyncSession` per request, job or unit of work. Transaction ownership is unchanged ([§4.7](#47-transaction-ownership)). Migrations run separately with their own credentials; the runtime role has no migration privileges.

**Database infrastructure as implemented in Task 1.3.3** (`app/infrastructure/database/`; implementation details of ADR-0005, not new decisions):

| Aspect | Implementation |
|---|---|
| Ownership and lifespan | `create_app()` registers a lifespan per application. At startup it calls `create_database()`, which validates the URL and creates the engine and an `async_sessionmaker(expire_on_commit=False)` **without connecting**; the resulting `Database` is stored on that application's state. Once the engine exists it is disposed on every exit path: shutdown, failure to register it, failure while running. If creating the session factory fails, the engine is disposed before the error is raised. No import-time engine and no module-level database state; each application instance has its own engine |
| Startup requirement | `AIEL_DATABASE_URL` is required when the API server starts (lifespan), not when the application or its OpenAPI document is built. A reachable database is **not** required: connections are opened on first use, and `GET /health` never touches the database. There is no readiness endpoint, schema creation or migration at startup |
| Pool and timeouts | `pool_size=5`, `max_overflow=5` (at most 10 connections per process), `pool_timeout=30` s, `pool_pre_ping=True`; connection timeout 10 s and server-side `statement_timeout` 30 s, passed as explicit connection parameters (a use case that needs longer uses `SET LOCAL statement_timeout` in its own transaction). SQL echo off; `hide_parameters=True` |
| Sessions and transactions | The `DatabaseSession` dependency (`Depends(get_session, scope="function")`) gives each request a new `AsyncSession` and closes it when the endpoint returns, raises or is cancelled — before the response body is sent. The dependency never commits: the use case owns the transaction (`async with session.begin()`); anything uncommitted is rolled back on close. A streaming endpoint that needs the database while streaming manages its own session |
| Configuration validation (two levels) | `Settings` validates the URL **shape** for every process ([Engineering Standards §3.6](ENGINEERING_STANDARDS.md#36-configuration-and-secrets)). The database infrastructure validates **runtime-specific requirements** when the engine is created: the URL must parse identically with SQLAlchemy's own parser and `urllib.parse` (no silent re-interpretation), must use the `postgresql+psycopg` dialect, must name the user and port explicitly, and its query must not set `host`, `hostaddr`, `port`, `user`, `password`, `passfile`, `dbname`, `service`, `connect_timeout` or `options`. The URL is never rewritten |
| libpq environment and service files | Deployment configuration is trusted. The explicit connection target (host, port, user, database from the URL; `hostaddr` passed as empty so the driver connects to the resolved URL host, ignoring `PGHOSTADDR`) and the explicit timeouts take precedence over `PG*` environment variables and service files (verified with `PGHOSTADDR`, `PGSERVICE`/`PGSERVICEFILE`, `PGHOST`, `PGPORT`, `PGUSER`, `PGDATABASE`, `PGOPTIONS`, `PGCONNECT_TIMEOUT`). Remaining supported settings, notably TLS (`PGSSLMODE`, certificates) and credentials when the URL has no password (`PGPASSWORD`, `PGPASSFILE`), may come from the environment or a service file. The production TLS policy and compatibility with a managed connection pooler (which may reject startup `options`) are verified during deployment (Stage 10) |
| Errors | Configuration failures raise `DatabaseConfigurationError` with fixed messages and no exception chain. SQLAlchemy and psycopg exceptions raised while an HTTP request is handled are caught by a registered exception handler that logs class names, SQLSTATE and the invalidation flag only and returns a generic `500`; limitations and required future boundaries are listed in [Security §5](SECURITY.md#5-application-security) and [Engineering Standards §3.5](ENGINEERING_STANDARDS.md#35-retries-and-errors) |

**Migrations as implemented in Task 1.3.4** (`apps/api/alembic.ini`, `apps/api/migrations/`, `app/infrastructure/database/base.py` and `migrations.py`; implementation details of ADR-0005, not new decisions):

| Aspect | Implementation |
|---|---|
| Execution | Alembic 1.20.1 command line, run separately from `apps/api` (`uv run --locked alembic …`); `migrations/env.py` is the migration composition root. The API lifespan neither imports Alembic nor creates, checks or migrates the schema (verified) |
| Credentials | Online commands (`upgrade`, `downgrade`, `current`, `check`, `revision --autogenerate`, …) require `AIEL_MIGRATION_DATABASE_URL` (environment or `apps/api/.env`); without it they fail, even when `AIEL_DATABASE_URL` is set — there is no fallback in either direction. Both URLs are loaded and validated by the shared `Settings` in every process (a malformed `AIEL_MIGRATION_DATABASE_URL` also stops API startup), but each process connects only with its own URL. The URL is never read from `alembic.ini`; a `sqlalchemy.url` option there is refused without reading its value. Offline commands (`--sql`) and history commands (`history`, `heads`) need no URL |
| Engine | Synchronous SQLAlchemy engine with the same psycopg 3 driver, created per command with `NullPool` (one connection, closed when the command ends; the engine is disposed on every exit). Same URL validation and connection arguments as the runtime engine: explicit user and port, no reserved query parameters, `hostaddr` passed as empty, connect timeout 10 s, `statement_timeout` 30 s (a migration that needs longer sets `SET LOCAL statement_timeout`) |
| Transactions | Alembic's default for PostgreSQL: one transaction for the migrations of a command run, with transactional DDL — a failing migration leaves neither its changes nor a version change (verified) |
| Errors | Configuration errors keep their sanitized messages; database errors are reduced to class names, SQLSTATE and the invalidation flag. Both are raised as `MigrationError` (an Alembic `CommandError`, no exception chain), which the command line prints as `FAILED: …` with a non-zero exit status and no traceback. Not covered: `alembic current --verbose` prints the URL with the password masked (user name, host, port, database and query parameters visible); masking the password is not complete credential redaction |
| Metadata | `Base` (`DeclarativeBase`) and one shared `MetaData` with a constraint naming convention (`pk_`, `fk_`, `uq_`, `ck_`, `ix_`), used as Alembic's target metadata for `check` and autogeneration. Modules define their tables in their own `infrastructure` packages, imported in `migrations/env.py`; the first is `app.modules.identity.infrastructure.models` (Task 2.3.1) |
| History | One empty baseline revision (`73f479f7159c`) as the root; applying it creates only `aiel_migrations.alembic_version` (version schema since Task 1.3.5). The `vector` extension stays with the local stack's first initialization ([`infra/`](../infra/README.md)); extension management in migrations is decided with the first vector table (Stage 5). New revisions use a dated file name and are formatted and linted by Ruff on creation |
| Roles | Provisioned in Task 1.3.5 (below) |

**Database roles and schemas as implemented in Task 1.3.5** (`infra/postgres/initdb/02-provision-roles.sql`; least-privilege enforcement required by ADR-0005 and [Security T13](SECURITY.md#8-threats-controls-and-verification); schema layout, default privilege policy, privilege ownership and local credential provisioning accepted in [ADR-0007](adr/0007-database-roles-schemas-and-privilege-ownership.md)). Details and commands: [`infra/README.md`](../infra/README.md#roles-and-privileges).

| Aspect | Implementation |
|---|---|
| Roles | Bootstrap superuser: provisioning and local administration only. `aiel_migrator`: migrations (`AIEL_MIGRATION_DATABASE_URL`). `aiel_app`: API runtime (`AIEL_DATABASE_URL`). Neither application role has an administrative attribute (superuser, `CREATEDB`, `CREATEROLE`, `REPLICATION`, `BYPASSRLS`) or any role membership |
| Schema ownership | Dedicated schema `aiel` for application objects and `aiel_migrations` for `alembic_version`, both owned by `aiel_migrator` and created by provisioning, not by migrations. `public` keeps PostgreSQL 15+ defaults and holds only the `vector` extension (owned by the bootstrap role). `aiel_app` owns nothing. Both roles use `search_path = aiel, public` (role setting in the database); `migrations/env.py` uses `version_table_schema="aiel_migrations"` and refuses to run unless the current schema is `aiel` |
| Runtime privileges | `USAGE` on `aiel`; `SELECT`, `INSERT`, `UPDATE`, `DELETE` on tables and `USAGE`, `SELECT` on sequences there, as the baseline default privileges that objects receive when `aiel_migrator` creates them. No DDL, no `TRUNCATE`, no `setval`, no `TEMPORARY`, no access to `aiel_migrations` |
| Privilege ownership | Provisioning owns roles, schema configuration and the baseline default privileges. Migrations own every object-specific privilege: restrictions for sensitive tables and any change on existing objects, made only by explicit, reviewed revisions. Provisioning never grants or revokes privileges on existing tables or sequences, so running it again preserves those restrictions (verified) |
| PUBLIC | No privileges on the application database or the `aiel` schemas; `CONNECT` and `TEMPORARY` revoked on the other databases; no `CREATE` on `public`; functions created by `aiel_migrator` are not executable by `PUBLIC` by default |
| Provisioning | One idempotent psql script, run as the bootstrap superuser: from `initdb` on a fresh volume, explicitly (`docker compose exec`) on an existing one. Role passwords come from the container environment (`AIEL_APP_DB_PASSWORD`, `AIEL_MIGRATOR_DB_PASSWORD` in `infra/.env`) via `\getenv`, must be independent of each other and of `POSTGRES_PASSWORD`, and are kept out of command lines, psql output and the server log. The script checks its invariants and rolls back on any violation. Scope: the dedicated local AIEL instance only, because it changes database-level `PUBLIC` privileges instance-wide; never a shared or managed instance |
| Not covered | Row-level security and application authorization (Stage 2), roles for the worker and MCP server (when introduced), production provisioning, managed-database roles and production credential handling (Stage 10, separate deployment-specific policy) |

### 4.7 Transaction ownership

- **Accepted:** the application-layer use case owns the transaction (unit of work). Repositories never commit independently.
- Transaction ownership applies to **individual atomic database operations**, not to an entire long-running workflow. A workflow involving external services (storage, LLM, embeddings) is a sequence of short transactions coordinated by durable state and jobs.
- External network calls (LLM providers, object storage, identity provider) are **not** made while holding a database transaction open.
- State changes and the jobs they trigger are written atomically in the **same** transaction, which PostgreSQL-backed jobs make possible.
- Cross-module writes inside one transaction are avoided; when unavoidable, they go through the owning module's public interface and are documented.

### 4.8 Conceptual backend folder structure (accepted)

```text
apps/api/
├── pyproject.toml / uv.lock
├── alembic.ini                  # Alembic configuration (no credentials)
├── migrations/                  # Alembic environment and revisions (owned centrally, per-module tables)
├── app/
│   ├── main_api.py              # API composition root
│   ├── openapi_export.py        # OpenAPI document export from the API application (Task 1.5.1)
│   ├── main_worker.py           # worker composition root
│   ├── main_mcp.py              # MCP server composition root (P1)
│   ├── config/                  # settings
│   ├── api/                     # process-level HTTP endpoints outside domain modules, e.g. /health (approved with TB-002)
│   ├── modules/
│   │   ├── identity/
│   │   │   ├── __init__.py      # public interface
│   │   │   ├── api/
│   │   │   ├── application/
│   │   │   ├── domain/
│   │   │   └── infrastructure/
│   │   ├── knowledge/
│   │   ├── ingestion/
│   │   ├── retrieval/
│   │   ├── conversations/
│   │   ├── research/
│   │   └── evaluations/
│   └── infrastructure/
│       ├── database/
│       ├── llm/
│       ├── storage/
│       ├── mcp/
│       ├── telemetry/
│       └── jobs/
└── tests/
    ├── unit/
    ├── integration/             # PostgreSQL + pgvector
    └── architecture/            # boundary checks where not covered by Import Linter
```

The conceptual layout is **Accepted**. Implemented modules collapse trivial layers ([§4.2](#42-layering-approved-principle-pragmatic-application)): they use flat files next to the public `__init__.py` (for example identity's `access_tokens.py`, `provisioning.py`, `quotas.py`, `budgets.py` and `api.py`; conversations' `execution.py`) plus a private `infrastructure/` package for persistence, rather than the four subpackages shown. The migration directory is named `migrations/` rather than `alembic/` (Task 1.3.4), so that it cannot shadow the installed `alembic` package on the test import path and can be type-checked.

## 5. Frontend architecture

### 5.1 Structure

```text
apps/web/src/
├── app/          # bootstrap, providers, router, layouts, navigation, composition of features
├── features/
│   ├── workspace/      # collections panel, conversation, citations and source inspector
│   ├── documents/      # library, upload, status, versions
│   ├── research/       # Agent Research runs and tool trace
│   ├── evaluations/    # metrics, comparisons, security experiments
│   └── auth/           # sign-in/session handling
└── shared/
    ├── ui/             # design system components (shadcn/ui, Radix)
    ├── api/            # typed client built on packages/api-contract, SSE client
    ├── lib/            # utilities
    └── config/
```

**Implemented so far (Tasks 1.4.2 and 1.4.3, accepted):** `src/app` holds the bootstrap (`main.tsx`) and the central route configuration (`routes.ts`) for React Router 8 Data Mode. That configuration is used by `createBrowserRouter` in production and by `createMemoryRouter` in tests. The top-level route renders the application shell (`AppShell`, `AppHeader`, `AppSidebar`, `PrimaryNav`, `MobileNavigation`) with the outer error boundary, which renders without the shell. A pathless content route below it carries the inner error boundary, which renders route-content errors inside the shell. Its children are the `/` → `/workspace` redirect, the Workspace route (`workspace/:conversationId?`, the `features/workspace` feature since Task 3.9.2), and Not Found. The design tokens live in `src/app/index.css`; the vendored shadcn/ui primitives (Button, Sheet, Tooltip) live in `src/shared/ui` and use only approved tokens. `src/shared/api` holds the typed API client (Task 1.5.3, [§5.4](#54-api-contract-integration)). The first feature, `src/features/auth` (Block 2.4), holds sign-in, route protection, the application identity and the demo session behind its public `index.ts`; other features are created with their sections, and until then minimal route components live in `app`. Other sections are registered as routes when their features are implemented. The root error boundary renders a generic message without exception details; production-safe error reporting is part of the Telemetry work.

The four primary sections — **Workspace**, **Documents**, **Agent Research**, **Evaluations** — are approved. The conceptual layout is **Accepted**; exact feature folder names are finalized at implementation.

**Application shell and navigation (approved design direction, 2026-12-07; [UI Design Specification](UI_DESIGN_SPECIFICATION.md)):**

- One shared `AppShell` with `AppHeader` and `AppSidebar` in the `app` layer renders route content through `<Outlet />`. It replaced the bare root layout of Task 1.4.2 in Task 1.4.3. Each section has its own internal layout.
- Exactly four primary destinations: Workspace `/workspace`, Documents & Collections `/documents`, Agent Research `/research` and Evaluations `/evaluations`.
- **Security Lab is an internal view of Evaluations**, not a fifth destination; this resolves the deferred placement.
- Collections are managed in Documents & Collections and selected in Workspace.
- Observability, model comparisons and experiments live inside the sections they describe.
- All four destinations are always shown. Destinations not implemented yet are visibly unavailable ("Coming soon") rather than functional links or placeholder routes. Implemented in Task 1.4.3 per the frozen [TB-004 contract](benchmarks/tasks/TB-004.md#public-dom-and-accessibility-contract): Workspace is the only link. The unavailable entries are non-focusable `role="link"` elements with `aria-disabled="true"` and no `href`; their URLs show Not Found. No navigation entry or control implies functionality that does not exist.
- Responsive layout is CSS-first: CSS breakpoints decide the visibility of the desktop sidebar and the mobile drawer trigger, and React holds interactive state. JavaScript breakpoint detection is used only to close an open drawer when the viewport becomes wide. This is the approach for the shell, not a project-wide prohibition of `matchMedia`.

### 5.2 Dependency rules (approved)

- `shared` modules must not depend on `features` or `app`.
- `features` must not depend on `app`.
- Cross-module access must go through public module APIs (each feature exposes an `index.ts`).
- Circular dependencies and prohibited deep imports are not allowed.
- Boundaries are to be enforced through automated checks in CI (in CI since Task 1.6.4). **Automated (Task 1.6.1):** ESLint `no-restricted-imports`, `no-restricted-globals` and `no-restricted-properties` rules in `apps/web/eslint.config.js`. They keep `shared` free of `app` and `features` imports, limit the API layer and the generated contract to their public entry points, require type-only contract imports, and allow network access only in `shared/api`. The rules match import specifiers (alias and relative); they do not resolve paths or detect cycles. dependency-cruiser remains a candidate for those checks. **Automated since Task 3.9.1:** a local ESLint rule (`feature-boundaries`, `apps/web/src/lint/featureBoundaries.ts`, wired in `apps/web/eslint.config.js`) applies to every file in `src` and every directory `src/features/<name>` (today `auth`; a future `workspace` is covered without configuration). It resolves the `@/` alias to `src` and normalizes relative paths (`.`, `..`) before checking, so enforcement does not depend on directory depth or path spelling: a file in a feature must not import `app`, and a feature is reached from outside it only through its public entry point (`@/features/<name>`, or `…/index`); any path inside the same feature stays valid. Static imports, type imports, re-exports (`export … from`, `export * from`), dynamic `import("…")` with a literal specifier and `import("…")` types are checked. Persistent regression controls (`src/lint/featureBoundaries.test.ts`, run with the frontend tests) cover valid imports, prohibited imports, deep nesting, normalized paths and a not-yet-existing feature ([Engineering Standards §7.4](ENGINEERING_STANDARDS.md#74-architecture-enforcement-as-implemented)). They are path-aware but not a module resolver: extensions and index files are matched by name, and symbolic links and other aliases are not followed. Not covered: non-literal dynamic imports, `require`, module-name strings such as `vi.mock("…")` and `eslint-disable` comments; cycles are not detected (dependency-cruiser remains a candidate).

**Accepted:** feature-to-feature imports are kept to a minimum and only through public APIs; composition of several features happens in `app`.

### 5.3 State management (approved)

| State | Owner |
|---|---|
| Server state | TanStack Query (queries, mutations, cache invalidation) |
| Local UI state | React state; Zustand optional where shared client state justifies it |
| URL state | React Router (selected collection, conversation, run, filters) |
| Streaming state | Dedicated hooks / state machine per run type (chat, research) |
| Form state | React Hook Form with Zod validation |

**Accepted streaming state machine:** `idle → connecting → streaming → (completed | cancelled | failed)`, plus `streaming → disconnected → reconciling` when the stream ends without a terminal event. Deltas are stored as client-side provisional content. On `run.completed` — or on reconciliation with the authoritative run status ([§6.4](#64-streaming-lifecycle-cancellation-and-errors)) — the validated final message and citations replace the provisional content and related queries are invalidated.

**Implemented frontend run lifecycle (Block 3.9, accepted; the decisions taken at the Task 3.9.3 review).** One controller per conversation and identity (`features/workspace/useChatRun.ts`) owns the stream, the status reads and the timers, and ends them when the conversation is left, the view unmounts or the identity changes; a late callback of an ended controller or of an older submission changes nothing, the cache included. Leaving a conversation during a run therefore ends its stream, and the server finalizes the run as `cancelled (client_disconnected)` ([ADR-0009](adr/0009-llm-execution-budget-reservation-and-streaming.md) D14).

- **A paid request is never repeated automatically.** One `client_request_id` per logical submission; a second submission is refused synchronously while a run is in flight or an earlier one is unresolved.
- **Unknown admission** (no usable answer, a bare 5xx, a stream that ends before `run.started`, a `run_exists` that names no run): the submission stays **unresolved**. The conversation is read again and the uncertainty is shown, but reading the history never resolves it (it carries no request ID, so a message found there would be a guess). Only a confirmed admission (`run.started`, a terminal state of the run, `run_exists` naming the run) or the user's explicit discard resolves it. The user may resend the identical request (same ID and payload), which the server's idempotency answers with `run_exists` for a run it already has. No refusal of a resend, structured or not, is evidence that the original was not admitted: routing, model and provider refusals are decided before the request ID is looked up under the owner's lock, the others answer the resend, and the original may still be in flight. The unresolved request is held in memory only and is not kept across navigation.
- **Reconciliation is bounded.** After a stream that ends without a terminal event, or for a run found in the saved conversation, the run status is read at most 20 times over about 50 seconds, within a 60-second window that also abandons a request in flight. Running out of time says only that the result is not available yet, never that the run ended; a manual refresh opens a new window. The status and cancel responses are validated for the fields the interface acts on; anything else counts as unavailable.
- **Cancellation is a request.** `202` means recorded, not stopped. The state is pending until the server's final state arrives; the stream (or the status) keeps being read; the late answer to the request changes nothing once the run has ended. If the run completed or failed first, the interface shows that committed state and its reason and says it ended before it could be stopped; it never presents such a run as cancelled ([§6.4](#64-streaming-lifecycle-cancellation-and-errors)).
- **The committed result is the record.** A terminal event or status replaces the provisional text with the committed message; a terminal state with no message leaves no answer text. The saved conversation is read again before the provisional content is dropped.
- **Presentation.** Answers are rendered as safe Markdown ([§6.5](#65-provisional-vs-validated-final-content)). Only measured usage is shown: the provider-reported tokens of an answer received in the view and the server's run time; no cost, because the API states none.
- **Verification:** `sse.test.ts`, `chatRuns.test.ts`, `useChatRun.test.tsx`, `WorkspacePage.test.tsx`, `Markdown.test.tsx`, `usage.test.ts` and `e2e/workspace.spec.ts`, with temporary breakage of each rule failing at least one test (Project Status, Task 3.9.3 and 3.9.4). **Limitations:** no event replay (a run followed after a reload shows only its state and final result); token usage is shown only for completed runs received in the view; an actual `cancelled` transition and browser history recovery were not verified live; network streaming through a proxy was not exercised.

### 5.4 API contract integration

- The backend generates the OpenAPI document; `openapi-typescript` generates types into `packages/api-contract`; `openapi-fetch` provides the typed client used inside `shared/api`.
- **Implemented (Task 1.5.1):** `app/openapi_export.py` builds the API application with the validated production-default settings (no environment or `.env`) and writes `app.openapi()` as canonical JSON, without a server, lifespan or database ([Engineering Standards §4.4](ENGINEERING_STANDARDS.md#44-contracts)). The served documentation endpoints remain disabled in production.
- **Implemented (Task 1.5.2 and the drift detection of Task 1.5.4, measured as TB-005):** the private workspace package `packages/api-contract` (`@aiel/api-contract`, ESM) holds two generated, committed artifacts that are never edited by hand: `openapi.json` (the byte-exact output of the exporter) and `src/schema.ts` (the byte-exact output of `openapi-typescript` 7.13.0 with default options). Each generator owns its file's bytes; no formatter or linter runs on them. The public interface is `src/index.ts` (`exports["."].types`): type-only re-exports of `paths`, `components` and `operations`, with no runtime code, hand-written API types or test helpers. A type test included by the package's strict `tsconfig.json` checks valid `/health` usage and rejects an unknown path, an undefined method (unsupported methods are generated as optional `never`), an undefined status and a wrong body. `apps/web` declares `"@aiel/api-contract": "workspace:*"` and uses it, as types only, in the typed client in `shared/api` (Task 1.5.3).
- **Commands** (root `package.json`, implemented in `scripts/api-contract.mjs`, Node.js without dependencies): `corepack pnpm run contract:generate` exports the document and generates the TypeScript from that export, writing only the two artifacts. `corepack pnpm run contract:check` regenerates both into a temporary directory (TypeScript from the **fresh** export) and compares them byte for byte with the committed files. Exit codes: **0** in sync; **1** drift, each stale or missing artifact named, with the regeneration hint; **2** execution or tooling error (unreadable artifact, failed export, missing or failing generator). Details in [Engineering Standards §4.4](ENGINEERING_STANDARDS.md#44-contracts).
- **Implemented (Task 1.5.3): typed API client** in `apps/web/src/shared/api`, public entry point `@/shared/api`. `createApiClient({ baseUrl?, fetch? })` returns `ApiClient` = openapi-fetch's `Client<paths>` with the generated `paths` imported from `@aiel/api-contract`; `defaultApiBaseUrl()` returns the page's origin; `ApiFetch` is the injectable `fetch` type (for tests). No API types are repeated, and there is no wrapper over the openapi-fetch methods (`GET`, `POST`, …). `shared/api` imports nothing from `app` or `features`.
- **URL mapping:** the base URL is an origin only; a path, query, fragment, user name or password is rejected at construction, with an error message that never repeats the URL. The contract's paths are the backend's real paths and already include the namespace, so the request URL is `<origin><contract path>` and the namespace is never added twice. `GET /health` → `<origin>/health`; a future `GET /api/v1/collections` → `<origin>/api/v1/collections`.
- **Same-origin access:** by default the client calls the page's own origin, so no CORS configuration is needed and no backend address appears in application code or `VITE_*` variables. **Development:** the Vite dev server (and `vite preview`, which inherits it) proxies exactly `/health` (with an optional query) and every path under `/api/v1/`, unchanged, to the fixed local backend `http://127.0.0.1:8000`; all other paths stay with Vite, so it is not a general-purpose proxy. **Production:** the build contains no proxy; the hosting must serve the application and route `/health` and `/api/v1/*` to the API on the same origin, or a different origin must be configured explicitly together with a CORS allowlist ([Security §5](SECURITY.md#5-application-security)). Decided with deployment in Stage 10.
- **Result semantics (openapi-fetch's own, no additional error hierarchy):** HTTP 2xx → `{ data, response }`; any other HTTP status → `{ error, response }`, with `error` the body parsed as JSON (or its text) and typed from the error responses the contract declares (none for `/health`, so `never`). Responses the contract does not declare (404, 500, a proxy's 502, …) still occur at runtime and are returned as `error` regardless of that type, so callers decide on `response.ok` and `response.status`; transport failure or abort (`signal`) → the promise rejects with the `fetch` error or the abort reason. **No runtime validation:** the types are compile-time only; a 2xx body that is not valid JSON rejects, and a well-formed body that violates the contract is not detected.
- **Verified integration chain (Task 1.5.5, 2026-12-08):** FastAPI routes and Pydantic models → `app/openapi_export.py` → `packages/api-contract/openapi.json` → `src/schema.ts` → `@aiel/api-contract` (type-only public interface) → `createApiClient` → Vite development proxy → the running FastAPI `GET /health`, which returns `{"status":"ok"}` without a database connection. Generation is deterministic and idempotent; `contract:check` writes nothing; drift and execution errors are detected (evidence in [Project Status](PROJECT_STATUS.md#task-155--integration-verification--documentation-block-15-closure)).
- **Verified browser-to-API slice (Task 1.7.2):** in real Chromium, the typed client, loaded from the Vite development server, calls the real FastAPI `GET /health` through the same-origin development proxy. This runs in CI on every push ([Engineering Standards §6.1](ENGINEERING_STANDARDS.md#61-test-types)).
- **Authenticated requests (Task 2.4.3):** `createAuthenticatedApiClient({ getAccessToken })` beside the public `createApiClient` (details in [§6.2](#62-authentication-and-authorization-boundaries)). Dependency direction: `shared/api` defines the token-provider function type and knows nothing of Auth0 or React; `features/auth` passes the SDK's `getAccessTokenSilently`.
- **Implemented in the Task 3.9.2 prerequisite:** TanStack Query is installed and integrated: `QueryProvider` (`src/app`) creates one `QueryClient` per session identity (`useSessionIdentity`, the authentication feature's public hook: the confirmed application user, the active demo session or nobody) and cancels and clears the previous one whenever the identity changes (except on arriving from "nobody") or the provider unmounts, so cached server state cannot be shown to another identity; the provider is keyed by the cache generation, so mounted `useQuery` observers (which bind to the client they were created with) are mounted anew with it; late responses for the old identity land in a discarded cache; the cache is in memory only; defaults are no automatic retry and no refetch on window focus. **Implemented in Task 3.9.2:** the `features/workspace` feature (conversations list, creation, URL selection, stored history, catalog-driven model and routing selection, a disabled composer) on TanStack Query and the identity's client (`useAuthorizedClient`, the authentication feature's public hook). **Implemented in Task 3.9.3 (accepted):** message submission, the SSE client and the chat-run lifecycle: `shared/api/sse.ts` (a project-owned `ReadableStream` parser and explicit runtime guards over the generated event types, no validation dependency), `shared/api/chatRuns.ts` (start, status and cancel through the existing authenticated client, `parseAs: "stream"`) and `features/workspace/useChatRun.ts` (the state machine, one controller per conversation and identity, bounded status polling, explicit cancellation, `client_request_id` per logical submission). **Implemented in Task 3.9.4 (accepted):** safe Markdown rendering of assistant answers (`features/workspace/Markdown.tsx`, `react-markdown` without plugins; [§6.5](#65-provisional-vs-validated-final-content)) and the display of measured usage: the provider-reported token counts of an answer received in the view (from `run.completed`) and the server's run time (admission to finish); no cost is shown because the API states none. **Not implemented yet:** error notification beyond the Workspace's own messages. The drift check runs in CI since Task 1.6.4.
- Features call the application API only through `shared/api` (and TanStack Query hooks) — never with ad-hoc `fetch` calls. The approved Auth0 SDK is the one exception: it talks to the identity provider itself ([Engineering Standards §2.2](ENGINEERING_STANDARDS.md#22-architecture-and-imports)).
- CI regenerates the contract and fails on drift.

## 6. API and streaming architecture

### 6.1 REST API (approved scope)

- Versioned under `/api/v1`, with resource groups: auth, collections, documents, jobs, conversations, chat, research, evaluations, usage; plus `/health`.
- Request and response schemas are Pydantic models; the OpenAPI document is the contract.
- Endpoint paths, payloads and error formats are decided in the implementing stages. The generated contract (`packages/api-contract/openapi.json`) is the authoritative list of implemented endpoints. As of the Task 3.9.2 prerequisite it contains `/health`, the caller's identity (`/api/v1/me`), demo-session issuance and lookup under `/api/v1/auth`, the conversation endpoints (`/api/v1/conversations`, create, list, detail; for private and demo callers alike, owner-scoped, keyset-paged, creation rate-limited; [ADR-0009 C1–C3](adr/0009-llm-execution-budget-reservation-and-streaming.md#block-38-implementation-record)) and the chat run endpoints of [ADR-0009](adr/0009-llm-execution-budget-reservation-and-streaming.md) D14: `POST /api/v1/conversations/{id}/runs` (`text/event-stream`, C12 and C14), `GET /api/v1/chat/runs/{run_id}` and `POST /api/v1/chat/runs/{run_id}/cancel` (C8), and the read-only model catalog `GET /api/v1/models`: the Model Registry's models that the caller's principal kind may use, each with `available` and a safe `unavailable_reason` (the shared eligibility rules plus the gateway's provider configuration, the checks admission applies), the application's output cap for the kind and the provider's context window, and the automatic policies the kind may select; no prices, versions, sources, policy internals or credentials, `Cache-Control: no-store`, authenticated for private and demo callers alike. Their request contract (`RunCreateRequest`, unknown fields refused at every level) and the request-body limit on chat paths (checked before JSON parsing, also for chunked bodies) exist since Task 3.8.2 ([ADR-0009 C5](adr/0009-llm-execution-budget-reservation-and-streaming.md#block-38-implementation-record)). They accept only a selection (model key or policy name) as untrusted input; the server routes and admits in the same request. A client never supplies a routing decision, snapshot, reason, counts, estimate or version ([ADR-0009 R9](adr/0009-llm-execution-budget-reservation-and-streaming.md#block-37-implementation-record); its verification is a Block 3.8 requirement). The other resource groups follow in their stages.
- **Conversation management (Workspace extension, 2026-12-23):** `PATCH /api/v1/conversations/{id}` renames (trimmed title, 1–100 characters) and `DELETE /api/v1/conversations/{id}` deletes logically (`204`; `409` while a run is active). A deleted conversation is excluded from every user-facing conversation and run operation and answers the same `404` as an unknown or foreign one; its stored records, usage accounting and quotas are untouched, and physical retention and erasure remain a Stage 10 decision. Deletion and run admission are serialized by the owner advisory lock ([ADR-0009 conversation management record](adr/0009-llm-execution-budget-reservation-and-streaming.md#conversation-management-record-workspace-extension-2026-12-23), DI-124).
- **Decided for chat endpoints (Block 3.8):** the envelope `{"error": {"code", "message", "retry_after"?, "run_id"?, "fields"?}}` with stable codes; validation errors carry field locations, never submitted values ([ADR-0009 C1](adr/0009-llm-execution-budget-reservation-and-streaming.md#block-38-implementation-record)). The identity endpoints keep their documented `detail` format, and authentication failures keep Identity's responses on every path.
- **Implemented (Task 2.3.3, completed 2026-12-09):** `GET /api/v1/me`, the first authenticated endpoint ([§6.2](#62-authentication-and-authorization-boundaries)). Its path is the caller's own singleton resource, a documented exception to the plural-noun rule ([Engineering Standards §4.1](ENGINEERING_STANDARDS.md#41-conventions)). Domain module routes live in the owning module's API layer (`app/modules/<module>/api.py`), carry the `/api/v1` prefix on their own `APIRouter` and are included by the composition root; `app/api/` holds only process-level endpoints (`/health`). The error envelope stays Proposed: the endpoint's error responses are documented by status, description and headers only.

### 6.2 Authentication and authorization boundaries

1. **Authentication (identity provider):** the API validates the bearer token's issuer, audience, signature and expiry.
2. **Principal resolution (identity module):** maps the verified issuer and subject pair (never email) to the application user and access mode (private or demo).
3. **Resource authorization (owning module, application layer):** ownership and collection scope are enforced server-side on every request — including inside retrieval, citation resolution and tool execution. Client-provided IDs are never trusted.
4. **Quotas and budgets:** decided by identity and application policies before costly operations (LLM calls, uploads, research runs). Concurrent costly operations use atomic budget reservation or an equivalent concurrency-safe mechanism, reconciled afterwards against actual usage ([§11.3](#113-usage-quotas-and-security-audit)).

**Implemented in Block 2.2 (backend only; 2026-12-09):** `app/modules/identity/` — `access_tokens.py` (policy, verifier, reason codes, immutable `VerifiedIdentity`), `signing_keys.py` (key-set fetching, cache and parsing), `dependencies.py` (bearer parsing, `CurrentIdentity` dependency, HTTP error mapping), `configuration.py` (verifier and key-set HTTP client construction). Public interface: `CurrentIdentity`, `get_verified_identity`, `VerifiedIdentity`, plus the construction functions, `IdentityConfigurationError` and the state attribute used by the composition root. The API lifespan requires `AIEL_AUTH_ISSUER`, `AIEL_AUTH_AUDIENCE` and `AIEL_AUTH_CLIENT_ID` and creates one verifier per application instance; nothing is fetched at startup, the OpenAPI export needs no authentication settings, and `GET /health` stays public. Approved operational parameters: key-set TTL 10 minutes; unknown-key refresh cooldown 30 s; failure backoff 5 s; single-flight refresh; total fetch deadline 5 s (connect 3 s); response at most 64 KiB; at most 16 keys, RSA of at least 2048 bits, public parts only; no redirects and no proxy settings from the environment; token at most 8 KiB; clock leeway 30 s; integer NumericDates only; `jku`, `jwk`, `x5u`, `x5c` and `crit` headers rejected. No authenticated endpoint existed in Block 2.2; the first is `GET /api/v1/me` (Task 2.3.3). **Hosted verification (Task 2.4.4, 2026-12-11, manual):** a hosted RFC 9068 user access token was accepted end to end — Universal Login, the frontend's authenticated client and `GET /api/v1/me` against the development tenant ([§6.2](#62-authentication-and-authorization-boundaries)); the hosted key set had been fetched and accepted in Block 2.2.

**Implemented in Task 2.3.1 (user persistence; 2026-12-09, accepted):** `app/modules/identity/infrastructure/` — `models.py` (the `users` table) and `users.py` (data access); revision `c80d1a7929f1` (`create identity users`, after the baseline).

| Aspect | Implementation |
|---|---|
| Table `aiel.users` | `id` UUID primary key generated by PostgreSQL (`gen_random_uuid()`, version 4: no creation order or time, not enumerable); `issuer` `varchar(262)` and `subject` `varchar(255)`, both `COLLATE "C"` (exact, byte-wise comparison: JWT claims are case-sensitive, and the unique index does not depend on the operating system's collation); `created_at` `timestamptz` default `now()`. All columns `NOT NULL`; lengths follow the validated inputs (`https://` + host ≤ 253 + `/`; `sub` ≤ 255) |
| Constraints and indexes | `pk_users`; `uq_users_issuer_subject` (the external identity; its index serves lookups); `ck_users_issuer_not_empty`, `ck_users_subject_not_empty`. No other index |
| Deliberately absent | Email, profile data, roles, permissions, `updated_at` (no mutable column) |
| Data access | `find_user(session, issuer=, subject=)` and `add_user_if_absent(session, issuer=, subject=)`: plain functions on the caller's `AsyncSession` that never commit, roll back or close it; the use case owns the transaction ([§4.7](#47-transaction-ownership)). The insert is `INSERT … ON CONFLICT (issuer, subject) DO NOTHING RETURNING`, followed by a lookup on conflict: safe for concurrent first requests of the same identity at `READ COMMITTED` (verified for a concurrent commit and a concurrent rollback). Internal to the module: not part of its public interface |
| Runtime privileges | The revision revokes `UPDATE` and `DELETE` from `aiel_app` after creation ([ADR-0007](adr/0007-database-roles-schemas-and-privilege-ownership.md)): the runtime may only `SELECT` and `INSERT` users. Approved under least privilege (review, 2026-12-09); future account lifecycle operations (update, deactivation, deletion) need a separate architecture and security decision |
| Not included | Request-level provisioning and the private principal (Task 2.3.2), resource authorization and a protected endpoint (Task 2.3.3); at Task 2.3.1 no endpoint used the table and the OpenAPI document was unchanged (first use: Tasks 2.3.2–2.3.3) |

**Implemented in Task 2.3.2 (private principal; completed 2026-12-09, accepted):** `app/modules/identity/principals.py`, `provisioning.py` and the `get_private_principal` dependency in `dependencies.py`.

| Aspect | Implementation |
|---|---|
| `PrivatePrincipal` | Frozen, slotted dataclass with one field, `user_id` (the internal user UUID): the stable owner identity for authorization. No token, claims, issuer, subject, email, ORM entity, session, roles or lifecycle state; independent of Auth0. The future demo principal (Block 2.5) is a separate type |
| Provisioning use case | `provision_private_principal(session, identity)`: accepts only a `VerifiedIdentity`; in **one transaction it owns** (`async with session.begin()`) it looks the user up by the exact issuer and subject and calls `add_user_if_absent` only when absent (an existing user causes no write); returns the principal only after the commit succeeded. Requires a session without an open transaction. Failures, including a failed commit, propagate; nothing is logged |
| Dependency | `get_private_principal` depends on `get_verified_identity`, so a missing, malformed, invalid or unverifiable token is rejected with the Block 2.2 `401`/`503` responses before the database is touched. It opens its **own short-lived session** from the process's session factory (same engine and connection pool) and owns that session's transaction. **Accepted decision (Task 2.3.2 review):** provisioning and business operations have independent transaction boundaries; provisioning commits before the principal is returned, so a later failure of the endpoint's business transaction does not roll back a completed provisioning. A session object is not a physical connection: a session checks a pool connection out only when it first executes a statement and returns it when its transaction ends or it closes. In the current sequential flow the provisioning session is closed, and its connection returned to the pool, before the endpoint body runs, and the request-scoped `DatabaseSession` acquires its connection only on first use; this is a property of that flow, not a guarantee that every future combination of dependencies holds at most one connection at a time. `CurrentPrincipal = Annotated[PrivatePrincipal, Depends(get_private_principal)]`; FastAPI caches it per request, so several consumers share one provisioning. Database failures reach the sanitized database boundary (generic `500`); no principal, no endpoint call. No middleware; `GET /health` unaffected |
| Public interface | Adds `PrivatePrincipal`, `CurrentPrincipal`, `get_private_principal`. Provisioning, ORM model and data access stay internal (Import Linter contract `identity-internals-private`) |
| Database cost | Existing user: one `SELECT` per request (and an empty commit). New user: `SELECT`, then `INSERT … ON CONFLICT DO NOTHING RETURNING` (plus a `SELECT` if a concurrent request won). In the current flow the provisioning connection is returned to the pool before the endpoint's business work acquires one (see Dependency) |
| Not included | Resource authorization and the first protected endpoint (Task 2.3.3); demo principal (Block 2.5); provisioning audit records (Block 2.6); at Task 2.3.2 no production route used the dependency (first: `GET /api/v1/me`, Task 2.3.3) |

**Implemented in Task 2.3.3 (protected endpoint; completed 2026-12-09, accepted):** `app/modules/identity/api.py` (`create_identity_router`, exported by the module's public interface and included by `app/main_api.py`).

| Aspect | Implementation |
|---|---|
| Endpoint | `GET /api/v1/me` (operation `get_current_user_api_v1_me_get`, tag `identity`). Parameter `CurrentPrincipal` only: no query, path, header or body input, so a caller cannot name a user |
| Response | `200`, `CurrentUserResponse` `{"user_id": "<uuid>"}` (Pydantic, `extra="forbid"`, frozen): the principal's internal user ID only — no token, claims, issuer, subject, email, ORM entity, roles or timestamps. `Cache-Control: no-store`, so neither shared nor private caches store an identity response |
| Errors | Unchanged: `401` with `WWW-Authenticate` (missing, malformed, invalid, expired or untrusted token) and `503` (keys unavailable), both before any database access; `500` from the sanitized database boundary when provisioning or the database fails. Documented in OpenAPI by status, description and headers; no error schema (the error envelope is Proposed, [§6.1](#61-rest-api-approved-scope)) |
| Data access | None in the route. The principal comes from `get_private_principal` (own session and transaction, Task 2.3.2); the route maps it to the response and performs no further user lookup. An existing user costs one `SELECT` per request |
| OpenAPI | Bearer security (`AccessToken`) on this operation only, from its dependency; `GET /health` and the document root carry none. The committed contract (`packages/api-contract`) was regenerated; the typed client accepts `"/health" \| "/api/v1/me"` without hand-written types |

**Resource authorization rules (Task 2.3.3; binding for every private resource):**

- **Separate responsibilities.** Authentication (the identity module verifies the token) and principal resolution (the identity module maps the verified identity to a `PrivatePrincipal`) establish *who* the caller is. Resource authorization decides *what* that caller may access; it belongs to the module that owns the resource, in its application layer ([§4.2](#42-layering-approved-principle-pragmatic-application)). A valid principal does not by itself authorize access to any resource.
- **Trusted owner identity.** `PrivatePrincipal.user_id`, the internal user UUID, is the only owner identity for private resources. Ownership is never keyed by external claims (issuer, subject, email) and is always derived from the server-side principal, never from caller-supplied ownership fields (body, query, path or header values naming a user or owner).
- **Enforcement at the query boundary.** Owner-scoped reads and writes include the owner (and any applicable collection, version or deletion scope) in the database query itself, not as a filter after loading. Resources the principal may not access are never loaded into retrieval results, LLM context, citations, agent tools or any other downstream processing ([§4.5](#45-cross-module-communication-and-data-access), [Security §5](SECURITY.md#5-application-security)).
- **Status semantics** ([Engineering Standards §4.2](ENGINEERING_STANDARDS.md#42-http-error-semantics)): unauthenticated or invalid credentials → `401`; an authenticated principal attempting an operation it may not perform on a resource it can see → `403`; a resource that does not exist **or is not accessible to the principal** → `404`, so owner-scoped lookups do not disclose existence.
- **Distinct principals.** The private principal and the future demo principal (Block 2.5) remain separate types; an operation states which principal types it accepts, and neither is ever converted into the other.
- **No generic mechanism yet.** No reusable authorization helper, RBAC, ABAC, ACL or policy engine is introduced: the only resource today is the caller's own user record, which *is* the principal. Owner-scoped queries are implemented in the owning module together with its first private resource (from Stage 3); a shared primitive is added only when two modules need the same one.
- **Not yet implemented:** resource isolation for business resources (collections, documents, conversations, runs), which do not exist yet; the two-user negative matrix (Security T02) applies per feature. This is an acknowledged scope limitation, not a completed security control (Task 2.3.3 acceptance). **Isolation testing scope (approved 2026-12-09):** Stage 2 (Block 2.7) tests only the implemented identity and access mechanisms; each resource-owning module implements and verifies its own resource isolation, with negative authorization and cross-user tests, when its resources are introduced ([Implementation Roadmap, Stage 2](IMPLEMENTATION_ROADMAP.md#stage-2--identity--access-12-h-cumulative-34-h)).

**Accepted identity design (Block 2.1, [ADR-0008](adr/0008-auth0-managed-identity-provider.md)):**

- **Provider:** Auth0 authenticates (Universal Login, email and password, no public self-registration); the application owns identity mapping, authorization, isolation, the demo principal, quotas and the security audit. No Auth0 Organizations, RBAC, Fine-Grained Authorization, Token Vault or Auth0 for AI Agents.
- **Token transport:** RFC 9068 access tokens (RS256, `typ: at+jwt`) in the `Authorization: Bearer` header, obtained by the browser through `@auth0/auth0-react` (Authorization Code Flow with PKCE, in-memory cache, Refresh Token Rotation); access-token lifetime 15 minutes.
- **Validation (identity module, FastAPI dependency):** signature with the RS256 allowlist; exact issuer; audience `https://api.ai-engineering-lab.example` (a logical identifier, not a deployment URL); `exp`, `iat`, `sub`, `client_id` (the expected SPA client) and `jti`; `nbf` when present. ID tokens, other algorithms, malformed claims and token-supplied key sources are rejected. Library: PyJWT with keys fetched asynchronously by `httpx`.
- **Keys:** only from the configured HTTPS key-set endpoint; bounded cache (TTL 10 minutes, implemented in Block 2.2), 30-second unknown-key cooldown, single-flight refresh, bounded size, key count and timeouts; an expired cache is never extended after a failed refresh.
- **Failure semantics:** invalid or missing token → `401` with `WWW-Authenticate: Bearer`; trusted keys unavailable → controlled `503`; authenticated but not permitted → `403`; inaccessible resource → `404`; quota exceeded → `429`. Tokens, claims and authorization headers are never logged.
- **Identity mapping:** application users are keyed by the issuer and subject pair, never by email. Principal types: private (from a validated Auth0 token) and demo (`DemoPrincipal`, from a server-issued opaque demo session; mechanism finalized in Block 2.5). Ambiguous credentials are rejected.
- **Frontend:** the provider wraps the router in `src/app`; protected routes guard the private workspace; post-login return destinations are restricted to internal routes; authenticated requests are not retried automatically after `401` — only safe or idempotent operations, under a bounded policy, so paid operations are never duplicated.

**Implemented in Task 2.4.1 (frontend authentication foundation; completed 2026-12-10, accepted):**

| Aspect | Implementation |
|---|---|
| Configuration | **Build-time substitution, startup validation:** Vite replaces the `VITE_*` references with their values when the bundle is built (or the dev server compiles a module); the browser validates the embedded values once at startup. Changing a value needs a rebuild: there is no independently changeable production runtime configuration. `src/shared/config` (`readAuthConfig`, `parseAuthConfig`, `AuthConfigError`): `VITE_AUTH0_DOMAIN` (tenant host name; `https://<domain>/` equals the backend's `AIEL_AUTH_ISSUER`), `VITE_AUTH0_CLIENT_ID` (equals `AIEL_AUTH_CLIENT_ID`), `VITE_AUTH0_AUDIENCE` (equals `AIEL_AUTH_AUDIENCE`). Validated with the backend's rules; public build-time values, never a secret; template `apps/web/.env.example`, local values in the git-ignored `apps/web/.env.local` |
| Failure | Missing or invalid values: `main.tsx` renders a generic "Application not configured" page instead of the application and logs the names of the invalid variables, never their values |
| Provider | `src/app/AuthProvider.tsx` wraps `Auth0Provider` around `RouterProvider` in `main.tsx`; the router, routes and `AppShell` are unchanged. One provider per page load; the SDK owns all session state (no second store) |
| Flow | Authorization Code Flow with PKCE (`S256`) to Universal Login, `response_mode=query`, `audience` = the API, `redirect_uri` = the page's origin (locally `http://localhost:5173`); effective scope exactly `openid offline_access` (approved minimum, [ADR-0008 clarification](adr/0008-auth0-managed-identity-provider.md#clarification-task-241-review-2026-12-10)) |
| Token storage | `cacheLocation: "memory"`; `useRefreshTokens: true` (Refresh Token Rotation, ADR-0008 D2); no token in `localStorage` or `sessionStorage`. The SDK keeps its transient login transaction (state, nonce, PKCE verifier) in `sessionStorage` during the redirect and sets a first-party `auth0.<client ID>.is.authenticated` marker cookie after a login; neither holds a token |
| Session restoration | `useRefreshTokensFallback: true` (approved 2026-12-10, [ADR-0008 clarification](adr/0008-auth0-managed-identity-provider.md#clarification-task-241-review-2026-12-10)): a full reload clears the in-memory cache and refresh token; the SDK then attempts silent authentication through its hidden iframe (`prompt=none`, `response_mode=web_message`). It depends on browser cookie policy and an existing Auth0 session, so restoration is not guaranteed; interactive recovery is Task 2.4.2. No redirect loop or custom restoration. For its cross-tab lock the SDK uses the Web Locks API, or `localStorage` lock entries (no token) where that API is missing |
| Network | Nothing is fetched on page load before a login (verified in tests; after a login the silent-authentication iframe loads the tenant's `/authorize` page); the SDK talks to the tenant itself (authorize redirect, token endpoint), the only network access outside `@/shared/api` |
| Not included | Login and logout UI, protected routes, return-destination handling, authenticated API requests and current-user state (Tasks 2.4.2–2.4.3); verification against the real tenant (Task 2.4.4) |

**Implemented in Task 2.4.2 (authentication UI and route protection; completed 2026-12-10, accepted):** the `features/auth` feature (public interface `src/features/auth/index.ts`), composed in `src/app`.

| Aspect | Implementation |
|---|---|
| Structure | `features/auth`: `AccountControl` (header), `RequireAuth` (route guard), `AuthActionsProvider` (sign-in/sign-out coordination), `safeReturnTo` (return destinations). `app` composes them: `AuthProvider` wraps `AuthActionsProvider` inside `Auth0Provider`; `AppHeader` renders `AccountControl`; `routes.ts` wraps the Workspace route in `RequireAuth`; `main.tsx` passes the redirect callback. The SDK's state (`useAuth0`) is the only authentication state; `AuthActionsProvider` holds only which action is pending or failed |
| States | *Initializing* (SDK `isLoading`, including the login callback and silent restoration): a neutral "Checking your session…" status in the content and no account action in the header — no private content and no premature signed-out prompt. *Signed out*: "Sign in to open your workspace" with the only sign-in action; the header shows no account action (refined in Task 2.4.4, 2026-12-11: a second sign-in button in the header was redundant). *Signed in*: the Workspace and "Sign out" in the header; no name, avatar or email. *Error* (SDK `error`, for example a failed login callback): "Sign-in could not be completed" with "Sign in again" in the page; no error details |
| Route protection | A pathless layout route (`RequireAuth`) around `/workspace` renders the child routes only for an authenticated session. Shell, navigation and Not Found stay public; unavailable sections stay unavailable; no login route; no automatic redirect to Universal Login, so no redirect loop. **A user-experience boundary only:** the bundle is public and the API authorizes every request ([§6.2](#62-authentication-and-authorization-boundaries)) |
| Sign-in | `loginWithRedirect` with `appState.returnTo` = the current path (validated); Universal Login only, no credential forms. All sign-in controls share one pending action (`AuthActionsProvider`): the control is disabled and shows "Signing in…"; a second click, even before re-rendering, starts nothing. A failed start shows "Sign-in could not be started. Try again." |
| Callback and return | `onRedirectCallback` navigates the router (`replace`) to `safeReturnTo(appState.returnTo)`: only a same-origin path is accepted — checked on the value and again on its normalized path, so dot segments cannot produce a protocol-relative `//host` — query and fragment are dropped, everything else falls back to `/workspace`. This also removes `code` and `state` from the address. The index redirect keeps the query, because Auth0 returns to the origin (`redirect_uri`). After a failed callback the guard removes the authorization response from the address |
| Sign-out | `logout` with `returnTo` = the application's origin (the tenant's logout endpoint ends its session). The control shows "Signing out…" while the page leaves; nothing claims a completed sign-out. A failure shows "Sign-out failed. You may still be signed in." and keeps the signed-in interface |
| Session restoration | Unchanged from Task 2.4.1 (iframe fallback). A failed silent restoration (`login_required`) leaves the SDK unauthenticated, so the sign-in prompt is the recovery action. Returning from the back-forward cache re-enables the controls |
| Logging | Nothing about authentication is logged; SDK errors are never shown |
| Not included | Authenticated API requests, API `401` recovery and current-user state (Task 2.4.3); real-tenant verification (Task 2.4.4); public demo access (Block 2.5) |

**Implemented in Task 2.4.3 (authenticated API client and application identity; completed 2026-12-10, accepted):**

| Aspect | Implementation |
|---|---|
| Client | `shared/api`: `createApiClient` unchanged (public requests never carry credentials); `createAuthenticatedApiClient({ getAccessToken, baseUrl?, fetch? })` wraps openapi-fetch's `fetch`. On the final request (after any per-request `baseUrl`, header or middleware): a destination other than the client's validated API origin rejects with `UnexpectedDestinationError` before a token is requested; an aborted signal rejects before and after token acquisition; the token from `getAccessToken` is set as `Authorization: Bearer` (replacing any caller value); `redirect: "error"` so the token never follows a redirect; a provider failure rejects with `AccessTokenError` (fixed message, no cause) and nothing is sent. No token cache in the client: it asks the provider once per request. That call does not mean a network request or a new token: the SDK serves a valid access token from its in-memory cache and contacts Auth0 only to renew it (refresh token, or the iframe fallback) |
| Dependency direction | `shared/api` exports the `AccessTokenProvider` function type and `AccessTokenError`; it imports neither Auth0 nor React. `features/auth` supplies `getAccessTokenSilently` (access tokens for the configured audience; never the ID token) and maps SDK error codes that need interaction (`login_required`, `consent_required`, `interaction_required`, `account_selection_required`, `missing_refresh_token`, `invalid_grant`) to `AccessTokenError(interactionRequired: true)` |
| Application identity | `features/auth/CurrentUserProvider` (inside `AuthActionsProvider`): after the SDK reports a session, `GET /api/v1/me` once per session through the authenticated client; the identity is the API's `user_id` (generated `CurrentUserResponse` type), never profile data, email or token claims. State `idle` / `loading` / `ready` / `failed(reason)`, held apart from the SDK's state; no global store. A new session object per SDK session — a sign-in, or a change of the SDK's account (`user.sub`), which can happen without a signed-out transition when a renewal through the iframe fallback returns another Auth0 account; `sub` is only a change signal, never the identity — and an attempt counter tag every result, so a late response of an earlier session or attempt is never shown; leaving the session or unmounting aborts the request; the identity disappears as soon as the SDK session ends. React StrictMode in development aborts and repeats the first request; production sends one |
| Route guard | `RequireAuth` renders private content only when the identity is `ready`; before that "Loading your workspace…". The internal `user_id` is not displayed |
| Errors and recovery | Token needs interaction or API `401` → "Your session has expired" with **Sign in again** (interactive; no automatic redirect); `403` → "Access to the workspace was denied" (no retry); `503` or another token failure → "The workspace is temporarily unavailable" with **Try again**; network failure → "The server could not be reached" with **Try again**; `500` and other statuses → "The workspace could not be loaded" with **Try again**; cancellation → ignored. No automatic retry of any authenticated request; an unavailable backend never shows the signed-out state (the header keeps "Sign out"). No token, provider error or response body is shown or logged |
| Not included | Real-tenant and real-API verification (Task 2.4.4); demo principal (Block 2.5); other private endpoints |

**Verified in Task 2.4.4 (hosted authentication; completed 2026-12-11):** manual verification by the developer on the Auth0 development tenant with the local frontend and API and the persistent development database — Universal Login, callback and authenticated Workspace; the API validated the hosted RFC 9068 access token and `GET /api/v1/me` returned the internal user ID (just-in-time provisioning); a page reload restored the session without interactive login; logout returned to the signed-out state; a second login succeeded; a read-only database check found exactly one user for the identity and no duplicate issuer/subject pair. Tenant configuration as required by ADR-0008, including disabled self-registration, was confirmed by the developer in the Dashboard. **Final authentication UI:** signed out, the Workspace prompt holds the only sign-in action and the header shows no account action; signed in, the header shows "Sign out"; initialization shows a neutral status; errors offer their recovery action in the page. This is manual hosted evidence; the automated tests remain synthetic (simulated tenant, test-owned API answers) and independent of the tenant.

**Implemented in Block 2.5 (private and public demo access; completed 2026-12-14, accepted):** the separate `DemoPrincipal` and anonymous demo sessions ([ADR-0008 D6](adr/0008-auth0-managed-identity-provider.md)).

| Aspect | Implementation |
|---|---|
| Principals | `DemoPrincipal(session_id, expires_at)` beside `PrivatePrincipal(user_id)`: unrelated frozen types, never converted into each other; each endpoint declares the one it accepts (`CurrentDemoPrincipal` or `CurrentPrincipal`). No endpoint accepts both yet |
| Persistence | Identity table `demo_sessions` (revision `5d83dc2409b1`): `id` (UUID), `token_hash` (SHA-256, 32 bytes, unique), `created_at`, `expires_at` (check: after `created_at`). The runtime role has `SELECT` and `INSERT` only; sessions are never updated |
| Credential | Server-issued opaque token, 256 bits (`secrets.token_urlsafe(32)`); only its hash is stored; returned once, never logged, persisted or put in a URL. Sent as **`Authorization: Demo <token>`** — a scheme separate from `Bearer`. Fixed lifetime of two hours from the database clock, no renewal |
| Endpoints | `POST /api/v1/auth/demo-sessions` (anonymous; `201` with `{token, expires_at}`, `no-store`; any `Authorization` header → `400`); `GET /api/v1/auth/demo-sessions/current` (`DemoSession` scheme; `{expires_at}`, `no-store`). OpenAPI: `DemoSession` (HTTP scheme `Demo`) on the current-session operation only, `AccessToken` (Bearer) on `/api/v1/me` only, none on creation and `/health` |
| Separation | `get_demo_principal` accepts only the `Demo` scheme and never consults the identity provider; `get_verified_identity` accepts only `Bearer` and never consults demo sessions. A Demo token on a private endpoint and a Bearer token on a demo endpoint are rejected (`401`) before any database access; one `Authorization` header at most, so mixed credentials are rejected; no fallback in either direction. Unknown or expired sessions → `401` (`Demo error="invalid_token"`), expiry checked in the query |
| Frontend | `features/auth/DemoSessionProvider` (inside `CurrentUserProvider`, apart from the SDK and the application identity): explicit start from the signed-out Workspace prompt ("Explore the demo"), creation through the public client, confirmation with the authenticated client's `Demo` scheme; token in memory only (a reload returns to signed out); one pending start at a time; attempt numbers discard late results after "End demo" or private access; expiry or rejection → signed out with a notice, never a new session by itself; private access always takes precedence. Demo mode renders the Workspace's honest empty state with a persistent "Demo" indicator and "End demo" in the header |
| Not included | Issuance limits, per-session and demo-wide limits and security audit records (Block 2.6, below); server-side revocation ("End demo" only discards the local token); expired-row cleanup and retention (Stage 10); demo collections and content (from Stage 4–6). The demo endpoints must not be deployed publicly before Block 2.6 |

**Implemented in Block 2.6 (quota foundation and security audit; completed 2026-12-14, accepted):** persistent quota enforcement owned by Identity and durable security audit records owned by shared telemetry ([§11.3](#113-usage-quotas-and-security-audit), [ADR-0008 D6, D7](adr/0008-auth0-managed-identity-provider.md)).

| Aspect | Implementation |
|---|---|
| Quota scopes | `app/modules/identity/quotas.py`, a closed set: `private_user` (internal user ID), `demo_session` (demo session ID), `demo_global` (shared by all demo sessions), `demo_issuance` (shared by all anonymous callers). Subjects come only from the server-side principal; shared scopes use the nil UUID. No client IP address, header or other caller value is part of a key |
| Policies | Separate types: `PrivateQuotaPolicy(per_user)` with `consume_private_quota(session, PrivatePrincipal, …)`; `DemoQuotaPolicy(per_session, demo_wide)` — both required — with `consume_demo_quota(session, DemoPrincipal, …)`, which always counts the session and the shared demo budget. Each rejects the other principal and policy type. `QuotaLimit(action, limit, window)`: action a lowercase identifier, limit 1 to 10⁹, window whole seconds from 1 s to 31 days; amounts 1 to 10⁹. No production consumer of the private, per-session or demo-wide scopes yet: no costly operation exists; Stage 3 attaches real actions and limits |
| Algorithm | Fixed windows aligned on the database clock (`date_bin` from the Unix epoch; daily windows start at 00:00 UTC). Table `quota_counters` (revision `9b4e2f7c1a3d`), key scope, subject, action, window length, window start; `used` and `rejected` counts. Consumption is one conditional upsert per limit (`INSERT … SELECT … WHERE amount <= limit ON CONFLICT DO UPDATE SET used = used + amount WHERE used + amount <= limit RETURNING used`): PostgreSQL's row lock serializes concurrent admissions of one key, so `used` never exceeds the limit at `READ COMMITTED`, and the initial insert is guarded as well. Known limitation: up to twice a limit can be admitted within one window length that spans a window boundary |
| Transactions | The caller owns the transaction; quota functions never commit, roll back or close the session. All limits of one admission are consumed in that transaction in a fixed key order (reduces, but does not rule out, deadlocks; a deadlock aborts one transaction, which fails closed). An exceeded limit raises `QuotaExceededError` (with `retry_after`): the caller rolls back, undoing every other limit and the protected change. A second short transaction (`record_quota_rejection`) then increments `rejected` on the exact counter and window that rejected the request — preserved across a window rollover — and writes one `quota.exceeded` audit record only when that count becomes 1, so concurrent rejections produce exactly one record per counter window |
| Demo issuance | `POST /api/v1/auth/demo-sessions`: one transaction consumes the shared hourly and daily issuance limits (`AIEL_DEMO_ISSUANCE_LIMIT_PER_HOUR`, default 30; `AIEL_DEMO_ISSUANCE_LIMIT_PER_DAY`, default 200; validated integers 1–100 000), inserts the session and writes `demo_session.issued`. A reached limit → `429` with `Retry-After` (whole seconds until the exceeded window ends, database clock, at least 1) and `Cache-Control: no-store`; the OpenAPI contract documents it. Credential checks (`400`) run first. The frontend is unchanged: a `429` shows the existing failed-start state |
| Security audit | `app/infrastructure/telemetry/audit.py`: table `security_audit_events` (`id`, `occurred_at`, `event_type`, `reason_code`, `subject_kind` ∈ `private_user`/`demo_session`/`anonymous`, `subject_id`), with check constraints for lowercase dotted codes and subject consistency; no free-form metadata, token, claim, header, IP address, user agent, path or request content. `record_security_event` inserts in the caller's transaction with an application-generated ID and without `RETURNING`, because the runtime role has `INSERT` only. Telemetry validates the shape and owns no policy; Identity decides the events |
| Audit events | `demo_session.issued` (session ID; same transaction as the session), `user.provisioned` (internal user ID, only when just-in-time provisioning inserted the user; same transaction), `quota.exceeded` (requester, reason `<scope>.<action>`; first rejection per counter window). Authentication failures stay in sanitized application logs only |
| Failure behavior | Fail closed: a failed quota, session or audit write rolls back the whole protected transaction; the client receives the existing sanitized `500` and nothing is issued or provisioned. A failed rejection-accounting write also answers `500` |
| Privileges | `quota_counters`: runtime `SELECT`, `INSERT`, `UPDATE` (needed by the upsert); `DELETE` revoked. `security_audit_events`: runtime `INSERT` only (`SELECT`, `UPDATE`, `DELETE` revoked; no `TRUNCATE`). Both owned by `aiel_migrator`; reading the audit is an operator task |
| Not included | Trusted-proxy configuration, client-IP-based limits and platform-level abuse protection; retention and cleanup of counters and audit records (Stage 10); audit access review (Stage 9); request correlation IDs (with the observability baseline); monetary budgets, token accounting, reservation and reconciliation, and the application admission that composes these mechanisms before provider execution (Stage 3). Rejected requests still cost database work; a single caller can exhaust the global issuance limit (an availability risk, not a cost risk). The issuance limit is neither DDoS protection nor a monetary cost cap. Completing Block 2.6 is not a production deployment approval |

**Verified in Block 2.7 (identity isolation tests and Stage 2 closure; 2026-12-14):** the implemented identity and access mechanisms were reconciled against their tests; one integration test was added (two demo sessions resolve to their own session IDs, and expiring one leaves the other usable). No production code, boundary or contract changed. The requirements-to-evidence matrix is in [Project Status](PROJECT_STATUS.md#block-27--isolation-tests--stage-closure). Business-resource isolation is not part of Stage 2: each resource-owning module implements and verifies it, with two-user negative tests, when its resources are introduced (from Stage 3). Completing Stage 2 is not a production deployment approval.

### 6.3 SSE event contracts (approved event set)

`run.started`, `message.delta`, `retrieval.completed`, `citation.added`, `tool.started`, `tool.completed`, `usage.updated`, `run.completed`, `run.cancelled`, `run.failed`.

- Each event type has its own typed, validated schema, published as part of the contract.
- **Accepted envelope:** `type`, `run_id`, monotonically increasing per-run `sequence`, timestamp and a typed `data` payload.
- **Transport (accepted in [ADR-0009](adr/0009-llm-execution-budget-reservation-and-streaming.md) D14):** `POST` returning `text/event-stream`, consumed by a small project-owned `fetch` + `ReadableStream` parser (supports `Authorization` headers and request bodies, unlike native `EventSource`); no SSE client dependency.

### 6.4 Streaming lifecycle, cancellation and errors

Accepted principles:

| Concept | Guarantee |
|---|---|
| **Authoritative run state** | Persisted server-side. Every run reaches exactly one terminal state — completed, cancelled or failed — which is persisted before the corresponding terminal event is emitted. |
| **Streaming events** | Best-effort delivery. A disconnected client may miss any event, including the terminal event. |
| **Client-side provisional content** | Built from `message.delta` events; never treated as verified or as the record. |
| **Validated final content** | The persisted final message, citations and usage, available through the API regardless of stream delivery. |

- **Recovery:** the API provides a way to retrieve the authoritative status and final result of a run. A client that reconnects, reloads or loses the stream reconciles against it.
- **Duplicates and ordering:** events carry a per-run `sequence`; the client applies each sequence number at most once and ignores duplicates and stale events.
- **Cancellation (Stage 3 request-task execution; canonical record [ADR-0009](adr/0009-llm-execution-budget-reservation-and-streaming.md) D14; accepted design, implemented in Block 3.8: [ADR-0009 C8, C9 and C12](adr/0009-llm-execution-budget-reservation-and-streaming.md#block-38-implementation-record)).** Five things are kept apart:

  | Concept | Meaning |
  |---|---|
  | Explicit cancellation | The client calls the cancel API, which records `cancel_requested_at` (idempotent, `202`). The `202` means the request was recorded, not that the run stopped. The streaming request's supervisor reads the flag on a one-second timer, as one short database read outside any transaction in its own task (so a slow check cannot delay the run deadline, the heartbeat or a disconnect); it does not read it on every provider event. When it sees the flag it stops the work it controls and the run finalizes `cancelled`. The one-second interval is a polling period, not a guaranteed end-to-end latency: the time to the end also includes the read, stopping the provider stream and the committed finalization. Cancellation is asynchronous and races the run's own end: the conditional terminal transition decides (D9), so a run can still end `completed` or `failed` (a provider error, the output limit, the deadline) before the flag is seen, and the committed state is authoritative. The Workspace then says the run ended before it could be stopped |
  | Own-stream disconnect | In Stage 3 a run executes inside the request task that streams its events. When the client closes that stream, the task is cancelled, and shielded finalization persists `cancelled (client_disconnected)`. An already committed terminal state is never overwritten: the conditional terminal transition decides every cancellation/completion race (D9). Aborting any other request, for example a status read, cancels nothing |
  | Local task cancellation | The application stops its own work and closes the provider stream |
  | Provider-side cancellation | Not established. Closing the provider stream is never evidence that the provider stopped processing or billing |
  | Financial settlement | A cancelled or disconnected attempt is settled as possibly executed, estimated and at least at its reservation, unless final usage was received. It is never released ([ADR-0009 I9](adr/0009-llm-execution-budget-reservation-and-streaming.md#block-36-implementation-record-accepted-2026-12-16); implemented for attempts in Block 3.6) |

  Partial output of a cancelled or failed run is persisted as `incomplete` and excluded from later context. There is no event replay.
- **No over-promising:** provider work already in flight may still complete and be billed; costs already incurred are recorded as measured or estimated usage, not reversed.
- **Errors:** provider, validation, budget and authorization failures map to the failed terminal state with a safe, non-sensitive error code; details go to redacted telemetry.
- **Mechanisms (accepted in [ADR-0009](adr/0009-llm-execution-budget-reservation-and-streaming.md) D9, D14, Block 3.1; details confirmed in Blocks 3.6–3.9):** no event replay — reconnection reconciles through `GET /api/v1/chat/runs/{run_id}`; run creation idempotent per `client_request_id` and one active run per conversation; conditional terminal transitions; explicit `POST /api/v1/chat/runs/{run_id}/cancel` polled by the run's supervisor once a second, even when the provider is silent (a polling period, not a guaranteed latency; the run may reach another terminal state first and the committed state is authoritative); own-stream disconnect finalizes `cancelled (client_disconnected)` unless a terminal state is already committed; partial output persisted as `incomplete` and excluded from later context; lazy stale-run recovery (no background platform) coordinated with reservation settlement. Closing a provider stream is not evidence that remote execution or billing stopped.

### 6.5 Provisional vs validated final content

- `message.delta` content is **provisional**: displayed as in-progress and never presented as verified.
- Citation validation happens server-side; only validated citations are emitted as `citation.added` or included in the final result.
- `run.completed` carries the final persisted message, including validated citations and grounded/LLM-only mode.
- **Accepted — safe rendering of untrusted content** (model output, document text, source previews, tool results):
  - Markdown is rendered without raw HTML execution; `dangerouslySetInnerHTML` is never used for untrusted content.
  - Links are restricted to safe protocols, and external links open without opener access.
  - Untrusted Markdown never loads external images or other remote resources automatically.
  - Source previews and tool results are rendered as text.

## 7. Data and persistence architecture

### 7.1 Store responsibilities

| Store | Responsibilities |
|---|---|
| PostgreSQL (relational) | System of record for all domain entities, job queue, usage, evaluation results and audit events |
| pgvector | Chunk embeddings; exact cosine search baseline, then HNSW comparison |
| PostgreSQL full-text search | Lexical retrieval and input to hybrid fusion. Exact identifier lookup (for example ADR numbers) is a requirement; full-text search alone does not guarantee it, and the mechanism is **Deferred** to Stage 5 |
| Object storage | Original uploaded files, addressed by opaque keys; never served publicly without authorization |

### 7.2 Conceptual entities and ownership

| Entity | Owning module |
|---|---|
| Users, demo sessions, quota counters; budget windows, reservations and reservation scopes (the only financial state) | identity |
| Collections, documents, document versions, chunks, embeddings | knowledge |
| Ingestion processing and step state | ingestion. The generic `jobs` queue and the object storage port are shared infrastructure ([ADR-0010](adr/0010-document-ingestion-and-durable-jobs.md) D1) |
| Conversations (the only place ownership is stated), chat runs, messages, chat citations, chat attempts with their routing decision (`chat_attempts` since Block 3.6, routing columns Block 3.7; `conversations`, `chat_runs`, `chat_messages` since Block 3.8, [ADR-0009 C2](adr/0009-llm-execution-budget-reservation-and-streaming.md#block-38-implementation-record); citations Stage 6) | conversations |
| Agent runs, tool executions | research |
| Evaluation datasets, runs, results | evaluations |
| Usage records | Normalized by the LLM infrastructure; recorded by shared telemetry as insert-only history (`llm_usage_records`, Block 3.6), never as financial state; quota and budget decisions belong to identity and the application use cases |
| Security audit events | Durable, restricted-access persistence through shared telemetry (**Accepted**); not only ordinary logs |

The final schema, constraints and indexes are defined before migrations in the relevant stage. No schema is defined here.

### 7.3 Document versioning and activation (approved behavior)

- A document has many versions and at most one **active** version.
- A new version becomes active only after successful indexing. Activation switches the document's active-version reference atomically in a single transaction owned by Knowledge.
- If an update fails, the previously active version remains active and searchable.
- Each embedding records the embedding model and dimensions. An incompatible change requires reindexing; search never mixes incompatible embeddings.

**Accepted invariants:**

- An outdated job must not overwrite a newer active version: a version older than the currently active one is never activated.
- Concurrent indexing and retries must not corrupt active-version selection.
- A deleted document or version is never resurrected by a stale ingestion job.
- Activation verifies the current state at commit time: document and version not deleted, version newer than the currently active one, and the job still holding a valid lease and fencing token ([§8.1](#81-model-approved)). If any check fails, nothing is activated.

**Version lifecycle.** The Stage 4 states, transitions and invariants are **decided** in [ADR-0010 D2](adr/0010-document-ingestion-and-durable-jobs.md#d2--entities-version-lifecycle-and-invariants-approved-column-details-proposed): version numbers are allocated monotonically per document, a document has at most one active version belonging to it, `deleted` is terminal, and **Stage 4 ends at an explicit `parsed` state**; `indexed`, `active`, `inactive` and `superseded` and the activation algorithm are Stage 5. The diagram below is the **conceptual full lifecycle**; `parsed` (between `processing` and `indexed`) is a state of its own:

```mermaid
stateDiagram-v2
    [*] --> uploaded
    uploaded --> processing: claimed job starts (fenced)
    uploaded --> retry_pending: lease expired before processing began, attempts remain
    uploaded --> failed: lease expired before processing began, attempts exhausted
    processing --> parsed: text extracted and chunks persisted (end of Stage 4)
    parsed --> indexed: embeddings persisted (Stage 5)
    parsed --> deleted
    processing --> retry_pending: step failed, retries remain
    retry_pending --> processing: bounded retry
    retry_pending --> retry_pending: lease expired, attempts remain
    retry_pending --> failed: lease expired, attempts exhausted
    processing --> failed: retries exhausted or invalid input
    failed --> retry_pending: explicit manual retry
    indexed --> active: activation guard passes
    indexed --> superseded: newer version already active
    active --> inactive: newer version activated
    uploaded --> deleted
    processing --> deleted
    retry_pending --> deleted
    failed --> deleted
    indexed --> deleted
    active --> deleted
    inactive --> deleted
    deleted --> [*]
```

`processing` covers parsing; `parsed` is persisted before any embedding exists. `deleted` is terminal: work still running for a deleted version cannot move it back into any other state.

### 7.4 Source and citation provenance

- Stable identifiers for source document, version and chunk; chunks carry location metadata (for example page or heading path).
- A citation references the message, the chunk and the version it was retrieved from.
- Citation validation checks that every cited ID belongs to the set of passages actually retrieved and authorized for that run. A valid ID does not prove factual support; support is assessed by evaluations.
- Outdated versions are not treated as current truth: retrieval searches active versions only, while existing citations keep pointing to the version they used.

### 7.5 Consistency boundaries

- Transactions stay within one module's tables wherever possible ([§4.7](#47-transaction-ownership)).
- Database and object storage cannot share a transaction. **Accepted:** write the object first under a new opaque key, then commit the database record; orphaned objects are removed by a cleanup job.
- Orphan cleanup must not delete objects still being registered: it applies a grace period, rechecks database references immediately before deleting and is idempotent. **Decided** in [ADR-0010 D4](adr/0010-document-ingestion-and-durable-jobs.md#d4--upload-storage-and-registration-approved-mechanisms-proposed): a 15-minute grace period (longer than the 120 s upload deadline) and a per-key advisory lock shared by registration and cleanup. Registration verifies under the lock that the final regular file exists; cleanup rechecks references and unlinks under the same lock, so a reference to a missing object is never committed. Only bounded local metadata and unlink operations run under the transaction. Abandoned temporary files are handled separately, and storage keys are never reused.
- Job enqueueing is transactional with the state change that requires it.

### 7.6 Authorized deletion and cleanup

- Deletion is authorized server-side against ownership and collection scope.
- **Accepted:** deletion first marks the document or version as deleted (logical deletion, immediately excluded from retrieval), then a durable cleanup job removes chunks, embeddings and stored objects with retries.
- The historical citation lifecycle after deletion (retain metadata with a "source deleted" marker vs remove) remains **Deferred** ([§13](#13-deferred-decisions)).

## 8. Background processing

### 8.1 Model (approved)

- Durable jobs stored in PostgreSQL; executed by a separate worker process from the same codebase. No external queue framework.
- **At-least-once execution:** a job may run more than once. Atomic claiming prevents two workers from claiming the same available job, but it does not guarantee exactly-once execution, and after a lease expires a stale worker may still be running.
- **Atomic claiming and lease ownership:** a claim grants a time-limited lease; the worker renews it with heartbeats.
- **Stale-job recovery:** a job whose lease expired becomes claimable again. A guarded expiry transition re-queues it (with backoff) or fails it, together with its version state, and only a queued job is claimed ([ADR-0010 D3](adr/0010-document-ingestion-and-durable-jobs.md#d3--durable-jobs-approved-parameters-mechanism-proposed)).
- **Fencing:** every claim issues a new fencing token (or an equivalent mechanism). Result commits and state transitions are accepted only if the token is still current, so a stale worker cannot commit results.
- **Idempotent processing:** every job and pipeline step can run more than once without duplicate effects.
- **Bounded retries and explicit failure states:** retries use backoff; a job that exhausts retries enters an explicit failed state with a recorded reason and can be retried explicitly.
- Failure, recovery and concurrent processing are tested.

### 8.2 Ingestion job behavior

- Pipeline steps: validate → extract → normalize → chunk → batch embed → persist → activate.
- **Stage 4 runs the first four steps** (validate → extract → normalize → chunk) and persists the version as `parsed` with its chunks; batch embedding, indexing and activation are Stage 5 ([ADR-0010](adr/0010-document-ingestion-and-durable-jobs.md)).
- Step progress is persisted, so a retry resumes or safely recomputes; re-running a step for a version replaces that version's chunks and embeddings rather than appending (idempotency).
- Partial failures (storage read failure, provider error, database error) fail the step, keep the previous active version intact and leave the job retryable.
- Version activation is the final step. It happens only after all chunks and embeddings for the version are persisted, and only if the activation guard in [§7.3](#73-document-versioning-and-activation-approved-behavior) passes.

### 8.3 Deferred details

**Implemented in Block 4.3 (2026-12-25; pending Architect acceptance)** as decided (design, 2026-12-24) in [ADR-0010 D3](adr/0010-document-ingestion-and-durable-jobs.md#d3--durable-jobs-approved-parameters-mechanism-proposed): the `jobs` table; a job-only atomic `SKIP LOCKED` claim of due queued jobs with attempts remaining; expired running jobs recovered by a separate guarded transition that applies the backoff or fails the job and the version atomically; a 60 s lease renewed every 10 s; a monotonically increasing fencing token that manual retry never resets; three attempts in total with 5 s and 30 s backoff; database time only; fenced result commits that verify job ownership, an unexpired lease and the right target state (non-deleted for ingestion, deleted for cleanup); one global lock order; and a separate least-privilege `aiel_worker` database role with explicit column grants. **Finalized in Block 4.3 before implementation:** deletion cancels *queued* ingestion jobs only (the application role never touches a lease); a deleted version immediately blocks every further result commit, the current worker cancels its own obsolete job and clears the lease, and recovery cancels an expired obsolete one; expiry is job-kind-specific (version states change atomically only for `ingest_version`; `cleanup_version` changes the job only and leaves the deleted version and its storage accounting untouched; `cleanup_orphans` is job-only). The worker runs as `python -m app.main_worker`, claims only kinds that have a registered handler, and starts with concurrency 1, a 1 s poll and a 5 s recovery sweep; the production handlers belong to Blocks 4.4 and 4.5.

## 9. AI architecture

### 9.1 Components and boundaries

Component responsibilities restate approved requirements; the **Location** column is **Accepted**, except where marked otherwise.

| Component | Location | Responsibility | Boundary |
|---|---|---|---|
| LLM Gateway | Shared infrastructure (`llm`) | Executes one decided call through a provider adapter: messages, structured outputs, streaming, timeouts and the absolute deadline; pure revalidation of an immutable, single-use execution grant (model, parameters, data class, capabilities, caps, reserved amount) immediately before the provider request; normalized errors, usage and execution evidence ([§9.5](#95-model-selection-and-routing)) | Only component that imports provider SDKs for completions; never switches model or provider; never retries; imports no domain module or database. Authorization, quota, budget reservation, retries and settlement are done by the calling application use case, which issues the grant ([ADR-0009](adr/0009-llm-execution-budget-reservation-and-streaming.md) D1, D8) |
| Embedding provider contract | Shared infrastructure (`llm`) | Batch embedding with model and dimension metadata | Separate from the LLM Gateway contract |
| Prompt and context management | conversations, research | Versioned prompt templates; token-budgeted context assembly; history management | Retrieved text is inserted as clearly delimited, untrusted data |
| Ingestion pipeline | ingestion | Validation, extraction, normalization, structure-aware token chunking with overlap, batch embedding | Runs only in the worker |
| Retrieval pipeline | retrieval | Authorization scope → query processing/embedding → exact cosine → HNSW → full-text search → RRF → reranking/deduplication | Always receives an authorization context; searches active versions only |
| Chat RAG orchestration | conversations | Retrieval → context → LLM → citation validation → grounded answer or abstention; LLM-only mode for comparison | Distinguishes grounded from LLM-only answers; no separate RAG module |
| Citation validation | Reusable contract owner **Deferred** to Stage 6 (retrieval is a candidate); chat citations persisted by conversations | Maps cited IDs to the authorized evidence retrieved for the run; drops or flags invalid citations | Deterministic, server-side; usable by conversations, research and evaluations; does not assess groundedness |
| Agent research workflow | research | Tool registry, bounded loop, explicit state, checkpoints, human approval, observable tool events | Read-only tools; limits on iterations, tool calls, time, tokens and cost |
| MCP integration | Shared infrastructure (`mcp`) + MCP server entry point | MCP client adapter for restricted external tools; MCP server exposing authorized knowledge to Claude Code | Isolated from the core RAG pipeline |
| Evaluations and observability | evaluations, telemetry | Dataset runs, metrics, judges, dashboards; traces and usage | Paid runs separate from CI; evaluations do not create user conversations |
| Model Registry | Shared infrastructure (`llm`) ([ADR-0006](adr/0006-model-registry-and-routing.md)) | Provider-independent model identifiers, capabilities, context limits, data-handling classification, versioned pricing | No provider calls; no selection decisions |
| Model Router | Shared infrastructure (`llm`) ([ADR-0006](adr/0006-model-registry-and-routing.md)) | Manual selection and authorized automatic routing; model eligibility and remaining-budget evaluation; bounded escalation decisions with recorded reason | No execution, retry or silent fallback; a decision does not authorize spending; task profiles come from the calling use case |

**Accepted — no model-driven tools in ordinary chat.** The LLM-only and chat RAG flows do not expose model-driven tool invocation. Application-controlled operations — retrieval, embedding generation and other internal pipeline steps — remain allowed. Model-driven tool execution exists only in the bounded Agent Research workflow. A tool request unexpectedly generated by the model in ordinary chat is never executed; it is handled as an anomaly.

### 9.2 Approved implementation progression

1. **Native provider SDK** behind the LLM Gateway before LangChain.
2. **Exact vector search** before HNSW and other optimizations.
3. **Baseline RAG** before hybrid search, reranking and query rewriting.
4. **Native tool calling** and a bounded loop before LangGraph orchestration.
5. **Single-agent baseline** before the required comparative multi-agent experiment.

Each step is measured before the next optimization is kept.

### 9.3 Agent research boundaries

- Tools are read-only: search authorized documents, source details, structured calculations and summaries.
- Run state: request, status, messages, explicit plan, sources, tool results, iteration count, usage, errors, final report.
- Limits: maximum iterations and tool calls, timeouts, token and cost budgets, cancellation, checkpoints and recovery, human approval for consequential actions.
- Human approval is an **additional** gate for allowed tools. It can never authorize a tool outside the allowlist or an action outside the read-only, bounded scope.
- No unrestricted shell, filesystem, network or database-write access.
- Observable tool events are streamed; hidden model reasoning is never displayed.
- Multi-agent: the single-agent workflow is the baseline; one comparative single- vs multi-agent experiment on equivalent tasks is required; additional multi-agent capability is kept only when evidence justifies it; no distributed multi-agent platform.

### 9.4 MCP isolation

- MCP is not ordinary tool calling and is not part of the RAG request path.
- **MCP client (P1 extended):** external MCP tools are exposed to the research tool registry only through an allowlisting adapter with input/output validation and explicit permissions.
- **MCP knowledge server (P1 extended) — Accepted:** a separate process acting as a restricted API client:
  - no direct database credentials;
  - scoped, revocable credentials with an explicit principal and resource scope;
  - read-only, authorized API capabilities only;
  - server-side authorization on every request, with no access to other users' data.
- **Deferred to Stage 7:** transport, credential issuance and authentication mechanism for the MCP server.
- **Minimum (P0):** at least one verified restricted integration; which side (client or server) implements the minimum scenario is **Deferred** to Stage 7.

### 9.5 Model selection and routing

The scope and constraints are **Approved** ([Project Brief §5.11](PROJECT_BRIEF.md#511-model-selection-and-routing), 2026-12-05). The component design is **Accepted** in [ADR-0006](adr/0006-model-registry-and-routing.md) (2026-12-05); concrete mechanisms are designed in the stage that implements them (Stage 3 baseline, [§13](#13-deferred-decisions)).

```mermaid
flowchart LR
    uc["Use case<br/>(conversations, research, evaluations)"]
    router["Model Router<br/>selection mode, policy checks,<br/>decision + reason"]
    registry[("Model Registry<br/>capabilities, limits,<br/>versioned pricing")]
    gateway["LLM Gateway<br/>revalidate grant, execute,<br/>normalize usage and errors"]
    providers[["OpenAI / Anthropic adapters"]]
    telemetry["Telemetry<br/>requested vs actual model, reason,<br/>tokens, estimated cost, latency"]

    uc -- "task profile + selection mode" --> router
    router --> registry
    router -- "decision or typed refusal" --> uc
    uc -- "reserve budget (Identity),<br/>claim attempt, issue grant" --> gateway
    gateway -- "outcome, usage, evidence" --> uc
    gateway --> registry
    gateway --> providers
    gateway --> telemetry
```

- **Implementation status (Block 3.3, completed 2026-12-15):** the LLM Gateway contract, pure grant revalidation and the OpenAI adapter exist in `app/infrastructure/llm/` ([Project Status](PROJECT_STATUS.md#block-33--llm-gateway--openai-adapter)); the Anthropic adapter on the same contract was added in Block 3.4 (completed 2026-12-15; [Project Status](PROJECT_STATUS.md#block-34--anthropic-adapter--normalization-parity)); token and cost accounting over the normalized usage (`accounting.py`: input estimate, worst-case estimate, calculated cost and attempt cost record) was added in Block 3.5 (completed 2026-12-16; [Project Status](PROJECT_STATUS.md#block-35--token--cost-accounting)). Block 3.6 (completed 2026-12-16; [Project Status](PROJECT_STATUS.md#block-36--application-admission-budget-reservation--reconciliation)) added:
  - Identity's budget ledger (`app/modules/identity/budgets.py`);
  - the first part of the Conversations module: `chat_attempts` and the `ChatExecutor` for admission, claim, finalization, not-sent retry and recovery;
  - Telemetry's insert-only `llm_usage_records`.

  Conversations uses Identity and the LLM infrastructure only through their public interfaces (Import Linter `conversations-internals-private`, `identity-without-conversations` and the extended `identity-internals-private`). No endpoint calls the executor yet: persisted chat runs, conversations, the chat endpoints and SSE follow in Block 3.8. The gateway checks the reservation amount on the grant; the use case makes the reservation, retries and settles ([ADR-0009](adr/0009-llm-execution-budget-reservation-and-streaming.md) D1).
- **Model Router (Block 3.7, completed and accepted 2026-12-17; [ADR-0009 Block 3.7 record](adr/0009-llm-execution-budget-reservation-and-streaming.md#block-37-implementation-record)):**
  - `app/infrastructure/llm/router.py` is a pure, deterministic router over the registry and a versioned policy table (`2026-12-17.1`).
  - Selection: manual (the requested model or a specific refusal, never a substitute), `rule.cost_first`, `rule.balanced` and `budget.aware`, ranked by the request-specific worst-case estimate with catalog order as the tie-breaker.
  - It filters candidates with the same eligibility rules the gateway's grant revalidation uses (`eligibility.py`).
  - A decision records mode, policy, reason, counts and both versions. It is not an authorization: `ChatExecutor.admit` replays the router and requires the identical decision, then recomputes the reservation; any difference refuses before anything is written.
  - Only `budget.aware` reads Identity's remaining-budget snapshot, in a short read transaction. A failed reservation is never re-routed, and retries reuse the run's decision.
  - Every attempt and usage record stores its decision. Block 3.6 rows are marked `unavailable` rather than backfilled. A constraint, with server-set creation timestamps that the runtime role cannot insert, requires complete metadata on every new row.
  - Replay is a consistency check, not proof of authenticity. HTTP clients never supply decisions (R9, verified in Block 3.8: [ADR-0009 C15](adr/0009-llm-execution-budget-reservation-and-streaming.md#block-38-implementation-record)).
- **Model state (Block 3.6 closure, [ADR-0009 enablement](adr/0009-llm-execution-budget-reservation-and-streaming.md#model-catalog-enablement-accepted-provisionally)):** four separate properties per model:
  - **execution enablement** (registry): `gpt-6-luna`, `gpt-6.2-sol` and `claude-haiku-5-5` are enabled after controlled inference verification; `claude-sonnet-5-5` stays a disabled candidate;
  - **principal eligibility** (registry policy): the demo allowlist holds `gpt-6-luna` and `claude-haiku-5-5`;
  - **private-data approval**: false for every model, so private principals are refused until a provider's data handling is approved;
  - **API availability**: the chat endpoints exist since Block 3.8 (conversations, SSE runs, run status and cancellation); the catalog's models stay disabled until enabled by decision, so a production run is refused `model_not_enabled`.
- **Responsibilities:** the Model Registry describes models; the Model Router decides which registered model a call uses (or refuses); the LLM Gateway executes a decided call with one provider adapter and never changes the model. Domain modules supply task profiles and own task-level choices (for example which RAG or agent step needs which capability).
- **Selection modes:** a manual selection is executed as selected or refused, never replaced, and is subject to the same mandatory policy enforcement as automatic routing. Automatic routing applies only under an explicitly selected or authorized policy.
- **Distinct behaviors:** *routing* chooses the model before a call; *escalation* is a new, bounded and separately accounted routing decision after an unsatisfactory result within the same policy; *retry* repeats the same model as a new, separately admitted and accounted attempt, and for provider calls only after established non-execution ([ADR-0009](adr/0009-llm-execution-budget-reservation-and-streaming.md) D8, I8); *technical fallback* to another model or provider happens only when explicitly configured and authorized, requires a new routing decision and policy enforcement, and follows the no-silent-fallback constraint ([§11.2](#112-principal-failure-scenarios)). The gateway never switches models or providers on its own.
- **Mandatory policy enforcement:** the router evaluates model eligibility (allowed models, provider and data-handling policies, capabilities, context limits) and remaining budget when selecting; the application use case checks authorization, quota and budget through Identity's public contracts, reserves the budget, claims the attempt and issues an execution grant; the gateway revalidates the grant immediately before each provider invocation, without importing domain modules ([ADR-0009](adr/0009-llm-execution-budget-reservation-and-streaming.md) D1). Authorization and quota policy stay owned by Identity and the owning modules ([§11.3](#113-usage-quotas-and-security-audit)). Every paid invocation requires an atomic budget reservation and later reconciliation; a routing decision alone does not authorize spending, and concurrent requests cannot bypass budget admission.
- **LLM-based classifier:** a classifier is itself a model invocation: it runs through the gateway with an explicitly configured, authorized classifier model, never invokes automatic routing recursively, is subject to the same authorization, data-handling, capability and budget constraints, and is accounted. Its output is schema-validated, restricted to allowlisted candidates and cannot override deterministic policy enforcement.
- **Provider data handling:** both providers' retention, training and data-handling policies are verified before private project data is sent to either; routing, classification, escalation, retry and fallback never bypass the resulting restrictions.
- **Bounds and accounting:** routing decisions, escalation steps and agent iterations are bounded. Every model call — including routing classification, validation, retries and escalation — is accounted with requested and actual model, routing reason, tokens, estimated cost and latency, and reserved against the budget ([§11.3](#113-usage-quotas-and-security-audit)).
- **Evidence:** model-reported confidence is not evidence of answer quality. LLM-based and evaluation-driven routing are comparative experiments; strategies are compared on measured quality, task success, latency, tokens, cost and reliability, and kept only where measurements justify them. Advanced adaptive routing is P1.
- **Agents:** multi-model orchestration assigns models to tasks of the bounded research workflow; it does not make additional multi-agent architectures mandatory ([§9.3](#93-agent-research-boundaries)).

## 10. Critical data flows

### 10.1 Document upload, ingestion and version activation

```mermaid
sequenceDiagram
    autonumber
    actor U as Owner
    participant W as Web app
    participant A as API process
    participant S as Object storage
    participant P as PostgreSQL
    participant K as Worker process
    participant E as Embedding provider

    U->>W: Select file and target collection
    W->>A: Upload with bearer token
    A->>A: Validate token, authorize collection ownership, check quota
    A->>A: Validate file type and size
    A->>S: Store original under new opaque key
    A->>P: Transaction - create version as uploaded and enqueue ingestion job
    A-->>W: Accepted with version id and status
    K->>P: Atomically claim job - lease and fencing token
    K->>S: Read original
    K->>K: Extract, normalize, chunk
    K->>P: Persist parsed state and chunks
    K->>E: Batch embed chunks
    E-->>K: Embeddings with model and dimensions
    K->>P: Persist embeddings, heartbeat lease
    K->>P: Transaction - verify fencing token and activation guard
    alt Guard passes
        K->>P: Mark indexed and switch active version atomically
    else Stale token, deleted, or newer version already active
        K->>P: Discard result - no activation
    end
    alt Any step fails
        K->>P: Record failure, schedule bounded retry or mark failed
        Note over P: Previous active version remains active
    end
    W->>A: Poll or refresh status
    A-->>W: Version status
```

Authorization points: token validation and collection ownership (API) before any storage or database write. Failure boundaries: storage ↔ database (orphan cleanup), worker crash (stale-job recovery), provider failure (bounded retry). Consistency: activation is atomic and happens last.

### 10.2 Authorized RAG query and cited response

```mermaid
sequenceDiagram
    autonumber
    actor U as Owner
    participant W as Web app
    participant A as API - conversations
    participant R as Retrieval
    participant P as PostgreSQL
    participant G as LLM Gateway
    participant L as LLM provider

    U->>W: Ask question in RAG mode
    W->>A: Start chat run with bearer token
    A->>A: Validate token, resolve principal, check quota, reserve budget
    A->>A: Authorize collections for this principal
    A-->>W: SSE run.started
    A->>R: Search with authorization context
    R->>G: Embed query
    G-->>R: Query embedding
    R->>P: Vector and full-text search over authorized active versions only
    P-->>R: Candidate passages
    R->>R: Fuse, rerank, deduplicate
    R-->>A: Ranked passages with stable ids
    A-->>W: SSE retrieval.completed
    A->>A: Build token-budgeted context, retrieved text marked untrusted
    A->>G: Stream completion
    G->>L: Provider request
    L-->>G: Token stream
    G-->>A: Deltas and usage
    A-->>W: SSE message.delta - provisional
    A->>A: Validate citations against retrieved authorized ids
    alt Insufficient evidence
        A->>A: Abstain
    end
    A->>P: Persist message, citations, usage
    A-->>W: SSE citation.added and usage.updated
    A-->>W: SSE run.completed with final validated answer
```

Authorization points: principal and collection scope before retrieval; retrieval filters by owner, collection and active version inside the query; citation validation rejects IDs outside the authorized retrieved set. Failure boundaries: provider errors and budget exhaustion → failed state; explicit cancellation through the API → cancelled state. A client disconnect or HTTP abort alone does not guarantee server-side cancellation; the authoritative server-side run state determines the outcome ([§6.4](#64-streaming-lifecycle-cancellation-and-errors)). Consistency: the persisted final message, not the streamed deltas, is the record of truth. Event delivery is best-effort; a client that misses `run.completed` retrieves the authoritative run status through the API ([§6.4](#64-streaming-lifecycle-cancellation-and-errors)).

### 10.3 Bounded agent research with tool execution

```mermaid
sequenceDiagram
    autonumber
    actor U as Owner
    participant W as Web app
    participant A as API - research
    participant G as LLM Gateway
    participant T as Tool registry
    participant R as Retrieval
    participant P as PostgreSQL

    U->>W: Start research task
    W->>A: Create run with bearer token
    A->>A: Validate token, authorize scope, check quota, reserve budget
    A->>P: Persist run state, plan and limits
    A-->>W: SSE run.started
    loop While the run is active and within limits
        A->>G: Next step with state and allowed tool schemas
        G-->>A: Model response
        alt Model requests a tool call
            A->>T: Validate tool name and arguments against the allowlist
            alt Tool not allowed or arguments invalid
                T-->>A: Rejected - recorded as tool error, not executed
            else Valid read-only tool call
                A->>A: Recheck authorization and remaining budgets
                opt Tool policy requires human approval
                    A-->>W: Approval request
                    W->>A: Approval decision
                end
                alt Authorization or budget check failed
                    A->>P: Record denied tool call - not executed
                else Approval required and rejected
                    A->>P: Record rejected tool call - not executed
                else All checks passed, approval granted or not required
                    A-->>W: SSE tool.started
                    A->>T: Execute allowed tool
                    T->>R: Authorized read-only search
                    R-->>T: Passages
                    T-->>A: Validated result, marked untrusted
                    A->>P: Persist tool execution, usage and checkpoint
                    A-->>W: SSE tool.completed and usage.updated
                end
            end
            A->>A: Continue, or stop on limits, cancellation or failure
        else Model returns a final answer
            A->>A: Validate report sources against retrieved evidence
            A->>P: Persist final report, usage and completed state
            A-->>W: SSE run.completed
        end
    end
    Note over A,P: A stop on limits, cancellation or failure persists one terminal state and emits run.cancelled or run.failed - partial results are kept where available
```

Authorization points: run scope at creation; for every tool call, allowlist and argument validation, then an authorization and budget recheck before execution; retrieval enforces the authorization scope again inside the search. Human approval is an extra gate for allowed tools only — it cannot authorize a tool outside the allowlist or any action outside the read-only, bounded scope. Failure boundaries: limit exceeded → controlled stop with partial results; provider failure → bounded retry, then failed state; process restart → resume from the last checkpoint (Stage 7). Consistency: every tool execution is persisted before its result is used in the next step.

## 11. Security, reliability and observability

### 11.1 Architectural security responsibilities

| Concern | Architectural responsibility |
|---|---|
| Authentication vs authorization | The identity provider authenticates; the application authorizes every resource access server-side (identity + owning module) |
| Private workspace vs public demo | Demo access mode is a separate principal type (`DemoPrincipal`, backed by a server-issued opaque session stored only as a hash; [ADR-0008](adr/0008-auth0-managed-identity-provider.md)) bound to pre-indexed sanitized or synthetic collections; no unrestricted upload; per-session limits plus a demo-wide resource and cost budget with abuse protection (mechanisms deferred to Stages 2–3 and 10); never reaches private data |
| Untrusted retrieved content | Uploaded and retrieved text is data, never instructions; delimited in prompts; outputs validated; no claim of complete injection prevention |
| Restricted tools and MCP | Allowlisted, read-only tools; validated arguments and results; explicit MCP credentials and permissions; least privilege |
| Execution and cost budgets | Per-run limits on iterations, tool calls, time, tokens and cost; per-principal quotas with concurrency-safe reservation ([§11.3](#113-usage-quotas-and-security-audit)); bounded demo |
| Sensitive data handling | Private documents never enter public Git, the demo or unrestricted logs; secrets server-side only |
| Logs and telemetry | Structured, redacted logs and traces; sensitive prompt and response content is excluded from logs by default (**Accepted**) |

Detailed threat model and controls: [Security](SECURITY.md).

### 11.2 Principal failure scenarios

| Scenario | Expected behavior |
|---|---|
| LLM provider timeout, rate limit or outage | A typed failure (`run.failed`) with a safe code and any `Retry-After`. The application retries a provider attempt only after a connection-establishment failure with transport evidence that nothing was sent; it retries immediately, without backoff, as a new attempt, at most three attempts in total ([ADR-0009](adr/0009-llm-execution-budget-reservation-and-streaming.md) D8, I8). Rate limits, 5xx responses, stream errors and timeouts after sending are never retried automatically; the user may submit again. **Accepted — no silent fallback:** a provider or model fallback must be explicitly permitted by configuration, satisfy the applicable data-handling policy, pass authorization, policy and budget checks, record the actual provider and model in usage and evaluation metadata, and never be concealed from the user or evaluation results. This is a constraint, not a requirement to implement fallback |
| Embedding failure during ingestion | Job step fails and retries; previous active version stays active |
| Worker crash or stall mid-job | Lease expires; job is reclaimed (at-least-once); idempotent steps prevent duplicate effects; fencing prevents the stale worker from committing |
| Storage written, database write failed | Orphaned object removed by cleanup after a grace period and a reference recheck |
| Budget or quota exhausted mid-run | Controlled stop; partial state persisted; clear terminal event |
| No registered model satisfies the routing policy, or a manual selection violates it | Typed refusal before any provider call; never a silent substitution of another model; the refusal and its reason are recorded |
| Budget reservation refused for a decided call | Typed refusal before the provider call; a routing decision alone never authorizes spending |
| Escalation limit reached | The bounded policy stops; the last result is returned or the run fails explicitly; all escalation calls remain accounted |
| Client disconnects during streaming | Stage 3 request-task execution: the run is finalized `cancelled (client_disconnected)` unless a terminal state is already committed, and settled as possibly executed ([§6.4](#64-streaming-lifecycle-cancellation-and-errors)); the client reconciles through the run-status API (Block 3.8) |
| Concurrent costly requests near a quota limit | Atomic budget reservation rejects requests that would exceed the limit; reservations are reconciled against actual usage |
| Invalid or hallucinated citation IDs | Rejected by citation validation; answer flagged or abstains |
| Malicious document content | Treated as untrusted data; cannot trigger tools or bypass authorization |

### 11.3 Usage, quotas and security audit

Accepted responsibility separation:

| Responsibility | Owner |
|---|---|
| Capture provider usage and normalized invocation information, including requested and actual model and routing reason | LLM Gateway (shared `llm`) |
| Routing decisions and their reasons | Model Router (shared `llm`), recorded through telemetry |
| Record usage, latency, estimated cost and operational events | Shared telemetry |
| Authorization and quota decisions | Identity and application policies of the owning modules |
| Business policy | Never telemetry |

- Concurrent costly operations require atomic admission and budget reservation (or an equivalent concurrency-safe mechanism), followed by reconciliation against actual provider-reported usage. Reservation bounds admission against estimated cost; it does not guarantee an exact upper bound on external billing, because estimates, in-flight work and delayed provider accounting can differ from final charges.
- Significant security events (for example authorization failures, quota abuse, tool denials, deletions) are written to controlled, durable, restricted-access audit persistence — not only to ordinary operational logs.
- No new backend module is introduced for these responsibilities.
- Every paid model invocation — including routing classification, retries, escalation and an authorized fallback — is admitted by the calling application use case through Identity's quota and budget contracts. It then receives an execution grant that the LLM Gateway revalidates; the gateway owns neither the quota nor the budget ([§9.5](#95-model-selection-and-routing), [ADR-0009](adr/0009-llm-execution-budget-reservation-and-streaming.md) D1).
- **Spending layers** ([ADR-0009](adr/0009-llm-execution-budget-reservation-and-streaming.md) D6–D7, I7, I12): the application ledger is the only spending limit enforced by the product. The controlled inference harness adds a verification-only allowance. Provider-side spend limits are a coarse outer layer with their own semantics. None of them bounds the provider's invoice exactly.
- **Deferred:** audit access model review (Stage 9); retention of quota, ledger, attempt, usage and audit rows (Stage 10).
- **Implemented (Block 3.6; [ADR-0009 implementation record I1–I11](adr/0009-llm-execution-budget-reservation-and-streaming.md#block-36-implementation-record-accepted-2026-12-16)):**
  - **Two mechanisms:** quotas count logical runs and budgets hold micro-USD per provider attempt, both owned by Identity and kept separate.
  - **Budget reservation:** atomic and multi-scope, with conditional upserts in a fixed lock order. The gateway only checks a grant's reservation; the application makes it (D1).
  - **Provider call:** runs outside any transaction, after a single-use database claim that carries one absolute deadline.
  - **Settlement:** idempotent and state-conditional, with one late reconciliation. Overruns are charged in full and block further admission. Retries only on established non-execution; cancellation is settled as possibly executed; stale attempts are recovered once.
  - **Records:** the Identity ledger is the only financial state; Telemetry's insert-only usage records are history.
  - The record states each decision's guarantees and limitations, among them that the worst-case reservation is conditional and does not guarantee the provider's invoice.
- **Implemented (Block 2.6, [§6.2](#62-authentication-and-authorization-boundaries)):** Identity's fixed-window quota counters in PostgreSQL (private-user, demo-session, demo-wide and anonymous issuance scopes; atomic conditional upserts in caller-owned transactions) and telemetry's insert-only `security_audit_events` with the events `demo_session.issued`, `user.provisioned` and `quota.exceeded` (at most one per counter window). Application logs and operational telemetry remain separate from audit records.
- **Decided (Block 2.1, [ADR-0008](adr/0008-auth0-managed-identity-provider.md)):** the security audit is written through telemetry with insert-only runtime access (no read, update, delete or truncate), set by explicit grants; records hold reason codes, correlation IDs and necessary identifiers only; recording is bounded against flooding. Runtime append-only permissions are not absolute immutability. Stage 2 builds quota foundations; Stage 3 adds atomic reservation and reconciliation before any paid LLM invocation.

### 11.4 Observability

- From the first LLM feature: usage (model, tokens, latency, success, estimated cost), structured logs and request correlation IDs.
- OpenTelemetry tracing and Langfuse LLM tracing are added after a minimal baseline, where useful.
- Measured and estimated values are always distinguished.
- `/health` supports deployment health checks.

## 12. Deployment architecture

### 12.1 Local development (approved)

```mermaid
flowchart LR
    dev(["Developer browser"])
    subgraph compose["Docker Compose"]
        web["web<br/>Vite dev server or static build"]
        api["api<br/>FastAPI"]
        worker["worker"]
        pg[("postgres + pgvector")]
        files[("local storage volume")]
    end
    idp[["Managed identity provider<br/>development configuration"]]
    llm[["LLM providers"]]

    dev --> web
    dev --> api
    api --> pg
    api --> files
    worker --> pg
    worker --> files
    api --> idp
    api --> llm
    worker --> llm
```

The local storage adapter replaces managed object storage. Local development uses a hosted Auth0 Free development tenant ([ADR-0008](adr/0008-auth0-managed-identity-provider.md)); routine CI uses synthetic keys and never the hosted tenant. A production tenant is configured in Stage 10.

### 12.2 Proposed managed deployment topology (candidates)

```mermaid
flowchart LR
    user(["Users"])
    web["Frontend hosting<br/>candidate: Vercel"]
    api["API service<br/>candidate: Render"]
    worker["Worker service<br/>candidate: Render"]
    pg[("Managed PostgreSQL with pgvector<br/>candidate")]
    obj[("Managed object storage<br/>candidate")]
    idp[["Managed identity provider<br/>Auth0 (production tenant: Stage 10)"]]
    llm[["OpenAI and Anthropic"]]

    user --> web
    user --> api
    api --> pg
    api --> obj
    worker --> pg
    worker --> obj
    api --> idp
    api --> llm
    worker --> llm
```

- All hosting providers remain **candidates** until prices, streaming support, worker support and pgvector support are verified at implementation time (Stage 10).
- AWS: practical IAM and S3 usage is in scope; RDS, ECS/Fargate, CloudWatch and Bedrock are awareness topics or justified extensions. No full AWS redeployment is required.
- No microservices and no Kubernetes.
- Secrets are configured server-side per environment; the public demo is isolated and bounded.

## 13. Deferred decisions

Accepted principles are stated in the sections referenced; only their mechanisms are deferred here.

| Decision | Deferred to |
|---|---|
| Python 3.12 vs 3.13 | **Decided:** Python 3.13 (Block 1.1, [Tech Stack](TECH_STACK.md#3-backend)) |
| Exact library versions and model IDs | Implementing stage |
| Sync vs async database access (SQLAlchemy/psycopg mode) | **Decided:** asynchronous ([ADR-0005](adr/0005-async-database-access.md), accepted in Task 1.3.1) |
| Exact backend and frontend package names; form of module public interfaces | **Decided** in Stage 1 (`app`, `@aiel/api-contract`); module public interface: package `__init__` with `__all__` ([§4.4](#44-public-module-interfaces-and-ownership)) |
| `corepack pnpm audit` behavior, coverage, severity policy and CI integration | **Decided** (Task 1.6.3): whole workspace lock file, every severity fails, registry errors fail ([Engineering Standards §7.5](ENGINEERING_STANDARDS.md#75-security-and-dependency-checks)); CI integration in Task 1.6.4 |
| Database schema, constraints and indexes | Before migrations in each stage |
| Endpoint paths, payloads and error format | Implementing stage |
| SSE client, reconnection and replay, disconnect policy, cancellation endpoint and event delivery ([§6.4](#64-streaming-lifecycle-cancellation-and-errors)) | **Decided** in [ADR-0009](adr/0009-llm-execution-budget-reservation-and-streaming.md) D14 (accepted 2026-12-15, Block 3.1); implemented in Blocks 3.8–3.9 |
| SSE event schemas and protocol guarantees; frontend runtime validation of SSE payloads | Server-side event contract and protocol guarantees: Block 3.8. Frontend runtime validation: implemented in Task 3.9.3 with explicit guards over the generated types (no validation library selected; accepted) |
| Automated frontend feature-boundary rules (`features` ↛ `app`, public `index.ts` only) with negative controls ([§5.2](#52-dependency-rules-approved)) | Implemented in Task 3.9.1 (accepted); cycle detection still open |
| Identity provider selection and local development setup | **Decided:** Auth0, one hosted Free development tenant ([ADR-0008](adr/0008-auth0-managed-identity-provider.md), Block 2.1); production tenant and environment separation Stage 10 |
| Budget reservation and reconciliation mechanism; audit persistence schema and access ([§11.3](#113-usage-quotas-and-security-audit)) | Quota counters and audit schema implemented in Block 2.6; reservation and reconciliation mechanism **decided** in [ADR-0009](adr/0009-llm-execution-budget-reservation-and-streaming.md) D6–D7 (accepted 2026-12-15; implemented in Block 3.6); audit access reviewed in Stage 9 |
| Job schema, claiming and locking, lease, heartbeat, fencing, backoff and concurrency ([§8](#8-background-processing)) | **Decided** (design) in [ADR-0010 D3](adr/0010-document-ingestion-and-durable-jobs.md#d3--durable-jobs-approved-parameters-mechanism-proposed); implementation Block 4.3; worker concurrency limits Block 4.3 |
| Version states and numbering, orphan-cleanup grace period ([§7.3](#73-document-versioning-and-activation-approved-behavior), [§7.5](#75-consistency-boundaries)) | **Decided** (design) in [ADR-0010 D2, D4](adr/0010-document-ingestion-and-durable-jobs.md). The activation concurrency algorithm remains **Deferred** to Stage 5 |
| Knowledge search contract mechanism and its vector-index performance ([§4.5](#45-cross-module-communication-and-data-access)) | Stage 5 and ADR |
| Exact identifier lookup mechanism; full-text configuration for mixed Russian and English content | Stage 5 |
| HNSW parameters; reranking approach | Stage 5–6, based on measurements |
| Ownership and placement of the reusable citation/evidence-validation contract (retrieval is a candidate location) | Stage 6 |
| Historical citation lifecycle after deletion | Stage 4–6 |
| Non-persistent chat RAG execution contract for evaluations, reusing the real RAG pipeline | Stage 8 |
| MCP minimum scenario (client or server side); MCP server transport, credential issuance and authentication | Stage 7 |
| Multi-agent topology for the comparative experiment | Stage 7 |
| Model Registry storage and pricing-update procedure; routing policy representation and authorization; task-profile contract; escalation triggers and limits ([§9.5](#95-model-selection-and-routing), [ADR-0006](adr/0006-model-registry-and-routing.md)) | Stage 3 baseline **decided** in [ADR-0009](adr/0009-llm-execution-budget-reservation-and-streaming.md) D2–D5, D12–D13 (accepted 2026-12-15). Static typed registry with dated `Decimal` price sets: **implemented in Block 3.2** (`app/infrastructure/llm/`); pricing updates are reviewed code changes with a new verification date. Named rule-based and budget-aware policies: pure router, versioned policy table and routed admission implemented in Block 3.7 ([ADR-0009 Block 3.7 record](adr/0009-llm-execution-budget-reservation-and-streaming.md#block-37-implementation-record)). Escalation: Stage 7. Extensions: Stages 6–8 |
| Production TLS policy and managed connection pooler compatibility of the database connection ([§4.6](#46-composition-and-dependency-injection)) | Stage 10 |
| Security Lab placement in the UI | **Resolved 2026-12-07:** internal view of Evaluations ([UI Design Specification](UI_DESIGN_SPECIFICATION.md)) |
| Hosting providers and object storage provider | Stage 10 (verification) |

ADR topics planned in the [Project Brief](PROJECT_BRIEF.md#canonical-documentation) record these decisions as they are made; see the [ADR index](adr/README.md).
