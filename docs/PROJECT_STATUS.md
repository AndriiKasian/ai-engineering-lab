# AI Engineering Lab — Project Status

| Field | Value |
|---|---|
| Purpose | Canonical source for verified implementation progress, actual effort, open decisions and the next action |
| Status | Approved (Stage 0, Block 0.1) |
| Version | 1.0 |
| Last updated | 2026-12-02 |
| Related | [Project Brief](PROJECT_BRIEF.md) · [Implementation Roadmap](IMPLEMENTATION_ROADMAP.md) · [Learning Roadmap](LEARNING_ROADMAP.md) |

Only verified work is recorded as completed. Planned work is labeled as planned. Actual effort is recorded only when measured.

## Current checkpoint

| Item | Value |
|---|---|
| Current stage | Stage 0 — Documentation & Governance (in progress) |
| Last completed block | Block 0.1 — Canonical Project Documentation (completed — pending Git checkpoint) |
| Next block | Block 0.2 — Architecture & Technology Stack |
| Application implementation | Not started — no application code exists; Stage 1 is planned |
| Last completed stage | Stage −1 — Repository Setup |
| Next milestone | M1 — AI application foundation (48 h cumulative, end of Stage 3) |

## Latest verified Git checkpoint

Verified before Block 0.1 began:

| Item | Value |
|---|---|
| Repository | `AndriiKasian/ai-engineering-lab` |
| Branch | `main` |
| Initial commit | `460f4a1` |
| Latest verified commit | `95bc5c2` — `chore: configure repository ignore rules` |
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
| 0.1 | Canonical Project Documentation | Completed — pending Git checkpoint | Approved | 1.5 | Not recorded |
| 0.2 | Architecture & Technology Stack | Planned | Not started | 1.0 | — |
| 0.3 | Engineering Standards, ADR & Security | Planned | Not started | 1.0 | — |
| 0.4 | Claude Code Baseline & Benchmark Protocol | Planned | Not started | 0.75 | — |
| 0.5 | Documentation Review & Git Checkpoint | Planned | Not started | 0.75 | — |
| | **Total** | | | **5.0** | Not yet recorded |

Block 0.1 scope: `docs/PROJECT_BRIEF.md`, `docs/IMPLEMENTATION_ROADMAP.md`, `docs/LEARNING_ROADMAP.md`, `docs/PROJECT_STATUS.md`. Approved after two review rounds; not yet committed. The latest verified Git checkpoint above still reflects the state before Block 0.1.

Remaining Stage 0 deliverables (planned, not yet created):

| Block | Deliverables |
|---|---|
| 0.2 | `docs/ARCHITECTURE.md`, `docs/TECH_STACK.md` |
| 0.3 | `docs/ENGINEERING_STANDARDS.md`, initial ADR(s) in `docs/adr/`, `docs/SECURITY.md` with the initial threat model |
| 0.4 | `CLAUDE.md` and `docs/benchmarks/` (baseline configuration, benchmark methodology, measurement criteria, result templates) |
| 0.5 | Initial project-level `README.md` update; final integrated documentation review; final integrated Stage 0 Git checkpoint |

The portfolio-ready README is a Stage 10 deliverable.

## Open decisions and blockers

### Blockers

None recorded.

### Open questions for review

None.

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
| Security Lab placement | Implementation proposal (subsection of Evaluations or separate navigation item) |
| Deletion and citation lifecycle | Implementation proposal |

## Resolved decisions

| Date | Decision | Recorded in |
|---|---|---|
| 2026-12-02 | **Multi-agent scope.** Single-agent research workflow: P0. One comparative single-agent vs multi-agent experiment on equivalent research tasks with documented criteria (quality, task success, latency, tokens, estimated cost, reliability, orchestration complexity): P0, required for completion; a negative result is valid evidence. Additional production multi-agent capabilities: P1, only where justified by evidence. Distributed multi-agent platform: out of scope. Learning depth: multi-agent practice P; agent architecture and design D. Resolves the conflict between Project Brief v2.0 (completion criteria) and Learning Roadmap v1.1 ("planned extension"). | [Project Brief §5.5](PROJECT_BRIEF.md#55-agent-research), [Learning Roadmap §3](LEARNING_ROADMAP.md#3-competencies-and-required-depth) |
| 2026-12-02 | **Stage 0 deliverable ownership.** Block 0.4 owns `CLAUDE.md` and `docs/benchmarks/`; Block 0.5 owns the initial project-level `README.md` update and the final integrated documentation review; the portfolio-ready README remains in Stage 10. | [Implementation Roadmap — Stage 0](IMPLEMENTATION_ROADMAP.md#stage-0--documentation--governance-5-h-cumulative-6-h) |
| 2026-12-02 | **Git workflow.** Every completed and verified block gets its own focused commit and push. Block 0.5 is the final integrated Stage 0 checkpoint, not the first documentation commit. Block 0.1 is committed separately after final document approval. | [Implementation Roadmap §9](IMPLEMENTATION_ROADMAP.md#9-block-execution-protocol) |
| 2026-12-02 | **Capacity update.** Target 40–45 h/week, subject to availability; scope and B/P/D depth preserved. | [Implementation Roadmap §2](IMPLEMENTATION_ROADMAP.md#2-capacity-and-delivery-approach) |

## Next implementation action

1. Commit and push Block 0.1 as a separate focused commit.
2. Verify Git synchronization (clean working tree, local/remote divergence 0/0) and record the new verified checkpoint.
3. Proceed to Block 0.2 — Architecture & Technology Stack.

## Change log

| Date | Version | Change |
|---|---|---|
| 2026-12-02 | 1.0 | Initial status document created in Block 0.1 (pending review). |
| 2026-12-02 | 1.0 | First-review corrections: multi-agent scope resolved, Stage 0 block breakdown added (pending final review). |
| 2026-12-02 | 1.0 | Stage 0 deliverable ownership and per-block Git workflow recorded (pending final review). |
| 2026-12-02 | 1.0 | Block 0.1 documents approved in final review; Block 0.1 completed — pending Git checkpoint. |
