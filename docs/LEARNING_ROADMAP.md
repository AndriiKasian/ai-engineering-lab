# AI Engineering Lab — Learning Roadmap

| Field | Value |
|---|---|
| Purpose | Canonical, project-specific source for learning objectives, required depth, stage mapping and knowledge verification, and (§10) the current learning checkpoint |
| Status | Approved (Stage 0, Block 0.1); model selection and routing competencies approved 2026-12-05; learning strategy and design emphases approved 2026-12-14 |
| Version | 1.5 |
| Last updated | 2026-12-23 |
| Baseline | Approved Learning Roadmap v1.1 (2026-12-01) and Project Brief v2.0 §11 (2026-12-01); Automatic Model Routing scope ([Project Brief §5.11](PROJECT_BRIEF.md#511-model-selection-and-routing)) |
| Related | [Project Brief](PROJECT_BRIEF.md) · [Implementation Roadmap](IMPLEMENTATION_ROADMAP.md) · [Project Status](PROJECT_STATUS.md) |

## 1. Depth convention

| Level | Name | Definition |
|---|---|---|
| **B** | Awareness | Explain concepts and their limitations. |
| **P** | Practical | Implement, test and debug with documentation and AI assistance. |
| **D** | Design | Independently justify design, trade-offs and failure modes, and verify results. D does not require memorizing APIs or framework internals. |

| Priority | Meaning |
|---|---|
| **P0** | Core readiness |
| **P1** | Important extension |
| **Cross-cutting** | Applies across all stages |

All security controls appropriate to actual risks are mandatory, regardless of feature priority.

## 2. Practical implementation vs independent understanding

- **P** depth is achieved by building, testing and debugging working features, with documentation and AI assistance.
- **D** depth requires explaining and defending decisions, trade-offs and failure modes **without** AI assistance, and verifying results independently.
- AI-generated output is not proof of correctness or of understanding.
- Depth targets are goals, not proof of mastery. The portfolio alone does not establish senior-level AI experience.

## 3. Competencies and required depth

Component depths come from Learning Roadmap v1.1. Where Project Brief v2.0 assigns a higher area-level target, the higher target applies; no objective is downgraded.

| Area | Priority | Competencies and depth | Area target | Evidence |
|---|---|---|---|---|
| Backend | P0 | Python syntax, collections, typing, OOP/dataclasses, modules (P); async behavior, API design, error handling (D); FastAPI, Pydantic, SQL, PostgreSQL, SQLAlchemy, Alembic, pytest, uv/Ruff/type checks, OpenAPI → generated TypeScript (P) | P, with D for async and API design | Tested API and migrations; explain transactions and async behavior |
| LLM | P0 | Model fundamentals (B); OpenAI/Anthropic APIs, streaming (P); structured outputs, tool calling, model selection, token/cost limits (D) | D (LLM integration, cost) | Validated responses, error handling and provider comparison |
| Model selection & routing | P0 (approved 2026-12-05) | LLM model selection & capabilities, model routing & escalation strategies, token accounting & cost engineering (D); cross-model quality evaluation, multi-model agent orchestration, Claude Code model optimization (P); advanced adaptive routing (P1, only with demonstrated benefit) | D (selection, routing, cost) | Model registry and policy-bounded router with complete call accounting; measured comparison of routing strategies and models (quality, task success, latency, tokens, cost, reliability); bounded escalation and multi-model agent traces; Track B model-allocation results |
| Prompt & context | P0 | Prompt design and versioning, context assembly, context limits (D) | D | Reproducible prompt experiments |
| Embeddings & vector search | P0 | Vector representation, cosine similarity (B); embedding models, pgvector, indexing (P); semantic search, model selection, quality/cost trade-offs (D) | D (embeddings, retrieval) | Index/query pipeline; measured retrieval quality |
| RAG | P0 | Parsing, chunking, metadata, citations, reranking (P); hybrid search, retrieval optimization, grounded generation (D) | D | Answers with verified citations; comparison of retrieval strategies |
| Agents | P0 | Workflows vs agents, state, reliability, tool permissions (D); LangChain, LangGraph, ReAct, planning, checkpoints, human approval (P); multi-agent workflow and single-agent vs multi-agent comparative experiment (P); agent architecture and design (D) | D | Bounded multi-step workflow with traces and recovery; documented comparative experiment |
| MCP | P0 minimum; P1 extended | Client/server, tools, permissions, trust boundaries (P) | P | Restricted integration and tests |
| Evaluations | P0 | Datasets, regression tests, LLM-as-judge (P); retrieval metrics, correctness, groundedness/faithfulness (D) | D | Labeled dataset, baseline, comparative results and limitations |
| Production | P0/P1 | Retries, timeouts, fallbacks, caching, rate limits, logs/traces, latency and cost (P/D); observability (P); Docker, CI/CD, deployment (P); cloud, AWS IAM/S3 (P) and Bedrock where justified (B/P) | P/D (D for cost) | Public safe demo, monitoring, failure tests |
| Application & AI Security | Cross-cutting | Authentication/authorization, API/input validation, OWASP Web/API/LLM, threat modeling, prompt injection, RAG access control, poisoning, leakage, agent/MCP permissions, secret/dependency scans, security evaluations (P/D) | D | Negative tests, documented residual risks, least privilege |
| AI Coding Automation (Track B) | Cross-cutting | `CLAUDE.md`, context engineering, skills, hooks, subagents, MCP, headless execution, review and quality gates (P/D) | D | Comparison of tokens/cost, quality and human interventions; reproducible workflow |
| Architecture | Cross-cutting | Architecture styles, module boundaries, dependency rules, domain modeling, ADR/RFC, governance, scalability, AI system design, trade-offs (D/P) | D (software and AI system design) | Explain decisions without AI assistance; enforced boundaries |
| ML fundamentals | P1 | Supervised/unsupervised learning, neural networks, NLP, transformers/attention, training vs inference, fine-tuning, LoRA/QLoRA, quantization (B) | B | Explain relevance and limitations |

Multi-agent scope: the single-agent workflow and one comparative single-agent vs multi-agent experiment are P0; additional production multi-agent capabilities are P1 (see [Project Brief §5.5](PROJECT_BRIEF.md#55-agent-research)).

Model selection and routing: the area deepens the existing LLM competencies "model selection" and "token/cost limits" (D) into routing, escalation and cost engineering; it does not duplicate them. Multi-model agent orchestration preserves the single-agent-first policy. Effort is estimated once, in the [Implementation Roadmap §1.1](IMPLEMENTATION_ROADMAP.md#11-revision-2026-12-05-automatic-model-routing) (approved 2026-12-05), where learning and implementation hours are listed separately and not double-counted. Moving the Anthropic adapter and baseline budget-aware routing into Stage 3 changes where they are learned, not the competency depth or total learning hours.

## 4. Learning boundaries: ML fundamentals and model training

- ML fundamentals are learned at **B** depth only.
- Sequencing: tokenization in Stage 3, embeddings in Stage 5, evaluation in Stage 8, consolidation in Stage 12.
- **Out of scope:** model training, deep mathematics, GPU/CUDA work and standalone network penetration testing.

## 5. Learning strategy and pace

**Primary learning objective (2026-12-14):** independently design, explain, verify, troubleshoot and evolve reliable AI systems while delegating implementation to AI coding agents. The developer understands system behavior, architectural boundaries, critical implementation mechanisms and failure scenarios well enough to evaluate AI-generated solutions and make engineering decisions.

- **Priority:** architectural understanding, system design, autonomous AI systems, AI orchestration, reliability, security, evaluation and verification over memorizing library APIs or syntax. The B/P/D convention ([§1](#1-depth-convention)) and every depth target in [§3](#3-competencies-and-required-depth) are unchanged; nothing is downgraded.
- **Practical proficiency (P)** stays required for the implementation stack: Python, FastAPI, PostgreSQL, SQLAlchemy, LangGraph, MCP, Docker, CI/CD and deployment.
- **Explanations:** concise and practical, using the project's own code; unfamiliar technologies through purpose, operating principles, architectural role, examples, limitations and critical failure scenarios; JavaScript, TypeScript, React, Angular and Node.js analogies where helpful.
- **Checkpoints** are concise and non-blocking; there are no mandatory examinations. D depth still requires explaining and defending decisions without AI assistance ([§2](#2-practical-implementation-vs-independent-understanding)).

**Design emphases** — design-level focus areas mapped onto existing competencies and stages. They deepen the stage work; they are **not** authorization for new implementation scope, stages, modules or projects ([Implementation Roadmap §4](IMPLEMENTATION_ROADMAP.md#4-scope-change-and-reserve-usage-principles)). Autonomy stays bounded, observable, testable, secure and recoverable; LLM outputs are never assumed deterministic.

| Emphasis | Existing competency ([§3](#3-competencies-and-required-depth)) | Stages |
|---|---|---|
| AI System Architecture | Architecture (D) | All; consolidated in 12 |
| LLM Engineering | LLM (D) | 3 |
| Context Engineering | Prompt & context (D); AI Coding Automation | 3, 6, 7 |
| Model Routing and Decision Engineering | Model selection & routing (D) | 3, 7, 8 |
| Embeddings and Vector Search | Embeddings & vector search (D) | 5 |
| RAG Architecture | RAG (D) | 6 |
| Memory and State Management | Agents (state, checkpoints); Prompt & context — conversation context. Design depth only: no long-term memory feature is added without approval | 6, 7 |
| Autonomous AI Systems and Autonomous Workflow Execution | Agents (D) — bounded workflows, limits, human approval, recovery | 7, 9 |
| Agent Orchestration and Multi-Agent Collaboration | Agents (D); the single-agent workflow and one comparative experiment remain P0, further multi-agent capability P1 ([§3](#3-competencies-and-required-depth)) | 7, 8 |
| Agent Harness Engineering | Agents (tools, permissions, limits, traces); AI Coding Automation (Claude Code harness: context, hooks, subagents, quality gates) | 7, 9, 11 |
| AI Evaluations and Reliability | Evaluations (D); Production | 8, 9 |
| AI Security | Application & AI Security (D) | All; consolidated in 9 |
| Agentic Software Engineering | AI Coding Automation (Track B) | Track B; 11 |

The capacity updates ([Implementation Roadmap §2](IMPLEMENTATION_ROADMAP.md#2-capacity-and-delivery-approach)) do not change any depth target:

- Familiar technologies, boilerplate, configuration and routine implementation are accelerated and delegated to Claude Code.
- Understanding of unfamiliar technologies is not sacrificed for speed.
- Learning depth is prioritized in: Python, Backend Engineering, Embeddings, RAG, Agents, LangGraph, MCP, Evaluations, Model Selection & Routing, Application Security, AI Security and AI Architecture.

## 6. Stage mapping

Derived from the approved stage deliverables in the [Implementation Roadmap](IMPLEMENTATION_ROADMAP.md#7-stages).

| Stage | Primary competencies |
|---|---|
| −1 Repository Setup | Repository hygiene and secret protection (Security) |
| 0 Documentation & Governance | Architecture (ADRs, governance), threat modeling (Security), `CLAUDE.md` baseline (AI Coding Automation) |
| 1 Application Foundation | Backend (Python, FastAPI, Pydantic, SQLAlchemy, Alembic, pytest, uv), OpenAPI contracts, Docker, CI, module boundaries (Architecture) |
| 2 Identity & Access | Authentication/authorization, isolation, quotas (Security); API design (Backend) |
| 3 LLM Engineering | OpenAI and Anthropic APIs, streaming, structured outputs, token/cost limits (LLM); model selection & capabilities, rule-based and baseline budget-aware routing, policy enforcement before every invocation, budget reservation and reconciliation, token accounting & cost engineering (Model selection & routing); provider data-handling verification (Security); prompt design (Prompt & context); tokenization (ML fundamentals); design emphases: LLM engineering, context engineering, decision engineering ([§5](#5-learning-strategy-and-pace)) |
| 4 Document Ingestion | Parsing, chunking, metadata (RAG); durable jobs, transactions (Backend); secure upload (Security) |
| 5 Embeddings & Vector Search | Embeddings, pgvector, indexing, semantic/hybrid search (Embeddings & vector search); embeddings theory (ML fundamentals) |
| 6 RAG Engineering | Hybrid retrieval, reranking, grounded generation, citations (RAG); context assembly (Prompt & context); extending routing and budgets to RAG workloads — retrieved context, context limits, embedding costs (Model selection & routing); RAG access control (Security); design emphases: context engineering, memory and state ([§5](#5-learning-strategy-and-pace)) |
| 7 Agents & MCP | Workflows vs agents, LangChain, LangGraph, checkpoints, human approval, multi-agent comparison (Agents); per-task model selection, bounded escalation, multi-model agent orchestration (Model selection & routing); MCP client/server and trust boundaries (MCP); tool permissions (Security); design emphases: autonomous workflow execution, agent orchestration and multi-agent collaboration, agent harness, context, memory and decision engineering ([§5](#5-learning-strategy-and-pace)) |
| 8 Evaluations & Observability | Datasets, metrics, LLM-as-judge (Evaluations); logs/traces, latency and cost (Production); provider comparison across the existing OpenAI and Anthropic adapters (LLM); cross-model evaluation, LLM-based and evaluation-driven routing experiments, cost–quality optimization (Model selection & routing); evaluation theory (ML fundamentals); design emphases: AI evaluations and reliability, decision engineering, multi-agent collaboration evidence ([§5](#5-learning-strategy-and-pace)) |
| 9 Security & Reliability | OWASP Web/API/LLM, prompt injection, poisoning, leakage, scans, security evaluations (Security); reliability (Production); design emphases: bounded autonomy and agent harness safety ([§5](#5-learning-strategy-and-pace)) |
| 10 Deployment & Portfolio | Docker, CI/CD, deployment, monitoring, AWS IAM/S3 (Production) |
| 11 AI Coding Automation Benchmark | Skills, hooks, subagents, MCP, headless execution, quality gates, measured comparison (AI Coding Automation); Claude Code model optimization (Model selection & routing); design emphases: agentic software engineering, agent harness engineering ([§5](#5-learning-strategy-and-pace)) |
| 12 AI System Design & Interviews | Software and AI system design, scalability, reliability, cost, trade-offs (Architecture); model routing architecture consolidation (Model selection & routing); ML fundamentals consolidation |

Application & AI Security, AI Coding Automation and Architecture apply in every stage.

## 7. Practical learning outcomes

By completion, the following can be demonstrated:

- [ ] Explain LLM application architecture and model limitations.
- [ ] Read, debug and explain the Python backend and API contracts.
- [ ] Implement embeddings and vector search; evaluate retrieval.
- [ ] Design RAG; diagnose poor retrieval and unsupported answers.
- [ ] Explain agents vs workflows, LangGraph state and tool calling.
- [ ] Design and evaluate a bounded multi-agent workflow.
- [ ] Demonstrate at least one verified restricted MCP integration; practice both client and server in the extended scope.
- [ ] Measure quality through repeatable evaluations.
- [ ] Explain and test application and AI security boundaries.
- [ ] Explain reliability, observability, latency and costs.
- [ ] Select models by capability, context limit and cost; explain routing, escalation, retry and fallback, and why every paid invocation needs policy enforcement and a budget reservation regardless of how its model was chosen; measure and defend a routing strategy against alternatives by quality, task success, latency, tokens, cost and reliability.
- [ ] Demonstrate a deployed AI project safely.
- [ ] Explain cloud deployment, IAM permissions and object storage security.
- [ ] Design and enforce architectural module boundaries.
- [ ] Explain context engineering and measure AI coding automation effectiveness.
- [ ] Defend architecture and trade-offs independently.

## 8. Knowledge verification

- Every implementation block ends with a short, non-blocking knowledge check (see the [block execution protocol](IMPLEMENTATION_ROADMAP.md#9-block-execution-protocol)); it covers the block's design decisions, system behavior and failure scenarios, using the project's code.
- Critical code and its failure modes are explained independently.
- Occasional manual debugging tasks are performed without AI assistance.
- Stage 12 includes interview simulation and an English presentation of the system design.

## 9. Completion criteria

Learning objectives are complete when:

- Every competency in [§3](#3-competencies-and-required-depth) has its listed evidence produced by the project.
- Every outcome in [§7](#7-practical-learning-outcomes) is demonstrated.
- D-level areas can be explained and defended without AI assistance.
- Results and limitations are reported honestly, without claims of mastery beyond the evidence.

## 10. Learning progress checkpoint

Actual progress, kept apart from the curriculum in §§1–9, which it does not change. The Owner approves every change to it. A topic counts as covered only with evidence, so nothing else is listed as covered. [Project Status](PROJECT_STATUS.md) is reconciled at its own checkpoint. The session recovery handoff reads this table ([Engineering workflow §3](AI_ENGINEERING_WORKFLOW.md#3-recovery)).

| Field | Value |
|---|---|
| Recorded | 2026-12-20 (OPT-12); updated 2026-12-23 (AIEL-3.9-CLOSE), Owner-authorized |
| Stage | Stage 3 — LLM Engineering |
| Block | Block 3.9 — completed 2026-12-23 (Architect accepted Tasks 3.9.3 and 3.9.4; Owner authorized this update) |
| Covered | Admission and idempotency; PostgreSQL Advisory Locks; SSE fundamentals, with WebSocket and polling compared; SSE lifecycle and termination; run lifecycle and state transitions (Block 3.8). SSE parsing; the streaming lifecycle; idempotency of run creation; cancellation; status reconciliation (Block 3.9; the topics named in the closure tasks; no other Block 3.9 topic is claimed) |
| Next topic | Block 3.10 — Integrated Verification & M1 (next implementation block; no learning topic is scheduled here) |
| Depth | P (Practical) for every covered topic. Independent D-level (Depth) mastery is not claimed and was not assessed |
| Resume | Owner decides |
| Pace | One topic at a time |
