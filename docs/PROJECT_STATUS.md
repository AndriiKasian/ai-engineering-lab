# AI Engineering Lab — Project Status

| Field | Value |
|---|---|
| Purpose | Canonical source for verified implementation progress, actual effort, open decisions and the next action |
| Status | Approved (Stage 0, Blocks 0.1–0.5) |
| Version | 1.0 |
| Last updated | 2026-12-02 |
| Related | [Project Brief](PROJECT_BRIEF.md) · [Implementation Roadmap](IMPLEMENTATION_ROADMAP.md) · [Learning Roadmap](LEARNING_ROADMAP.md) |

Only verified work is recorded as completed. Planned work is labeled as planned. Actual effort is recorded only when measured.

## Current checkpoint

| Item | Value |
|---|---|
| Current stage | Stage 0 — Documentation & Governance (completed — pending Git checkpoint) |
| Last completed block | Block 0.5 — Documentation Review & Git Checkpoint (completed — pending Git checkpoint) |
| Last Git-verified block | Block 0.4 — Claude Code Baseline & Benchmark Protocol (`a38a150`) |
| Next stage | Stage 1 — Application Foundation (after the Stage 0 commit and Git verification) |
| Documentation blockers | None |
| Track B measurements | None — no benchmark has been executed and no baseline measurements exist |
| Application implementation | Not started — no application code exists; Stage 1 is planned |
| Last completed stage | Stage −1 — Repository Setup |
| Next milestone | M1 — AI application foundation (48 h cumulative, end of Stage 3) |

## Latest verified Git checkpoint

Verified after the Block 0.4 commit, before Block 0.5 began:

| Item | Value |
|---|---|
| Repository | `AndriiKasian/ai-engineering-lab` |
| Branch | `main` |
| Initial commit | `460f4a1` |
| Latest verified commit | `a38a150` — `docs: establish Claude Code baseline and benchmark protocol` |
| Previous verified commits | `f0a2227` — `docs: establish engineering and security standards`; `b2703ec` — `docs: establish system architecture and technology stack`; `ee346df` — `docs: establish canonical project documentation`; `95bc5c2` — `chore: configure repository ignore rules` |
| Working tree | Clean |
| Local / remote divergence | 0 / 0 |
| Ignore-rule verification | 53/53 ignored paths and 56/56 trackable paths passed |
| Private planning material | Excluded from Git by the `/.local/` ignore rule |

## Stage progress

| Stage | Name | Status | Planned h | Actual h |
|---|---|---|---:|---|
| −1 | Repository Setup | Completed (verified) | 1 | Not recorded |
| 0 | Documentation & Governance | Completed — pending Git checkpoint | 5 | Not recorded |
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
| 0.2 | Architecture & Technology Stack | Completed — committed and pushed (`b2703ec`) | Approved | 1.0 | Not recorded |
| 0.3 | Engineering Standards, ADR & Security | Completed — committed and pushed (`f0a2227`) | Approved | 1.0 | Not recorded |
| 0.4 | Claude Code Baseline & Benchmark Protocol | Completed — committed and pushed (`a38a150`) | Approved | 0.75 | Not recorded |
| 0.5 | Documentation Review & Git Checkpoint | Completed — pending Git checkpoint | Approved | 0.75 | Not recorded |
| | **Total** | | | **5.0** | Not recorded |

Block 0.1 scope: `docs/PROJECT_BRIEF.md`, `docs/IMPLEMENTATION_ROADMAP.md`, `docs/LEARNING_ROADMAP.md`, `docs/PROJECT_STATUS.md`. Approved, committed and pushed as `ee346df`; synchronization verified (0/0).

