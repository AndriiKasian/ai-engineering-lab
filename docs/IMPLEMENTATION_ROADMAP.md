# AI Engineering Lab — Implementation Roadmap

| Field | Value |
|---|---|
| Purpose | Canonical source for implementation sequencing, stage scope, effort planning, milestones and forecasting |
| Status | Approved (Stage 0, Block 0.1); Automatic Model Routing scope and the revised estimates in [§1.1](#11-revision-2026-12-05-automatic-model-routing) approved 2026-12-05; Stage 2 isolation testing scope approved 2026-12-09 (Task 2.3.4 acceptance); capacity update, delivery workflow, 2026-12-14 reforecast and target date approved 2026-12-14; block protocol closure checks and the Block 3.8/3.9 assignments of the architecture documentation audit approved 2026-12-17 |
| Version | 1.9 |
| Last updated | 2026-12-23 |
| Baseline | Approved Project Brief v2.0 (2026-12-01) and Learning Roadmap v1.1, plus the approved capacity update recorded in [§2](#2-capacity-and-delivery-approach) and the Automatic Model Routing scope ([Project Brief §5.11](PROJECT_BRIEF.md#511-model-selection-and-routing)) |
| Related | [Project Brief](PROJECT_BRIEF.md) · [Learning Roadmap](LEARNING_ROADMAP.md) · [Project Status](PROJECT_STATUS.md) |

Requirements are defined in the [Project Brief](PROJECT_BRIEF.md); this document defines **when** and **in what order** they are delivered. Progress is recorded only in [Project Status](PROJECT_STATUS.md).

## 1. Planning baseline

| Item | Value |
|---|---|
| Baseline effort | 243.5 hours (Stages −1 to 12): the original 220-hour baseline plus 23.5 hours for Automatic Model Routing ([§1.1](#11-revision-2026-12-05-automatic-model-routing)) |
| Reserve | 60 hours (unchanged) |
| Planning scenario | 303.5 hours |
| Nature | Planning estimates — not a hard cap and not hours that must be consumed |

### 1.1 Revision 2026-12-05: Automatic Model Routing

The developer approved Automatic Model Routing as mandatory P0 scope ([Project Brief §5.11](PROJECT_BRIEF.md#511-model-selection-and-routing)). No other approved scope is reduced to keep the 220-hour baseline, and the reserve is not used to absorb new scope. The developer accepted the revised estimates on 2026-12-05 (baseline 243.5 hours, reserve 60 hours, planning scenario 303.5 hours) and, in the same review, moved the Anthropic adapter and baseline budget-aware routing into Stage 3 without changing the 243.5-hour baseline. The table shows the final allocation; "Moved" is approved hours re-placed between stages, not new hours.

| Stage | Original h | Moved h | Already included (not re-counted) | Additional implementation h | Additional learning h | Additional total h | Revised h |
|---|---:|---:|---|---:|---:|---:|---:|
| 3 LLM Engineering | 14 | +2.0 | LLM Gateway, model configuration, usage capture (model, tokens, latency, success, estimated cost), budgets; **moved in from Stage 8:** Anthropic adapter (2.0 h of Stage 8's original hours) | 6.5 — Model Registry with versioned pricing; Model Router with manual selection, authorized rule-based routing and mandatory policy enforcement before every provider call; baseline budget-aware routing with atomic budget reservation and usage reconciliation (1.0 h moved from Stage 6's additional hours); requested vs actual model and routing reason in usage; tests | 1.5 — model selection and capabilities, routing strategies, token accounting and cost engineering (D) | 8.0 | 24.0 |
| 6 RAG Engineering | 24 | — | Token budgets and context limits | 1.5 — extension of the Stage 3 routing and budget mechanisms to RAG workloads (retrieved context, context limits, embedding costs, per-step model choice); tests | 0.5 | 2.0 | 26.0 |
| 7 Agents & MCP | 30 | — | Agent loop, limits and budgets; single- vs multi-agent comparison setup | 3.5 — per-task model selection in the research workflow; bounded escalation; multi-model agent orchestration within the single-agent-first policy; tests | 1.0 — escalation and orchestration trade-offs | 4.5 | 34.5 |
| 8 Evaluations & Observability | 22 | −2.0 | Evaluation runner, OpenAI vs Anthropic and agent comparisons, cost and latency reporting (Anthropic adapter moved to Stage 3) | 5.5 — routing-strategy comparison harness; LLM-based routing experiment; evaluation-driven routing experiment; cost–quality analysis across models | 0.5 — cross-model evaluation design beyond the existing provider comparison | 6.0 | 26.0 |
| 11 AI Coding Automation Benchmark | 12 | — | Benchmark protocol, baseline vs optimized comparison | 1.5 — Claude Code model selection and task allocation experiments under Track B | 0.5 | 2.0 | 14.0 |
| 12 AI System Design & Interviews | 14 | — | Scale, reliability and cost trade-offs | — | 1.0 — consolidation of routing architecture into system design and interview material | 1.0 | 15.0 |
| **Total** | **116** | **0** | | **18.5** | **5.0** | **23.5** | **139.5** |

Allocation history: the first proposal (2026-12-05) placed the Anthropic adapter in Stage 8 and budget-aware routing in Stage 6, giving Stage 3 = 21, Stage 6 = 27 and Stage 8 = 28 hours (M1 at 55, M2 at 122 hours). The approved allocation above moves 2.0 original hours (Stage 8 → 3) and 1.0 additional hour (Stage 6 → 3); totals are unchanged.

Assumptions:

- Learning hours cover only competencies that are new or deepened ([Learning Roadmap §3](LEARNING_ROADMAP.md#3-competencies-and-required-depth)). The existing LLM competency already includes model selection and token/cost limits at D depth, so it is extended, not counted again; knowledge checks of the block protocol are part of the hours above, not separate.
- Implementation hours include tests, security negative tests for routing policy (Security T30–T32) and documentation for the feature in its stage. The Stage 9 security review covers routing within its existing hours; Stages −1 to 2, 4, 5, 9 and 10 are unchanged.
- The Anthropic adapter is delivered in Stage 3 immediately after the OpenAI adapter, so routing and multi-model orchestration span both providers from Stage 3. The 2.0 hours re-placed from Stage 8 are a planning allocation of Stage 8's original estimate, which did not itemize the adapter; an overrun is absorbed under [§4](#4-scope-change-and-reserve-usage-principles), not by cutting scope.
- Atomic budget reservation and usage reconciliation refine the budgets already in Stage 3; their hours come from the re-placed 1.0 hour of budget-aware routing. Concrete mechanisms are designed in Stage 3.
- Before private project data is sent to either provider, their retention, training and data-handling policies are verified ([Security](SECURITY.md)); this is part of the Stage 3 hours.
- Advanced adaptive routing (P1) is not estimated and is added only with a demonstrated benefit.
- Real-provider routing experiments are small and budgeted; their paid usage is outside these hours.

## 2. Capacity and delivery approach

### Approved capacity update

The following update was approved after the Project Brief v2.0 baseline and supersedes its original 25 hours/week assumption:

- **Target development capacity:** 40–45 hours per week, subject to actual availability.
- The approved project scope is preserved.
- The B/P/D learning depth is preserved (see [Learning Roadmap](LEARNING_ROADMAP.md)).
- The baseline (220 hours, revised to 243.5 hours with Automatic Model Routing) and the 60-hour reserve remain planning estimates, not mandatory hours to consume.
- Scope is not reduced automatically when estimates are exceeded.

### Capacity update 2026-12-14

- **Available capacity:** up to 60 hours per week, subject to actual sustainable workload; it supersedes the 40–45 hours/week target above for forecasting.
- **Target completion date:** 2027-01-15 ([Project Brief §1](PROJECT_BRIEF.md#1-overview-and-objectives)) — a planning target, not a commitment. It does not reduce approved scope, estimates, quality or security gates; forecasts stay estimates ([§3](#3-forecast)).

### Delivery approach

- **Workflow:** Specify → Design → Delegate → Verify → Learn → Ship, implemented by the [block execution protocol](#9-block-execution-protocol).
- **Accelerate** familiar technologies, boilerplate, configuration and routine implementation.
- **Delegate** implementation and documentation updates actively to Claude Code, within the [block execution protocol](#9-block-execution-protocol).
- **Do not trade understanding for speed** on unfamiliar technologies.
- **Prioritize depth in:** Python, Backend Engineering, Embeddings, RAG, Agents, LangGraph, MCP, Evaluations, Application Security, AI Security and AI Architecture.
- **Preserve** architecture reviews, testing, security checks and documentation updates in every block.
- **Developer responsibility:** architecture, technical decisions, acceptance and verification stay with the developer; Claude Code takes implementation, boilerplate, routine tests and documentation maintenance where appropriate.
- **No waste:** no manual implementation without learning or engineering value, no unnecessary preparation, duplicated reviews, speculative abstractions or repeated verification without a concrete reason; existing evidence, benchmark tooling and acceptance procedures are reused.
- **Unchanged:** the benchmark protocol, all mandatory quality and security gates, incremental delivery (scoped tasks, documentation, commit, push, CI) and the main-repository and benchmark-worktree isolation ([Engineering Standards §8.1](ENGINEERING_STANDARDS.md#81-terminal-and-session-isolation)).

## 3. Forecast

Forecasts are derived from planned hours and target capacity. They are **estimates, not commitments**, and no calendar dates are committed.

| Scenario | Hours | At 45 h/week | At 40 h/week |
|---|---:|---:|---:|
| Baseline | 243.5 | ≈ 5.4 weeks | ≈ 6.1 weeks |
| Baseline + reserve | 303.5 | ≈ 6.7 weeks | ≈ 7.6 weeks |

### Reforecast 2026-12-14

Remaining nominal effort, from planned hours (no actual effort has been recorded, so none is used):

| Item | Hours |
|---|---:|
| Completed, planned hours: Stages −1, 0, 1 (22) and Blocks 2.1–2.4 (7) | 29 |
| Remaining baseline: Blocks 2.5–2.7 (5) and Stages 3–12 (209.5) | 214.5 |
| Remaining baseline + reserve (60, unused in the records) | 274.5 |

Window to the target date (2026-12-14 → 2027-01-15): about 4.6 weeks.

| Capacity | Remaining baseline | Baseline + reserve | Available until 2027-01-15 | Assessment |
|---|---:|---:|---:|---|
| 45 h/week | ≈ 4.8 weeks | ≈ 6.1 weeks | ≈ 206 h | Target not reached even without overruns (≈ 9 h short of the baseline) |
| 50 h/week | ≈ 4.3 weeks | ≈ 5.5 weeks | ≈ 229 h | Baseline fits with ≈ 14 h margin; overruns beyond that miss the target |
| 60 h/week | ≈ 3.6 weeks | ≈ 4.6 weeks | ≈ 274 h | Baseline fits; the full reserve only just fits |

The target is feasible only with sustained 50–60 h/week and limited overruns. The estimates have not been calibrated against actual effort, unfamiliar stages (3–9) may take longer, and holiday availability, provider and hosting verification and paid-usage budgets are outside the hours. Estimates were not reduced to fit the date; if the date becomes unrealistic, the forecast is revised, not the scope ([Reforecasting policy](#reforecasting-policy)).

Before the 2026-12-05 revision the forecast was 4.9–5.5 weeks (baseline, 220 h) and 6.2–7.0 weeks (with reserve, 280 h). The original forecast of 8.8–11.2 weeks at 25 hours/week is superseded by the capacity update.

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
- A new technology, capability or learning objective is proposed with its necessity, expected value, alternatives, implementation complexity and timeline impact, and introduced only after explicit developer approval when it changes scope or architecture. Learning emphases ([Learning Roadmap §5](LEARNING_ROADMAP.md#5-learning-strategy-and-pace)) never authorize implementation scope by themselves.

## 5. Stage overview

The approved sequence is linear: each stage builds on the outputs of the previous one. Security, evaluations and automation start early and run across stages (see [§8](#8-cross-cutting-tracks-and-concerns)).

| Stage | Name | Hours | Cumulative | Milestone |
|---|---|---:|---:|---|
| −1 | Repository Setup | 1 | 1 | |
| 0 | Documentation & Governance | 5 | 6 | |
| 1 | Application Foundation | 16 | 22 | |
| 2 | Identity & Access | 12 | 34 | |
| 3 | LLM Engineering | 24 | 58 | **M1** |
| 4 | Document Ingestion | 20 | 78 | |
| 5 | Embeddings & Vector Search | 20 | 98 | |
| 6 | RAG Engineering | 26 | 124 | **M2** |
| 7 | Agents & MCP | 34.5 | 158.5 | |
| 8 | Evaluations & Observability | 26 | 184.5 | **M3** |
| 9 | Security & Reliability | 16 | 200.5 | |
| 10 | Deployment & Portfolio | 14 | 214.5 | **M4** |
| 11 | AI Coding Automation Benchmark | 14 | 228.5 | Track B completion |
| 12 | AI System Design & Interviews | 15 | 243.5 | **M5** |
| — | Reserve | 60 | 303.5 | |

Stages 3, 6, 7, 8, 11 and 12 include the Automatic Model Routing additions of [§1.1](#11-revision-2026-12-05-automatic-model-routing).

## 6. Milestones

| Milestone | Cumulative hours | Reached at end of | Meaning |
|---|---:|---|---|
| M1 | 58 | Stage 3 | AI application foundation with both providers, including model registry, manual selection, rule-based and baseline budget-aware routing, mandatory policy enforcement and token/cost accounting |
| M2 | 124 | Stage 6 | RAG platform |
| M3 | 184.5 | Stage 8 | Agents and evaluations, including measured routing and cross-model comparisons |
| M4 | 214.5 | Stage 10 | Portfolio release |
| M5 | 243.5 | Stage 12 | Completion |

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
- **Isolation testing scope (approved 2026-12-09):** Stage 2 isolation tests (Block 2.7) verify only the identity and access mechanisms implemented by then: distinct internal identities for different authenticated users; no caller-controlled principal substitution; authentication enforcement and bypass prevention; private and demo principal separation; private and demo endpoint access boundaries; isolation of the implemented user and demo quota scopes. Business-resource isolation (documents, collections, embeddings, retrieval, conversations, RAG context, agent tools, evaluation results) is implemented and verified incrementally by each resource-owning module, with negative authorization and cross-user isolation tests when its resources are introduced; no artificial business resources or speculative authorization abstractions are created for Stage 2, and Stage 2 closure does not claim business-resource isolation.
- **Brief reference:** [§5.8](PROJECT_BRIEF.md#58-identity-and-access).
- **Depends on:** Stage 1.

### Stage 3 — LLM Engineering (24 h, cumulative 58 h) — M1

- **Objective:** a working LLM-only assistant built on a provider-isolating gateway with policy-bounded model selection.
- **Deliverables:** LLM Gateway contract; OpenAI adapter, then the Anthropic adapter (after verifying both providers' retention, training and data-handling policies); provider-independent Model Registry (identifiers, capabilities, context limits, versioned pricing); Model Router with manual selection, automatic rule-based routing and baseline budget-aware routing; mandatory policy enforcement before every provider call (allowed models, provider and data handling, capabilities, context limits, authorization and quota through their owners' contracts, budget), including for manual selection; atomic budget reservation and usage reconciliation for every paid invocation; token and cost accounting for every call (requested and actual model, routing reason, tokens, estimated cost, latency); prompts; structured outputs; persistence; SSE; error handling; LLM-only Workspace.
- **Acceptance:** M1 — AI application foundation with both providers; manual selection is executed as selected or refused, never replaced; automatic routing runs only under an explicitly selected or authorized policy; concurrent admission never reserves more than the configured available budget — actual provider charges may exceed an estimate, and such overruns are recorded, surfaced and prevent further unaffordable admission (an application admission budget, not a provider billing guarantee; corrected 2026-12-15); routing policy negative tests pass.
- **Approved block breakdown (2026-12-15):** 3.1 Provider Verification & LLM Execution Design (2 h); 3.2 Model Registry & Pricing (1.5 h); 3.3 LLM Gateway & OpenAI Adapter (3 h); 3.4 Anthropic Adapter & Normalization Parity (1.5 h); 3.5 Token & Cost Accounting (2.5 h); 3.6 Application Admission, Budget Reservation & Reconciliation (3.5 h); 3.7 Model Router: Manual, Rule-Based, Budget-Aware (2.5 h); 3.8 Conversations, Chat Runs & SSE API (3.5 h); 3.9 Workspace LLM-only Chat (2.5 h); 3.10 Integrated Verification & M1 (1.5 h). Original allocation 24 h (unchanged); risk-adjusted forecast 28–32 h (a forecast, not a measured overrun; not deducted from the reserve). Design: [ADR-0009](adr/0009-llm-execution-budget-reservation-and-streaming.md). Assigned by the architecture documentation audit (2026-12-17), within the existing blocks:
  - Block 3.8 defines the server-side SSE event contract and its protocol guarantees, and verifies the routing API trust boundary: clients send only a selection; the server routes and admits in the same request ([ADR-0009 R9](adr/0009-llm-execution-budget-reservation-and-streaming.md#block-37-implementation-record), assigned at Block 3.7 closure);
  - Block 3.8 was implemented in Tasks 3.8.1–3.8.5 (2026-12-18 to 2026-12-22) and was accepted and closed on 2026-12-22 ([Project Status](PROJECT_STATUS.md#block-38--conversations-chat-runs--sse-api));
  - Block 3.9 (Workspace LLM-only chat) implemented frontend runtime validation of SSE payloads, the automated frontend feature-boundary rules with negative controls, the Workspace chat with streaming, cancellation and recovery, and safe Markdown with measured usage; it was completed on 2026-12-23 ([Project Status](PROJECT_STATUS.md#block-39--workspace-llm-only-chat)). Block 3.10 (Integrated Verification & M1) verified every M1 acceptance criterion against implementation and recorded evidence on 2026-12-23 (technically complete, pending Architect acceptance; [Project Status](PROJECT_STATUS.md#block-310--integrated-verification--m1)). Stage 4 is the next stage.
- **Brief reference:** [§5.3](PROJECT_BRIEF.md#53-conversations-and-llm), [§5.9](PROJECT_BRIEF.md#59-api-and-streaming), [§5.11](PROJECT_BRIEF.md#511-model-selection-and-routing).
- **Depends on:** Stage 2.

### Stage 4 — Document Ingestion (20 h, cumulative 78 h)

- **Objective:** secure, durable, versioned document ingestion.
- **Deliverables:** collections; schema; secure upload and storage; PDF/Markdown/TXT parsing; normalization and chunking; durable jobs and worker; versioning; Documents UI; tests.
- **Acceptance:** documents reach a parsed state before indexing.
- **Approved block breakdown (2026-12-24; [ADR-0010 D7](adr/0010-document-ingestion-and-durable-jobs.md)):** 4.1 Ingestion Architecture & Design (2 h); 4.2 Knowledge Schema & Collections (3 h); 4.3 Durable Jobs & Background Worker (3.5 h); 4.4 Secure Upload, Storage & Versioning (3.5 h); 4.5 Parsing, Normalization & Chunking (4 h); 4.6 Documents & Collections UI (2.5 h); 4.7 Integrated Verification (1.5 h). The stage total is unchanged at 20 h; this is an operational breakdown, not a change to the approved roadmap. The Documents UI is desktop-first on the existing basic responsive navigation, with no separate mobile-optimization workstream. The stage ends at an explicit `parsed` version state; embeddings, indexing and activation are Stage 5.
- **Progress (2026-12-25):** Block 4.1 accepted and committed (`6bbb8fd`); Block 4.2 committed (`91f8f99`, [Project Status](PROJECT_STATUS.md#block-42--knowledge-schema--collections)); Block 4.3 implemented, pending Architect acceptance ([Project Status](PROJECT_STATUS.md#block-43--durable-jobs--background-worker)); Blocks 4.4–4.7 not started. The 20 h baseline is unchanged.
- **Brief reference:** [§5.1](PROJECT_BRIEF.md#51-knowledge-sources-and-documents), [§5.2](PROJECT_BRIEF.md#52-ingestion).
- **Depends on:** Stage 3.

### Stage 5 — Embeddings & Vector Search (20 h, cumulative 98 h)

- **Objective:** indexed documents with a measured retrieval baseline.
- **Deliverables:** embedding provider and batching; pgvector exact cosine search; filters; HNSW; full-text search and RRF; retrieval baseline and experiments.
- **Acceptance:** documents indexed.
- **Brief reference:** [§5.4](PROJECT_BRIEF.md#54-retrieval-and-rag).
- **Depends on:** Stage 4.

### Stage 6 — RAG Engineering (26 h, cumulative 124 h) — M2

- **Objective:** grounded, cited, access-controlled answers.
- **Deliverables:** RAG baseline; context builder; citations; token budgets; hybrid search, reranking and query rewriting; abstention; access control; extension of the Stage 3 routing and budget mechanisms to RAG workloads (retrieved context, context limits, embedding costs); RAG UI and source viewer; tests.
- **Acceptance:** M2 — RAG platform.
- **Brief reference:** [§5.4](PROJECT_BRIEF.md#54-retrieval-and-rag), [§5.11](PROJECT_BRIEF.md#511-model-selection-and-routing).
- **Depends on:** Stage 5.

### Stage 7 — Agents & MCP (34.5 h, cumulative 158.5 h)

- **Objective:** bounded agentic research and a verified MCP integration.
- **Deliverables:** native tools, loop, state and limits; LangChain/LangGraph; research agent and trace; checkpoints and human-in-the-loop; model selection for individual agent tasks; bounded model escalation; multi-model agent orchestration; MCP client/server; multi-agent comparison setup; UI and tests.
- **Acceptance:** bounded single-agent research workflow with traces, per-task model decisions and bounded escalation recorded and accounted; at least one verified restricted MCP integration; single-agent vs multi-agent comparison set up on equivalent research tasks with documented criteria.
- **Scope note:** single-agent workflow and the comparative experiment are P0; additional production multi-agent capabilities are P1 and added only where evidence justifies them; a distributed multi-agent platform is out of scope (see [Project Brief §5.5](PROJECT_BRIEF.md#55-agent-research)). Multi-model orchestration uses different models for tasks of the bounded workflow; it does not make additional multi-agent architectures mandatory ([§5.11](PROJECT_BRIEF.md#511-model-selection-and-routing)).
- **Brief reference:** [§5.5](PROJECT_BRIEF.md#55-agent-research), [§5.6](PROJECT_BRIEF.md#56-mcp), [§5.11](PROJECT_BRIEF.md#511-model-selection-and-routing).
- **Depends on:** Stage 6.

### Stage 8 — Evaluations & Observability (26 h, cumulative 184.5 h) — M3

- **Objective:** reproducible, measured quality comparisons with real observability.
- **Deliverables:** dataset and runner; retrieval, answer and citation metrics; LLM judge; Ragas; provider and model comparisons (OpenAI vs Anthropic) and agent comparisons; cross-model evaluation; comparative routing experiments (rule-based vs LLM-based vs evaluation-driven routing); cost–quality optimization; Langfuse/OpenTelemetry; dashboard and regression.
- **Acceptance:** M3 — agents and evaluations, including measured single-agent vs multi-agent results (quality, task success, latency, tokens, estimated cost, reliability, orchestration complexity) and measured routing-strategy comparisons on the same criteria; a negative result is valid evidence.
- **Brief reference:** [§5.7](PROJECT_BRIEF.md#57-evaluations), [§5.10](PROJECT_BRIEF.md#510-usage-and-observability), [§5.11](PROJECT_BRIEF.md#511-model-selection-and-routing).
- **Depends on:** Stage 7.

### Stage 9 — Security & Reliability (16 h, cumulative 200.5 h)

- **Objective:** a reviewed and tested security posture with documented residual risks.
- **Deliverables:** threat model review; web/API/LLM audit; auth, upload, scans and quotas; injection, leakage, poisoning, tool and MCP tests; Security Lab and report.
- **Acceptance:** security report with negative test results and residual risks.
- **Brief reference:** [§10](PROJECT_BRIEF.md#10-security-requirements-high-level).
- **Depends on:** Stage 8.

### Stage 10 — Deployment & Portfolio (14 h, cumulative 214.5 h) — M4

- **Objective:** a safely deployed system and portfolio release.
- **Deliverables:** Docker; managed database, storage, API, worker and web; CI/CD; isolated demo; health checks and monitoring; IAM/S3 practice; polish; portfolio-ready README and screenshots.
- **Acceptance:** M4 — portfolio release.
- **Brief reference:** [§8](PROJECT_BRIEF.md#8-public-portfolio-and-demo-requirements).
- **Depends on:** Stage 9.

### Stage 11 — AI Coding Automation Benchmark (14 h, cumulative 228.5 h)

- **Objective:** a measured comparison of baseline and optimized Claude Code workflows.
- **Deliverables:** final comparable baseline and optimized experiments; Claude Code model selection and task allocation experiments; quality gates; report.
- **Acceptance:** Track B completion.
- **Brief reference:** [§2](PROJECT_BRIEF.md#2-engineering-tracks).
- **Depends on:** Stage 10 and Track B evidence accumulated since Stage 0.

### Stage 12 — AI System Design & Interviews (15 h, cumulative 243.5 h) — M5

- **Objective:** independent, defensible understanding of the whole system.
- **Deliverables:** ML fundamentals; RAG, agent and security design; model routing architecture; scale, reliability and cost; trade-offs; interview simulation and English presentation.
- **Acceptance:** M5 — completion (see [completion criteria](PROJECT_BRIEF.md#14-success-and-completion-criteria)).
- **Depends on:** Stage 11.

## 8. Cross-cutting tracks and concerns

| Concern | Start | Integration across stages |
|---|---|---|
| **Track A** — AI & LLM Systems | Stage 1 | Stages 3–8 build the AI capabilities; Stages 9–10 harden and deploy them; Stage 12 consolidates design understanding |
| **Model selection and routing** | Stage 3 | Gateway contract, OpenAI and Anthropic adapters, registry, manual selection, rule-based and baseline budget-aware routing, mandatory policy enforcement, atomic budget reservation and accounting in Stage 3; RAG-specific extension of routing and budgets in Stage 6; agent task selection, bounded escalation and multi-model orchestration in Stage 7; comparative routing experiments and cross-model evaluation in Stage 8; Claude Code model experiments in Stage 11; consolidation in Stage 12 |
| **Track B** — AI Coding Automation | Stage 0 | Baseline `CLAUDE.md` in Stage 0; measured task data recorded throughout; rules, skills, hooks, subagents, MCP and headless/CI review added incrementally when justified; final benchmark in Stage 11 |
| **Security** | Stage 0 | Initial threat model in Stage 0; updated whenever trust boundaries change (auth, uploads, LLM, retrieval, agents, MCP, deployment); consolidated review in Stage 9 |
| **Evaluations** | Early | Instrumentation from the first LLM features; retrieval experiments from Stage 5; full evaluation stage in Stage 8 |
| **Documentation** | Stage 0 | Status and affected documents updated in every block; ADRs created just in time |

## 9. Block execution protocol

Every block follows this sequence (Specify → Design: steps 1–3; Delegate: 4; Verify: 5; Learn: 6; Ship: 7–8):

1. Explain what, why and which competency the block develops.
2. Record an architecture decision if one is needed. At closure, the architecture knowledge check applies to material decisions ([Engineering Standards §8](ENGINEERING_STANDARDS.md#8-definition-of-done-and-git-workflow), item 5):
   - the record states problem, decision, rationale, guarantees, limitations, alternatives and trade-offs, verification and implementation references, proportionately;
   - closure checks K1–K4 run as part of it: impact sweep, late decisions, forward references, bookkeeping.
3. Issue a precise Claude Code task with scope, constraints, acceptance criteria, required checks and a required report.
4. Implement.
5. Inspect actual diffs and test results where needed. The acceptance states whether it rests on inspection of the committed source or on the implementation report.
6. Run a short, non-blocking knowledge check focused on the relevant unfamiliar technologies and engineering decisions (see [Learning Roadmap](LEARNING_ROADMAP.md#8-knowledge-verification)). Familiar technologies are handled efficiently, without unnecessary basic explanations.
7. Update documentation and [Project Status](PROJECT_STATUS.md), including actual effort and blockers.
8. Make a focused commit and push after checks pass.

**Git workflow:** every completed and verified block gets its own focused commit and push. Stage-level checkpoints (for example Block 0.5 for Stage 0) are final integrated checkpoints, not the first commit of the stage's work.

Rules: never claim checks passed based on assumptions; no unrelated changes; no oversized implementation prompts; reopen approved decisions only for concrete reasons.
