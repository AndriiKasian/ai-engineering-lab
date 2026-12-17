# AI Engineering Lab — Project Brief

| Field | Value |
|---|---|
| Purpose | Canonical source for what the project is, what it must achieve and what is in and out of scope |
| Status | Approved (Stage 0, Block 0.1; §11 and documentation table updated and approved in Block 0.2; Automatic Model Routing scope approved 2026-12-05) |
| Version | 1.3 |
| Last updated | 2026-12-17 (§11 enforcement status, §13 documentation table and §15 decision status updated after the architecture documentation audit; no scope change). Previous: 2026-12-14 (professional direction and delivery target recorded in §1; scope-introduction rule in §13). Earlier: 2026-12-05 (Automatic Model Routing added as P0 and clarified on acceptance: §5.11, §11, §12, §13, §14, §15) |
| Baseline | Approved Project Brief v2.0 (2026-12-01) |
| Related | [Implementation Roadmap](IMPLEMENTATION_ROADMAP.md) · [Learning Roadmap](LEARNING_ROADMAP.md) · [Project Status](PROJECT_STATUS.md) · [Architecture](ARCHITECTURE.md) · [Tech Stack](TECH_STACK.md) |

## 1. Overview and objectives

AI Engineering Lab is a portfolio-ready **AI Knowledge & Research Assistant**. It answers questions over a private collection of engineering documents with grounded, cited answers, runs bounded agentic research, and measures its own quality, cost and security through real evaluations.

The project has two equal objectives:

1. **Product:** deliver a working, secure and demonstrable AI application with a private workspace and a safe public demo.
2. **Competence:** develop Applied AI Engineering, Software Architecture, Application & AI Security and AI Coding Automation skills to the depth defined in the [Learning Roadmap](LEARNING_ROADMAP.md).

Python and AI systems are the primary learning priorities. Frontend engineering is an existing strength and is not a learning focus.