Block 0.2 scope: [`docs/ARCHITECTURE.md`](ARCHITECTURE.md), [`docs/TECH_STACK.md`](TECH_STACK.md) and the condensed architecture summary in [Project Brief §11](PROJECT_BRIEF.md#11-approved-architectural-constraints-summary). Approved, committed and pushed as `b2703ec`; synchronization verified (0/0).

Block 0.3 scope: [`docs/ENGINEERING_STANDARDS.md`](ENGINEERING_STANDARDS.md), [`docs/SECURITY.md`](SECURITY.md), [`docs/adr/`](adr/README.md) (index and ADR-0001 to ADR-0004) and the accepted constraints in Architecture. Approved, committed and pushed as `f0a2227`; synchronization verified (0/0). All application security controls remain Planned; none is implemented.

Block 0.4 scope: root [`CLAUDE.md`](../CLAUDE.md) (minimal Track B baseline) and [`docs/benchmarks/`](benchmarks/README.md). Approved, committed and pushed as `a38a150`; synchronization verified (0/0). **No benchmark has been executed and no baseline measurements exist.**

Block 0.5 scope (approved, not yet committed): integrated review of all Stage 0 documentation, actual Mermaid rendering verification, an updated root [`README.md`](../README.md) for the current stage, one caption correction in [Architecture §2.2](ARCHITECTURE.md#22-containers-processes-and-external-services), reference updates in the Project Brief and this status update.

### Block 0.5 review findings

| Area | Finding |
|---|---|
| Cross-document consistency | Product scope, architecture, technology statuses, ADRs, standards, security controls, roadmaps, learning depths and Track B methodology are consistent. No contradictions requiring a decision were found. |
| Governance | Already established by existing documents: canonical sources and conflict handling ([Project Brief §13](PROJECT_BRIEF.md#13-working-model-and-governance)); ADR creation and supersession ([ADR index](adr/README.md)); documentation and status updates, Definition of Done and per-block Git checkpoints ([Engineering Standards §8](ENGINEERING_STANDARDS.md#8-definition-of-done-and-git-workflow), [Implementation Roadmap §9](IMPLEMENTATION_ROADMAP.md#9-block-execution-protocol)). No additional governance document is needed. |
| Implementation claims | No document presents a planned control, feature or measurement as implemented or verified. |
| Mermaid rendering | All 9 diagrams (all in [Architecture](ARCHITECTURE.md)) rendered successfully with `@mermaid-js/mermaid-cli` 11.17.1 using the local Chrome, from a temporary installation outside the repository; no syntax or rendering errors. Three diagrams (§2.2, §7.3, §10.3) were also inspected visually. **Limitation:** GitHub-specific rendering has not been verified. One caption defect fixed: §2.2 described trust zones as "dashed", but they render as labeled shaded boxes. |
| Effort tracking | Actual effort was not recorded for any Stage −1 or Stage 0 block (`Not recorded`), so the reforecasting policy has no actuals yet. Actual development effort is recorded from Stage 1 onward. |
| Stage 1 readiness | Ready to begin after the Stage 0 Git verification; no documentation blockers. See [Stage 1 readiness](#stage-1-readiness). |

### Stage 1 readiness

- **Established:** modular monolith with separate API and worker processes, monorepo layout, module boundaries and dependency rules, PostgreSQL/pgvector, generated contracts, approved frontend and backend baselines, quality gates and Definition of Done ([Architecture](ARCHITECTURE.md), [Tech Stack](TECH_STACK.md), [Engineering Standards](ENGINEERING_STANDARDS.md), ADR-0001 to ADR-0004).
- **Decided in Stage 1:** Python 3.12 vs 3.13; sync vs async database access (ADR); exact package names and module public-interface form; Import Linter and dependency-cruiser verification; Ruff rule set and mypy configuration; script and command names; per-tool dependency-audit blocking policy; migration consistency check; exact dependency versions.
- **Decided later, not blockers:** listed in [Architecture §13](ARCHITECTURE.md#13-deferred-decisions) (for example SSE semantics before Stage 3, identity provider in Stage 2, job mechanism in Stage 4).
- **Local tooling observed (read-only version checks, 2026-12-02):** Python 3.13.3, Corepack 0.32.0, Docker 29.8.2 with Compose v5.5.1, Git 2.54.0. **`uv` was not found on `PATH`.** Installing `uv` and the local environment compatibility checks (Python version, pnpm via Corepack, Node runtime policy, PostgreSQL/pgvector image versions) are Stage 1 activities.
- **Track B:** define the first baseline benchmark tasks with the [task template](benchmarks/TASK_TEMPLATE.md) at the start of Stage 1.
- **Stage 1 block breakdown:** defined when Stage 1 is planned ([Implementation Roadmap §7](IMPLEMENTATION_ROADMAP.md#7-stages)).

The portfolio-ready README remains a Stage 10 deliverable.

## Open decisions and blockers

### Blockers

None recorded.

### Open questions for review

None. The Block 0.3 questions are recorded under [Resolved decisions](#resolved-decisions).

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
| 2026-12-02 | **Capacity update.** Target 40–45 h/week, subject to availability; scope and B/P/D depth preserved. | [Implementation Roadmap §2](IMPLEMENTATION_ROADMAP.md#2-capacity-and-delivery-approach) |

## Next implementation action

1. Commit and push the final integrated Stage 0 checkpoint.
2. Verify Git synchronization (clean working tree, local/remote divergence 0/0) and record it as the verified Stage 0 checkpoint.
3. Begin Stage 1 — Application Foundation: block planning, `uv` installation and local environment compatibility checks, first Track B baseline task definitions, and recording of actual effort.
4. First Track B baseline measurements: several representative small tasks in early Stage 1, per the [benchmark protocol](benchmarks/BENCHMARK_PROTOCOL.md#8-integration-with-the-roadmap).

Track B: no benchmark has been executed and no baseline measurements exist.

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
