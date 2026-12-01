# AI Engineering Lab — Implementation Roadmap

| Field | Value |
|---|---|
| Purpose | Canonical source for implementation sequencing, stage scope, effort planning, milestones and forecasting |
| Status | Approved (Stage 0, Block 0.1) |
| Version | 1.0 |
| Last updated | 2026-12-02 |
| Baseline | Approved Project Brief v2.0 (2026-12-01) and Learning Roadmap v1.1, plus the approved capacity update recorded in [§2](#2-capacity-and-delivery-approach) |
| Related | [Project Brief](PROJECT_BRIEF.md) · [Learning Roadmap](LEARNING_ROADMAP.md) · [Project Status](PROJECT_STATUS.md) |

Requirements are defined in the [Project Brief](PROJECT_BRIEF.md); this document defines **when** and **in what order** they are delivered. Progress is recorded only in [Project Status](PROJECT_STATUS.md).

## 1. Planning baseline

| Item | Value |
|---|---|
| Baseline effort | 220 hours (Stages −1 to 12) |
| Reserve | 60 hours |
| Planning scenario | 280 hours |
| Nature | Planning estimates — not a hard cap and not hours that must be consumed |

## 2. Capacity and delivery approach

### Approved capacity update

The following update was approved after the Project Brief v2.0 baseline and supersedes its original 25 hours/week assumption:

- **Target development capacity:** 40–45 hours per week, subject to actual availability.
- The approved project scope is preserved.
- The B/P/D learning depth is preserved (see [Learning Roadmap](LEARNING_ROADMAP.md)).
- The 220-hour baseline and 60-hour reserve remain planning estimates, not mandatory hours to consume.
- Scope is not reduced automatically when estimates are exceeded.

### Delivery approach

- **Accelerate** familiar technologies, boilerplate, configuration and routine implementation.
- **Delegate** implementation and documentation updates actively to Claude Code, within the [block execution protocol](#9-block-execution-protocol).
- **Do not trade understanding for speed** on unfamiliar technologies.
- **Prioritize depth in:** Python, Backend Engineering, Embeddings, RAG, Agents, LangGraph, MCP, Evaluations, Application Security, AI Security and AI Architecture.
- **Preserve** architecture reviews, testing, security checks and documentation updates in every block.

## 3. Forecast

Forecasts are derived from planned hours and target capacity. They are **estimates, not commitments**, and no calendar dates are committed.

| Scenario | Hours | At 45 h/week | At 40 h/week |
|---|---:|---:|---:|
| Baseline | 220 | ≈ 4.9 weeks | 5.5 weeks |
| Baseline + reserve | 280 | ≈ 6.2 weeks | 7.0 weeks |

The original forecast of 8.8–11.2 weeks at 25 hours/week is superseded by the capacity update.

### Forecasting assumptions

- Capacity is a target; actual weekly hours may be lower.
- Stage estimates come from the approved baseline and have not been recalibrated against actual effort.
- Unfamiliar areas (Python backend, retrieval, agents, evaluations, security) may take longer than familiar areas.
- External factors (provider and hosting verification, pricing, compatibility checks) may affect specific stages.

### Reforecasting policy

- Track actual implementation effort per block and per stage in [Project Status](PROJECT_STATUS.md).
- Revise the completion forecast at each milestone, and periodically when actual effort diverges materially from plan.
- Record actual values only; do not estimate missing actuals retroactively.
- A forecast revision does not change scope.

## 4. Scope change and reserve usage principles

- The 60-hour reserve absorbs estimate overruns, verification work and unforeseen complexity within approved scope.
- Exceeding a stage estimate does **not** trigger automatic scope reduction.
- Material scope, architecture, security or cost changes require explicit approval and an update to the canonical documents.
- Extended (P1) features are planned, not silently discarded. Any deferral or replan is explicit and recorded.
- Security controls appropriate to actual risk are never traded for schedule.
- No new mandatory stages are added without explicit approval.

## 5. Stage overview

The approved sequence is linear: each stage builds on the outputs of the previous one. Security, evaluations and automation start early and run across stages (see [§8](#8-cross-cutting-tracks-and-concerns)).

| Stage | Name | Hours | Cumulative | Milestone |
|---|---|---:|---:|---|
| −1 | Repository Setup | 1 | 1 | |
| 0 | Documentation & Governance | 5 | 6 | |
| 1 | Application Foundation | 16 | 22 | |
| 2 | Identity & Access | 12 | 34 | |
| 3 | LLM Engineering | 14 | 48 | **M1** |
| 4 | Document Ingestion | 20 | 68 | |
| 5 | Embeddings & Vector Search | 20 | 88 | |
| 6 | RAG Engineering | 24 | 112 | **M2** |
| 7 | Agents & MCP | 30 | 142 | |
| 8 | Evaluations & Observability | 22 | 164 | **M3** |
| 9 | Security & Reliability | 16 | 180 | |
| 10 | Deployment & Portfolio | 14 | 194 | **M4** |
| 11 | AI Coding Automation Benchmark | 12 | 206 | Track B completion |
| 12 | AI System Design & Interviews | 14 | 220 | **M5** |
| — | Reserve | 60 | 280 | |

## 6. Milestones

| Milestone | Cumulative hours | Reached at end of | Meaning |
|---|---:|---|---|
| M1 | 48 | Stage 3 | AI application foundation |
| M2 | 112 | Stage 6 | RAG platform |
| M3 | 164 | Stage 8 | Agents and evaluations |
| M4 | 194 | Stage 10 | Portfolio release |
| M5 | 220 | Stage 12 | Completion |

## 7. Stages

Each stage lists its objective, approved deliverables and acceptance criteria. Detailed requirements are in the referenced [Project Brief](PROJECT_BRIEF.md) sections. Block-level breakdown and block acceptance criteria are defined when each stage is planned, following the [block execution protocol](#9-block-execution-protocol).

Every stage additionally requires: all required checks actually run and passing, documentation and [Project Status](PROJECT_STATUS.md) updated, and focused commits pushed.

### Stage −1 — Repository Setup (1 h, cumulative 1 h)

- **Objective:** establish the public repository safely.
- **Deliverables:** verify the existing repository and create it only if absent; `main` branch; MIT license; README; Python and Node ignore rules; remote sync.
- **Acceptance:** repository verified; local and remote in sync.
- **Depends on:** —

### Stage 0 — Documentation & Governance (5 h, cumulative 6 h)

- **Objective:** establish canonical documentation and governance before any application code.
- **Deliverables:** Project Brief, Architecture, Tech Stack, Implementation and Learning Roadmaps, Engineering Standards, initial ADR(s) and threat model, `CLAUDE.md` baseline, Project Status; commit.
- **Acceptance:** canonical documents reviewed and committed.
- **Block breakdown:** operational breakdown of the approved 5 hours; not a change to the approved roadmap.

  | Block | Name | Owns | Planned hours |
  |---|---|---|---:|
  | 0.1 | Canonical Project Documentation | `docs/PROJECT_BRIEF.md`, `docs/IMPLEMENTATION_ROADMAP.md`, `docs/LEARNING_ROADMAP.md`, `docs/PROJECT_STATUS.md` | 1.5 |
  | 0.2 | Architecture & Technology Stack | `docs/ARCHITECTURE.md`, `docs/TECH_STACK.md` | 1.0 |
  | 0.3 | Engineering Standards, ADR & Security | `docs/ENGINEERING_STANDARDS.md`, initial ADR(s) in `docs/adr/`, `docs/SECURITY.md` with the initial threat model | 1.0 |
  | 0.4 | Claude Code Baseline & Benchmark Protocol | `CLAUDE.md` and `docs/benchmarks/`: baseline configuration, benchmark methodology, measurement criteria and result templates | 0.75 |
  | 0.5 | Documentation Review & Git Checkpoint | Initial project-level `README.md` update; final integrated documentation review; final integrated Stage 0 Git checkpoint | 0.75 |
  | | **Total** | | **5.0** |

  The portfolio-ready README remains a Stage 10 deliverable.

- **Track B:** minimal `CLAUDE.md` baseline (start of Track B).
- **Depends on:** Stage −1.

### Stage 1 — Application Foundation (16 h, cumulative 22 h)

- **Objective:** a working, tested, end-to-end skeleton of the monorepo.
- **Deliverables:** monorepo; uv; FastAPI/Pydantic; PostgreSQL/Docker; SQLAlchemy/Alembic; React shell; generated API contracts; tests and CI.
- **Acceptance:** a working vertical slice.
- **Brief reference:** [§11](PROJECT_BRIEF.md#11-approved-architectural-constraints-summary), [§5.9](PROJECT_BRIEF.md#59-api-and-streaming).
- **Depends on:** Stage 0.

### Stage 2 — Identity & Access (12 h, cumulative 34 h)

- **Objective:** authenticated access with server-side authorization and isolation.
- **Deliverables:** identity provider; login and token validation; ownership; authorization; private and demo access; quotas; isolation tests.
- **Acceptance:** isolation tests in place and passing.
- **Brief reference:** [§5.8](PROJECT_BRIEF.md#58-identity-and-access).
- **Depends on:** Stage 1.

### Stage 3 — LLM Engineering (14 h, cumulative 48 h) — M1

- **Objective:** a working LLM-only assistant built on a provider-isolating gateway.
- **Deliverables:** SDK and LLM Gateway; prompts; structured outputs; persistence; SSE; usage; error handling; LLM-only Workspace.
- **Acceptance:** M1 — AI application foundation.
- **Brief reference:** [§5.3](PROJECT_BRIEF.md#53-conversations-and-llm), [§5.9](PROJECT_BRIEF.md#59-api-and-streaming).
- **Depends on:** Stage 2.

### Stage 4 — Document Ingestion (20 h, cumulative 68 h)

- **Objective:** secure, durable, versioned document ingestion.
- **Deliverables:** collections; schema; secure upload and storage; PDF/Markdown/TXT parsing; normalization and chunking; durable jobs and worker; versioning; Documents UI; tests.
- **Acceptance:** documents reach a parsed state before indexing.
- **Brief reference:** [§5.1](PROJECT_BRIEF.md#51-knowledge-sources-and-documents), [§5.2](PROJECT_BRIEF.md#52-ingestion).
- **Depends on:** Stage 3.

### Stage 5 — Embeddings & Vector Search (20 h, cumulative 88 h)

- **Objective:** indexed documents with a measured retrieval baseline.
- **Deliverables:** embedding provider and batching; pgvector exact cosine search; filters; HNSW; full-text search and RRF; retrieval baseline and experiments.
- **Acceptance:** documents indexed.
- **Brief reference:** [§5.4](PROJECT_BRIEF.md#54-retrieval-and-rag).
- **Depends on:** Stage 4.

### Stage 6 — RAG Engineering (24 h, cumulative 112 h) — M2

- **Objective:** grounded, cited, access-controlled answers.
- **Deliverables:** RAG baseline; context builder; citations; token budgets; hybrid search, reranking and query rewriting; abstention; access control; RAG UI and source viewer; tests.
- **Acceptance:** M2 — RAG platform.
- **Brief reference:** [§5.4](PROJECT_BRIEF.md#54-retrieval-and-rag).
- **Depends on:** Stage 5.

### Stage 7 — Agents & MCP (30 h, cumulative 142 h)

- **Objective:** bounded agentic research and a verified MCP integration.
- **Deliverables:** native tools, loop, state and limits; LangChain/LangGraph; research agent and trace; checkpoints and human-in-the-loop; MCP client/server; multi-agent comparison setup; UI and tests.
- **Acceptance:** bounded single-agent research workflow with traces; at least one verified restricted MCP integration; single-agent vs multi-agent comparison set up on equivalent research tasks with documented criteria.
- **Scope note:** single-agent workflow and the comparative experiment are P0; additional production multi-agent capabilities are P1 and added only where evidence justifies them; a distributed multi-agent platform is out of scope (see [Project Brief §5.5](PROJECT_BRIEF.md#55-agent-research)).
- **Brief reference:** [§5.5](PROJECT_BRIEF.md#55-agent-research), [§5.6](PROJECT_BRIEF.md#56-mcp).
- **Depends on:** Stage 6.

### Stage 8 — Evaluations & Observability (22 h, cumulative 164 h) — M3

- **Objective:** reproducible, measured quality comparisons with real observability.
- **Deliverables:** dataset and runner; retrieval, answer and citation metrics; LLM judge; Ragas; Anthropic provider; model and agent comparisons; Langfuse/OpenTelemetry; dashboard and regression.
- **Acceptance:** M3 — agents and evaluations, including measured single-agent vs multi-agent results (quality, task success, latency, tokens, estimated cost, reliability, orchestration complexity); a negative result is valid evidence.
- **Brief reference:** [§5.7](PROJECT_BRIEF.md#57-evaluations), [§5.10](PROJECT_BRIEF.md#510-usage-and-observability).
- **Depends on:** Stage 7.

### Stage 9 — Security & Reliability (16 h, cumulative 180 h)

- **Objective:** a reviewed and tested security posture with documented residual risks.
- **Deliverables:** threat model review; web/API/LLM audit; auth, upload, scans and quotas; injection, leakage, poisoning, tool and MCP tests; Security Lab and report.
- **Acceptance:** security report with negative test results and residual risks.
- **Brief reference:** [§10](PROJECT_BRIEF.md#10-security-requirements-high-level).
- **Depends on:** Stage 8.

### Stage 10 — Deployment & Portfolio (14 h, cumulative 194 h) — M4

- **Objective:** a safely deployed system and portfolio release.
- **Deliverables:** Docker; managed database, storage, API, worker and web; CI/CD; isolated demo; health checks and monitoring; IAM/S3 practice; polish; portfolio-ready README and screenshots.
- **Acceptance:** M4 — portfolio release.
- **Brief reference:** [§8](PROJECT_BRIEF.md#8-public-portfolio-and-demo-requirements).
- **Depends on:** Stage 9.

### Stage 11 — AI Coding Automation Benchmark (12 h, cumulative 206 h)

- **Objective:** a measured comparison of baseline and optimized Claude Code workflows.
- **Deliverables:** final comparable baseline and optimized experiments; quality gates; report.
- **Acceptance:** Track B completion.
- **Brief reference:** [§2](PROJECT_BRIEF.md#2-engineering-tracks).
- **Depends on:** Stage 10 and Track B evidence accumulated since Stage 0.

### Stage 12 — AI System Design & Interviews (14 h, cumulative 220 h) — M5

- **Objective:** independent, defensible understanding of the whole system.
- **Deliverables:** ML fundamentals; RAG, agent and security design; scale, reliability and cost; trade-offs; interview simulation and English presentation.
- **Acceptance:** M5 — completion (see [completion criteria](PROJECT_BRIEF.md#14-success-and-completion-criteria)).
- **Depends on:** Stage 11.

## 8. Cross-cutting tracks and concerns

| Concern | Start | Integration across stages |
|---|---|---|
| **Track A** — AI & LLM Systems | Stage 1 | Stages 3–8 build the AI capabilities; Stages 9–10 harden and deploy them; Stage 12 consolidates design understanding |
| **Track B** — AI Coding Automation | Stage 0 | Baseline `CLAUDE.md` in Stage 0; measured task data recorded throughout; rules, skills, hooks, subagents, MCP and headless/CI review added incrementally when justified; final benchmark in Stage 11 |
| **Security** | Stage 0 | Initial threat model in Stage 0; updated whenever trust boundaries change (auth, uploads, LLM, retrieval, agents, MCP, deployment); consolidated review in Stage 9 |
| **Evaluations** | Early | Instrumentation from the first LLM features; retrieval experiments from Stage 5; full evaluation stage in Stage 8 |
| **Documentation** | Stage 0 | Status and affected documents updated in every block; ADRs created just in time |

## 9. Block execution protocol

Every block follows this sequence:

1. Explain what, why and which competency the block develops.
2. Record an architecture decision if one is needed.
3. Issue a precise Claude Code task with scope, constraints, acceptance criteria, required checks and a required report.
4. Implement.
5. Inspect actual diffs and test results where needed.
6. Run a knowledge check focused on the relevant unfamiliar technologies and engineering decisions (see [Learning Roadmap](LEARNING_ROADMAP.md#8-knowledge-verification)). Familiar technologies are handled efficiently, without unnecessary basic explanations.
7. Update documentation and [Project Status](PROJECT_STATUS.md), including actual effort and blockers.
8. Make a focused commit and push after checks pass.

**Git workflow:** every completed and verified block gets its own focused commit and push. Stage-level checkpoints (for example Block 0.5 for Stage 0) are final integrated checkpoints, not the first commit of the stage's work.

Rules: never claim checks passed based on assumptions; no unrelated changes; no oversized implementation prompts; reopen approved decisions only for concrete reasons.