**Professional direction (recorded 2026-12-14):** AI-Native Full-Stack Engineer / Applied AI Engineer, progressing toward AI Systems Architect. AI Engineering Lab remains the primary project. The target completion date is **2027-01-15** — a planning target, not a guarantee, and never a reason to compromise quality or reduce approved scope; capacity and forecast are in the [Implementation Roadmap §2–§3](IMPLEMENTATION_ROADMAP.md#2-capacity-and-delivery-approach), the learning strategy in the [Learning Roadmap §5](LEARNING_ROADMAP.md#5-learning-strategy-and-pace).

The project produces evidence of engineering ability. It does not, on its own, establish senior commercial AI experience, and no documentation may claim otherwise.

## 2. Engineering tracks

Both tracks start early, run throughout implementation and produce artifacts and evidence.

| Track | Focus | Starts | Completes |
|---|---|---|---|
| **Track A — AI & LLM Systems Engineering** | LLM applications, embeddings, retrieval, RAG, agents, MCP, evaluations, security and deployment | Stage 1 (foundation), with security and evaluation planning from Stage 0 | Stage 12 |
| **Track B — AI Coding Automation & Agentic Engineering** | Controlled Claude Code automation and measured experiments | Stage 0 | Stage 11 |

### Track B requirements

- Establish a baseline first, using several comparable small tasks, a minimal `CLAUDE.md` and isolated worktrees where useful. The baseline and measurement protocol are defined in [`docs/benchmarks/`](benchmarks/README.md).
- Record tokens (where available), estimated cost, time, human interventions, correction iterations, quality-gate pass rate and task success.
- Incrementally add concise modular rules, focused skills (backend, API contract, review, security), deterministic hooks, one or two specialized subagents where justified, MCP and controlled headless/CI review.
- Compare equivalent tasks under a documented model, configuration and criteria; account for variability and small sample sizes.
- Experiment with Claude Code model selection and task allocation (which model and effort for which task) under the same measurement protocol (P0, approved 2026-12-05; Stage 11).
- Keep only automation that proves useful. Do not report fabricated savings. No unbounded autonomous loops.
- Proven practices are intended to transfer to future projects.

## 3. Product vision and intended users

A dark-first, modern AI SaaS experience (see [§7](#7-visual-and-ux-direction)) for asking questions about, comparing and researching a body of engineering documentation, with transparent sources, tool activity, usage and measured quality.

| User | Access | Purpose |
|---|---|---|
| Workspace owner | Authenticated private workspace | Upload and manage private documents, ask grounded questions, run research, run evaluations |
| Portfolio reviewer / demo visitor | Isolated public demo, no unrestricted upload | Explore a pre-indexed, sanitized or synthetic dataset within bounded usage limits |

Enterprise multi-tenancy and billing are out of scope.

## 4. Core product capabilities

The application has four main navigation sections:

| Section | Capabilities |
|---|---|
| **Workspace** | Three-column layout: documents/collections, conversation, citations and source inspector. LLM-only and RAG modes for comparison. |
| **Documents** | Library, upload, ingestion status, versions. |
| **Agent Research** | Bounded research runs, tool execution trace, results. |
| **Evaluations** | Real metrics, comparisons and security experiments. |

The **Security Lab** may be a subsection of Evaluations rather than a fifth navigation item. Its placement is an implementation proposal, decided at UI implementation.

## 5. Functional requirements

### 5.1 Knowledge sources and documents

- Organize documents into collections with ownership.
- Supported formats: PDF with extractable text, Markdown and TXT. DOCX is a planned extension.
- Secure upload and delete; validation of file type and size.
- Document versioning with ingestion status and retry.
- Preserve source and version provenance; outdated drafts must not be treated as current truth.
- A new version becomes active only after successful indexing; a failed update preserves the previous active version.
- Deletion performs authorized cleanup with a defined citation lifecycle (detailed lifecycle is an implementation proposal).
- Stable source, version and chunk identifiers.
- No automatic Google Drive synchronization is required.

### 5.2 Ingestion

- Pipeline: validate → extract → normalize → structure-aware, token-based chunking with overlap → batch embed → persist → activate.
- Durable, PostgreSQL-backed jobs processed by a separate Python worker, with atomic claim, bounded retries, stale-job recovery and idempotency.
- Handle partial failures across storage and database.
- Failure, recovery and concurrent processing are tested.

### 5.3 Conversations and LLM

- Persist conversations and messages.
- Stream responses with cancellation.
- Display source references and usage.
- A small LLM Gateway isolates provider SDKs, normalizes errors and usage, and supports messages, structured outputs, tool calls, streaming, model configuration, timeouts, bounded retries and budgets. Budget reservation, settlement and retries are performed by the calling application around the gateway ([ADR-0009](adr/0009-llm-execution-budget-reservation-and-streaming.md) D1, D8).
- A separate embedding provider contract.
- OpenAI is the first provider; Anthropic is the second. Both are required for completion.
- Capture model, input/output tokens, latency, success and estimated cost; distinguish measured from estimated values.
- Model selection and routing are defined in [§5.11](#511-model-selection-and-routing).

### 5.4 Retrieval and RAG

- Indexing: document → chunks → embeddings → pgvector.
- Retrieval: authorize collection, owner and active version **before** search → query processing and embedding → exact cosine baseline → HNSW comparison → PostgreSQL full-text search → hybrid Reciprocal Rank Fusion → reranking and deduplication → token-budgeted context → LLM → citation validation and grounded answer.
- Start simple, then add each optimization and measure its effect.
- Support Russian and English queries, exact identifier lookups (for example ADR numbers) and semantic questions.
- Track embedding model and dimensions; reindex on incompatible changes.
- Citation IDs must map to actually retrieved, authorized passages. Valid IDs do not prove factual support.
- Abstain when evidence is insufficient. Clearly distinguish LLM-only answers from grounded answers.
- Treat retrieved text as untrusted input.
- Evaluate chunking, retrieval count, context selection and history management. Add caching only when justified.
- Streaming must not imply that unvalidated content is verified; define provisional and final events and safe rendering.

### 5.5 Agent research

- Progression: native SDK tool calling → validated tool registry → bounded loop → LangChain fundamentals → LangGraph stateful research workflow.
- Read-only tools: search authorized documents, source details, structured calculations and summaries.
- Run state includes request, status, messages, explicit plan, sources, tool results, iteration count, usage, errors and final report.
- Limits: maximum iterations and tool calls, timeouts, token and cost budgets, cancellation, checkpoints and recovery, human approval where an action is consequential.
- No unrestricted shell, filesystem, network or database-write access.
- Show observable tool events, never hidden model reasoning.

**Multi-agent scope (resolved 2026-12-02):**

- A single-agent research workflow is the baseline (P0).
- One meaningful comparative experiment, single-agent vs multi-agent, on equivalent research tasks is required for completion (P0).
- The comparison uses documented criteria: result quality, task success, latency, token usage, estimated cost, reliability and orchestration complexity.
- A negative result (multi-agent offers no benefit) is valid evidence. Multi-agent complexity is not retained merely to demonstrate the technology.
- Additional production multi-agent capabilities are P1, added only where justified by evidence.
- A distributed multi-agent platform is out of scope.

### 5.6 MCP

- MCP is isolated from the core RAG pipeline and must not be confused with ordinary tool calling.
- **Minimum (P0):** at least one verified, restricted MCP integration.
- **Extended (P1):** an MCP client that consumes restricted tools, and an MCP server that exposes authorized knowledge search, metadata and project context to Claude Code. May be sequenced after the minimum working scenario.
- Explicit credentials, permissions, validation, trust boundaries and tests.

### 5.7 Evaluations

- An initial set of approximately 20–30 reviewed questions: direct, multi-passage, ambiguous, unanswerable and retrieval-weakness cases, with expected answers, source IDs or grading criteria.
- Version datasets and configurations; record model IDs, parameters, latency, tokens and estimated cost.
- Comparisons on the same dataset: LLM-only vs baseline RAG vs optimized RAG; semantic vs hybrid; reranking; chunking/context; OpenAI vs Anthropic; single-agent vs multi-agent.
- Metrics: Recall@K / Precision@K where labeled, correctness, groundedness/faithfulness, citation attribution, unsupported answers, abstention, task success, latency and cost.
- LLM-as-judge supplemented by manual checks and deterministic assertions.
- Results stored in PostgreSQL and shown in a real dashboard.
- No statistical significance or quality gains are claimed without evidence.
- Paid evaluations run as a separate, controlled workflow — never on every commit.

### 5.8 Identity and access

- Managed identity provider with server-side token validation (issuer, audience, signature, expiry).
- Own resource authorization: ownership and collection scope enforced server-side.
- Separate private and demo access, with quotas.

### 5.9 API and streaming

- REST API under `/api/v1` covering auth, collections, documents, jobs, conversations, chat, research, evaluations and usage, plus `/health`.
- Contract flow: FastAPI/Pydantic → OpenAPI → generated TypeScript package → typed client and server-state layer, with CI contract-drift checks.
- Server-Sent Events with separately typed and validated events: `run.started`, `message.delta`, `retrieval.completed`, `citation.added`, `tool.started`, `tool.completed`, `usage.updated`, `run.completed`, `run.cancelled`, `run.failed`.
- Cancellation and error semantics are defined before implementation.

### 5.10 Usage and observability

- Real usage, traces and costs; no fabricated metrics.
- Instrument early and redact sensitive data.
- Ragas, Langfuse and OpenTelemetry are added after a minimal baseline, where useful.

### 5.11 Model selection and routing

Approved by the developer on 2026-12-05 as a mandatory **P0** part of both the implementation and the learning program.

**P0 capabilities:**

- **Model Registry:** provider-independent model identifiers, capabilities, context limits and versioned pricing information.
- **Manual Model Selection.**
- **Automatic Model Routing**, with **rule-based routing** as the baseline.
- **LLM-based routing** as a bounded comparative experiment.
- **Model escalation** in a bounded scenario.
- **Token accounting and cost tracking** for every model call.
- **Budget-aware routing.**
- **Cross-model evaluation.**
- **Evaluation-driven routing** as a comparative experiment.
- **Multi-model agent orchestration.**

**P1:** advanced adaptive routing, only where a measured benefit is demonstrated.

**Constraints:**

- Model selection policy is separate from provider-specific execution adapters; OpenAI and Anthropic are supported without hardcoding the architecture to either provider.
- Routing, escalation, retry and technical fallback are distinct behaviors.
- Automatic routing is an explicitly selected or authorized policy, never a silent override of a manually selected model. No silent provider or model fallback ([Architecture §11.2](ARCHITECTURE.md#112-principal-failure-scenarios)).
- Allowed models, provider and data-handling policies, capabilities, context limits, authorization and budget constraints are enforced before every provider invocation; direct or manual model selection does not bypass this enforcement. Authorization and quota policy stay owned by Identity and the owning application modules.
- Every paid invocation requires an atomic budget reservation and later reconciliation with actual usage; a routing decision alone does not authorize spending, and concurrent requests cannot bypass budget admission.
- Technical fallback (only when explicitly configured and authorized) and escalation each require a new bounded, accounted routing decision; the LLM Gateway never switches model or provider on its own. Retry repeats the same model and is bounded and accounted.
- An LLM-based routing classifier is itself a model invocation: it runs through the LLM Gateway with an explicitly configured and authorized classifier model, never invokes automatic routing recursively, is subject to the same constraints and accounting, and returns schema-validated output restricted to allowlisted candidates that cannot override deterministic policy enforcement.
- The retention, training and data-handling policies of both providers are verified before private project data is sent to either; routing, classification, escalation and fallback never bypass these restrictions.
- Routing, escalation and agent iterations are bounded.
- All model calls are accounted, including classification, validation, retries and escalation. Each call records requested and actual model, routing reason, token usage, estimated cost and latency.
- Model-reported confidence is not sufficient evidence of answer quality.
- Strategies are compared using measured quality, task success, latency, token consumption, cost and reliability; no improvement is claimed without evidence.
- The single-agent-first policy ([§5.5](#55-agent-research)) is preserved: multi-model orchestration does not make additional multi-agent architectures mandatory.

Responsibilities of the Model Registry, Model Router and LLM Gateway: [Architecture §9.5](ARCHITECTURE.md#95-model-selection-and-routing) and [ADR-0006](adr/0006-model-registry-and-routing.md) (accepted); stage placement: [Implementation Roadmap](IMPLEMENTATION_ROADMAP.md#5-stage-overview).

## 6. Data and datasets

- **First real private dataset:** the project owner's own engineering documentation — plans, architecture documents, ADRs, specifications and AI coding reports. Representative questions: current checkpoint, decision rationale, next steps and cross-document comparisons.
- Private material must never enter public Git, the public demo or unrestricted logs.
- The public demo uses only sanitized or synthetic fixtures.
- Conceptual entities: users, collections, documents, document versions, chunks, embeddings, conversations, messages, citations, ingestion jobs, agent runs, tool executions, usage, evaluation datasets/runs/results and security audit events. The actual schema, constraints and indexes are defined before migrations.

## 7. Visual and UX direction

- Dark-first, modern AI SaaS inspired by ChatGPT, Perplexity and NotebookLM.
- Professional, responsive and accessible UI.
- Meaningful empty, loading and error states.
- Source references, usage and observable tool events are visible; hidden model reasoning is not shown.
- No fabricated metrics anywhere in the UI.

## 8. Public portfolio and demo requirements

- An isolated, pre-indexed and bounded public demo with no unrestricted upload.
- The demo must never expose private engineering documentation or allow unrestricted paid operations.
- Portfolio deliverables: README, architecture diagrams, screenshots and/or demo video, documented trade-offs, reproducible evaluation reports and the Track B automation report.
- No production-readiness claims.

## 9. Quality requirements (high level)

- Deterministic tests with a mocked LLM are kept separate from bounded real-provider checks and evaluations.
- Backend integration tests against PostgreSQL with pgvector; frontend component tests; end-to-end tests; contract, architecture-boundary and security checks.
- Tested areas include document validation and chunking, retrieval, citation mapping, failure handling, agent limits, usage and security.
- CI covers frontend lint/typecheck/tests/build, backend lint/type checks/tests/migrations, contract drift, import rules, integration/E2E and dependency/secret scanning.
- Checks are never reported as passed based on assumptions.

Detailed standards are defined in [Engineering Standards](ENGINEERING_STANDARDS.md).

## 10. Security requirements (high level)

- Security by design from Stage 0, with a threat model updated whenever trust boundaries change.
- Coverage of OWASP Web, API and LLM risks, including XSS, CSRF where applicable, SSRF, SQL injection, BOLA/IDOR, malicious uploads, dependency and secret risks, resource abuse, direct and indirect prompt injection, poisoning, data leakage, excessive agency and tool/MCP permissions.
- Controls: deterministic validation, least privilege, allowlists, bounded execution, quotas, redacted logs, server-side secrets and an isolated demo.
- Negative tests for cross-user retrieval, unauthorized citations and tools, malicious documents, unsafe rendering, failures and budget abuse.
- No claim of complete prompt-injection prevention; residual risks are documented.
- The Security Lab uses controlled fixtures only.
- All security controls appropriate to actual risks are mandatory, regardless of feature priority.

Detailed controls and the threat model are defined in [Security](SECURITY.md).

## 11. Approved architectural constraints (summary)

This section is a concise summary of approved architectural constraints. Detailed architecture is defined in [Architecture](ARCHITECTURE.md); technology selections, rationale and decision status are defined in [Tech Stack](TECH_STACK.md). Both were approved in Stage 0, Block 0.2. This summary and the detailed documents must remain consistent; any conflict is resolved explicitly.

- **Backend:** domain-oriented modular monolith with pragmatic layering (API, application, domain, infrastructure) and ports/adapters where useful; no mandatory boilerplate for trivial modules. Modules: identity, knowledge, ingestion, retrieval, conversations, research, evaluations. Shared infrastructure: database, LLM, storage, MCP, telemetry, jobs. Boundaries enforced in CI.
- **Processes:** separate API and worker processes from one Python codebase; durable PostgreSQL-backed jobs.
- **Frontend:** feature-based, organized into `app`, `features` and `shared`, with these approved dependency constraints:
  - `shared` modules must not depend on `features` or `app`.
  - `features` must not depend on `app`.
  - Cross-module access must go through public module APIs.
  - Circular dependencies and prohibited deep imports are not allowed.
  - Boundaries are enforced through automated checks in CI. The `shared` rules, the API and contract entry points and network access are automated today; the `features` rules are enforced by review until Block 3.9, which adds their automated checks ([Architecture §5.2](ARCHITECTURE.md#52-dependency-rules-approved)).
- **Repository:** monorepo with `apps/web`, `apps/api`, `packages/api-contract`, `evaluations`, `infra`, `scripts`, `docs`, `.claude`, `.github/workflows`; folders created as needed; `corepack pnpm` for JavaScript, `uv` for Python.
- **Contracts:** FastAPI/Pydantic → OpenAPI → generated TypeScript package; separately typed SSE events.
- **Data:** PostgreSQL for relational data, pgvector and full-text search; object storage for original files.
- **AI:** native provider SDKs first (OpenAI first, Anthropic second) behind a small LLM Gateway and a separate embedding contract; a project-owned Model Registry and Model Router keep model selection policy separate from provider execution ([§5.11](#511-model-selection-and-routing)); LangChain/LangGraph after the native baseline; MCP isolated from the core RAG pipeline.
- **Stack baseline:** React/TypeScript/Vite frontend and Python/FastAPI backend; the complete approved library list, including optional and candidate technologies, is maintained in [Tech Stack](TECH_STACK.md).
- **Deployment:** local Docker Compose; managed deployment for the portfolio with hosting providers as candidates.
- **Not required or not used:** microservices, Kubernetes, Nx/Turborepo, Next.js, Redux, a universal queue framework, a universal (third-party) model-routing framework — the project-owned router of [§5.11](#511-model-selection-and-routing) is not such a framework — and a distributed multi-agent platform.

## 12. Scope and priorities

### 12.1 Priorities

- **P0** — core readiness; required for completion.
- **P1** — important extension; planned, not silently discarded.
- Security controls appropriate to actual risk are mandatory regardless of priority.

| Capability | Priority / status |
|---|---|
| MCP — at least one verified restricted integration | P0 |
| MCP — extended client and server | P1 |
| Single-agent research workflow | P0 |
| Comparative single-agent vs multi-agent experiment | P0 — required for completion (see [§5.5](#55-agent-research)) |
| Additional production multi-agent capabilities | P1 — only where justified by evidence |
| Distributed multi-agent platform | Out of scope |
| Model Registry, manual selection, automatic rule-based and budget-aware routing, bounded escalation, token and cost accounting, cross-model evaluation, multi-model agent orchestration | P0 (see [§5.11](#511-model-selection-and-routing)) |
| LLM-based routing and evaluation-driven routing | P0 — bounded comparative experiments |
| Advanced adaptive routing | P1 — only with a demonstrated benefit |
| DOCX support | Planned extension |
| AWS RDS/ECS/Fargate/CloudWatch/Bedrock | Awareness or justified extension |
| Ragas, Langfuse, OpenTelemetry | Added after a minimal baseline, where useful |

### 12.2 Explicitly out of scope

- OCR and complex multimodal processing.
- Automatic Google Drive synchronization.
- Enterprise multi-tenancy and billing.
- Microservices and Kubernetes.
- A distributed multi-agent platform.
- Full AWS redeployment.
- Model training, deep mathematics, GPU/CUDA work.
- Standalone network penetration testing.
- Unrestricted shell, filesystem, network or database-write tools for agents.
- Unbounded autonomous coding loops.
- Paid evaluations on every commit.

## 13. Working model and governance

- **Roles:** The developer owns architecture, engineering decisions, implementation quality and verification. ChatGPT supports architecture exploration, technical mentoring and independent review. Claude Code assists with scoped implementation, testing and documentation.
- Before implementation, explain what, why, alternatives and failure modes. Avoid basic frontend lectures and deep library internals.
- Routine details are resolved pragmatically. Material scope, architecture, security or cost changes require explicit approval.
- New technologies, capabilities or learning objectives are introduced only with a clear architectural, functional, reliability, security or professional-development benefit, after weighing necessity, expected value, alternatives, complexity and timeline impact ([Implementation Roadmap §4](IMPLEMENTATION_ROADMAP.md#4-scope-change-and-reserve-usage-principles)); never only to cover more technologies or follow trends.
- Approved decisions are reopened only for concrete reasons.
- The block-level implementation protocol is defined in the [Implementation Roadmap](IMPLEMENTATION_ROADMAP.md#9-block-execution-protocol).

### Canonical documentation

Approved repository documentation overrides chat memory; conflicts are resolved explicitly. Duplication is avoided and ADRs are created just in time.

| Document | Status |
|---|---|
| `docs/PROJECT_BRIEF.md` | Approved (this document) |
| [`docs/IMPLEMENTATION_ROADMAP.md`](IMPLEMENTATION_ROADMAP.md) | Approved |
| [`docs/LEARNING_ROADMAP.md`](LEARNING_ROADMAP.md) | Approved |
| [`docs/PROJECT_STATUS.md`](PROJECT_STATUS.md) | Approved |
| [`docs/ARCHITECTURE.md`](ARCHITECTURE.md) | Approved |
| [`docs/TECH_STACK.md`](TECH_STACK.md) | Approved |
| [`docs/ENGINEERING_STANDARDS.md`](ENGINEERING_STANDARDS.md) | Approved |
| [`docs/SECURITY.md`](SECURITY.md) | Approved |
| [`docs/adr/`](adr/README.md) | Index and ADR-0001 to ADR-0009 approved; ADR-0003 and ADR-0006 superseded in part by ADR-0009; [Decision Index](adr/DECISION_INDEX.md) |
| [`docs/benchmarks/`](benchmarks/README.md) | Approved: index, baseline configuration, benchmark protocol, task and result templates, run tooling; baseline tasks TB-001 to TB-005 frozen and executed once each with recorded results (see the [benchmark index](benchmarks/README.md)); no optimized runs or comparisons yet |
| Root `README.md`, `CLAUDE.md` | [`README.md`](../README.md) approved for the current documentation stage (Block 0.5); portfolio README in Stage 10; [`CLAUDE.md`](../CLAUDE.md) approved as the minimal Track B baseline |

Planned ADR topics: modular monolith, monorepo, frontend/backend boundaries, storage/jobs/versioning, LLM gateway, retrieval/RAG, agents/MCP, API/streaming, auth/security, evaluations/observability, testing, deployment and automation.

## 14. Success and completion criteria

The project is complete when all of the following are demonstrated with real evidence:

- Working private workflow and safe public demo workflow.
- LLM Gateway with both providers (OpenAI and Anthropic).
- Model Registry, manual model selection and policy-bounded automatic routing with token and cost accounting; bounded escalation; cross-model evaluation and measured comparison of routing strategies, including the LLM-based and evaluation-driven experiments (a negative result is valid evidence); multi-model agent orchestration within the bounded research workflow.
- Document versioning and indexing.
- Embeddings, hybrid search, reranking, RAG and validated citations.
- Bounded LangGraph research workflow.
- Minimum MCP integration.
- Comparative single-agent vs multi-agent experiment on equivalent research tasks, with documented criteria (a negative result is valid evidence).
- Typed API contracts and SSE.
- Durable worker.
- Authentication and data isolation.
- Security negative tests and documented residual risks.
- Reproducible evaluation reports; real usage, traces and costs.
- Docker and CI/CD.
- Claude Code baseline vs optimized benchmark, with justified rules, skills, hooks, subagents and MCP.
- README, architecture diagrams, screenshots/demo video, documented trade-offs.
- An independently explainable system design.

Additional conditions:

- No invented metrics and no production-readiness claims.
- Extended features are planned, not silently discarded; any replan is explicit.
- The public demo never exposes private engineering documentation or unrestricted paid operations.

## 15. Decision status

| Category | Items |
|---|---|
| **Approved** | Everything in §1–§14 unless listed below |
| **Resolved after baseline** | Multi-agent scope (2026-12-02) — see [§5.5](#55-agent-research). Architecture review decisions from Block 0.2 — see [Project Status](PROJECT_STATUS.md#resolved-decisions) and [Architecture](ARCHITECTURE.md). Automatic Model Routing scope (2026-12-05) — see [§5.11](#511-model-selection-and-routing); revised effort estimates (243.5-hour baseline, 60-hour reserve) and stage placement approved, and the component design accepted in [ADR-0006](adr/0006-model-registry-and-routing.md), on 2026-12-05 ([Implementation Roadmap](IMPLEMENTATION_ROADMAP.md#1-planning-baseline)) |
| **Candidates** | Vercel (frontend), Render (API/worker), managed Postgres/auth/object storage (portfolio hosting); dependency-cruiser (frontend cycle and resolved-path checks). Decided since the baseline: Auth0 instead of Supabase Auth ([ADR-0008](adr/0008-auth0-managed-identity-provider.md)); Import Linter for backend boundaries; a project-owned `fetch`-based SSE client ([ADR-0009](adr/0009-llm-execution-budget-reservation-and-streaming.md) D14) |
| **Pending verification at implementation** | Exact library versions and model IDs (Stage 3 models and SDKs verified in Blocks 3.1–3.6); hosting prices, streaming, worker and pgvector support; database schema and endpoint details. Python 3.13 was decided in Block 1.1 |
| **Implementation proposals (not separately approved)** | Security Lab placement; historical citation lifecycle after deletion (deletion itself follows the accepted logical-deletion and cleanup design in [Architecture §7.6](ARCHITECTURE.md#76-authorized-deletion-and-cleanup)) |
