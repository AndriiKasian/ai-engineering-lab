# AI Engineering Lab — Project Status

| Field | Value |
|---|---|
| Purpose | Canonical source for verified implementation progress, actual effort, open decisions and the next action |
| Status | Approved (Stage 0, Blocks 0.1–0.2) |
| Version | 1.0 |
| Last updated | 2026-12-02 |
| Related | [Project Brief](PROJECT_BRIEF.md) · [Implementation Roadmap](IMPLEMENTATION_ROADMAP.md) · [Learning Roadmap](LEARNING_ROADMAP.md) |

Only verified work is recorded as completed. Planned work is labeled as planned. Actual effort is recorded only when measured.

## Current checkpoint

| Item | Value |
|---|---|
| Current stage | Stage 0 — Documentation & Governance (in progress) |
| Last completed block | Block 0.2 — Architecture & Technology Stack (completed — pending Git checkpoint) |
| Last Git-verified block | Block 0.1 — Canonical Project Documentation (`ee346df`) |
| Next block | Block 0.3 — Engineering Standards, ADR & Security (begins after Block 0.2 Git verification) |
| Application implementation | Not started — no application code exists; Stage 1 is planned |
| Last completed stage | Stage −1 — Repository Setup |
| Next milestone | M1 — AI application foundation (48 h cumulative, end of Stage 3) |

## Latest verified Git checkpoint

Verified after the Block 0.1 commit, before Block 0.2 began:

| Item | Value |
|---|---|
| Repository | `AndriiKasian/ai-engineering-lab` |
| Branch | `main` |
| Initial commit | `460f4a1` |
| Latest verified commit | `ee346df` — `docs: establish canonical project documentation` |
| Previous verified commit | `95bc5c2` — `chore: configure repository ignore rules` |
| Working tree | Clean |
| Local / remote divergence | 0 / 0 |
| Ignore-rule verification | 53/53 ignored paths and 56/56 trackable paths passed |
| Private planning material | Excluded from Git by the `/.local/` ignore rule |

## Stage progress

| Stage | Name | Status | Planned h | Actual h |
|---|---|---|---:|---|
| −1 | Repository Setup | Completed (verified) | 1 | Not recorded |
| 0 | Documentation & Governance | In progress | 5 | Not yet recorded |
| 1 | Application Foundation | Planned | 16 | — |
| 2 | Identity & Access | Planned | 12 | — |
| 3 | LLM Engineering | Planned | 14 | — |
| 4 | Document Ingestion | Planned | 20 | — |
| 5 | Embeddings & Vector Search | Planned | 20 | — |
| 6 | RAG Engineering | Planned | 24 | — |
| 7 | Agents & MCP | Planned | 30 | — |
| 8 | Evaluations & Observability | Planned | 22 | — |
| 9 | Security & Reliability | Planned | 16 | — |
| 10 | Deployment & Portfolio | Planned | 14 | — |
| 11 | AI Coding Automation Benchmark | Planned | 12 | — |
| 12 | AI System Design & Interviews | Planned | 14 | — |
| | **Total** | | **220** (+60 reserve) | — |

Forecasting and capacity assumptions are defined in the [Implementation Roadmap](IMPLEMENTATION_ROADMAP.md#3-forecast).

## Completed work (verified)

### Stage −1 — Repository Setup

| Block | Name | Status |
|---|---|---|
| −1.1 | Repository Initialization | Completed |
| −1.2 | Repository Hygiene & Security | Completed |
| −1.3 | Final Verification & Commit | Completed |

Outcome: public repository on `main` with MIT license, minimal README and repository-wide ignore rules covering dependencies, build outputs, caches, environment files, credentials, local runtime artifacts, private datasets, private evaluation artifacts and machine-specific Claude Code settings. Verified as described in [Latest verified Git checkpoint](#latest-verified-git-checkpoint).

## Current work

### Stage 0 — Documentation & Governance

Work status describes the actual state of the deliverables; review status describes documentation review. Block breakdown is defined in the [Implementation Roadmap](IMPLEMENTATION_ROADMAP.md#stage-0--documentation--governance-5-h-cumulative-6-h).

| Block | Name | Work status | Review status | Planned h | Actual h |
|---|---|---|---|---:|---|
| 0.1 | Canonical Project Documentation | Completed — committed and pushed (`ee346df`) | Approved | 1.5 | Not recorded |
| 0.2 | Architecture & Technology Stack | Completed — pending Git checkpoint | Approved | 1.0 | Not recorded |
| 0.3 | Engineering Standards, ADR & Security | Planned | Not started | 1.0 | — |
| 0.4 | Claude Code Baseline & Benchmark Protocol | Planned | Not started | 0.75 | — |
| 0.5 | Documentation Review & Git Checkpoint | Planned | Not started | 0.75 | — |
| | **Total** | | | **5.0** | Not yet recorded |

Block 0.1 scope: `docs/PROJECT_BRIEF.md`, `docs/IMPLEMENTATION_ROADMAP.md`, `docs/LEARNING_ROADMAP.md`, `docs/PROJECT_STATUS.md`. Approved, committed and pushed as `ee346df`; synchronization verified (0/0).

Block 0.2 scope (approved, not yet committed): [`docs/ARCHITECTURE.md`](ARCHITECTURE.md), [`docs/TECH_STACK.md`](TECH_STACK.md), the condensed architecture summary in [Project Brief §11](PROJECT_BRIEF.md#11-approved-architectural-constraints-summary) and this status update.

Remaining Stage 0 deliverables (planned, not yet created):

| Block | Deliverables |
|---|---|
| 0.3 | `docs/ENGINEERING_STANDARDS.md`, initial ADR(s) in `docs/adr/`, `docs/SECURITY.md` with the initial threat model |
| 0.4 | `CLAUDE.md` and `docs/benchmarks/` (baseline configuration, benchmark methodology, measurement criteria, result templates) |
| 0.5 | Initial project-level `README.md` update; final integrated documentation review; final integrated Stage 0 Git checkpoint |

The portfolio-ready README is a Stage 10 deliverable.

## Open decisions and blockers

### Blockers

None recorded.

### Open questions for review

None. The five Block 0.2 design questions are recorded under [Resolved decisions](#resolved-decisions).

### Pending decisions (approved as pending verification at implementation)

| Decision | Current state |
|---|---|
| Python version | 3.12 or 3.13, after compatibility check |
| Identity provider | Supabase Auth is a candidate |
| Portfolio hosting | Vercel (frontend), Render (API/worker), managed Postgres/auth/object storage are candidates; prices, streaming, worker and pgvector support not yet verified |
| Exact library versions and model IDs | To be verified at implementation |
| Boundary enforcement tooling | Import Linter and dependency-cruiser are candidates |
| SSE client | Fetch-based client or fetch-event-source |
| Database schema and endpoint details | To be defined before migrations / implementation |
| Further architecture-level deferrals | Listed in [Architecture §13](ARCHITECTURE.md#13-deferred-decisions), including ownership of the reusable citation/evidence-validation contract (Stage 6; retrieval is a candidate) |
| Security Lab placement | Implementation proposal (subsection of Evaluations or separate navigation item) |
| Deletion and citation lifecycle | Implementation proposal |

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
| 2026-12-02 | **Capacity update.** Target 40–45 h/week, subject to availability; scope and B/P/D depth preserved. | [Implementation Roadmap §2](IMPLEMENTATION_ROADMAP.md#2-capacity-and-delivery-approach) |

## Next implementation action

1. Commit and push Block 0.2 as a separate focused commit.
2. Verify Git synchronization (clean working tree, local/remote divergence 0/0) and record the new verified checkpoint.
3. After Git verification, begin Block 0.3 — Engineering Standards, ADR & Security.

Mermaid rendering verification of the architecture diagrams remains deferred to Block 0.5.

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
