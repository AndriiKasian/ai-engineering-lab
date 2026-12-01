# AI Engineering Lab — Learning Roadmap

| Field | Value |
|---|---|
| Purpose | Canonical, project-specific source for learning objectives, required depth, stage mapping and knowledge verification |
| Status | Approved (Stage 0, Block 0.1) |
| Version | 1.0 |
| Last updated | 2026-12-02 |
| Baseline | Approved Learning Roadmap v1.1 (2026-12-01) and Project Brief v2.0 §11 (2026-12-01) |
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

## 4. Learning boundaries: ML fundamentals and model training

- ML fundamentals are learned at **B** depth only.
- Sequencing: tokenization in Stage 3, embeddings in Stage 5, evaluation in Stage 8, consolidation in Stage 12.
- **Out of scope:** model training, deep mathematics, GPU/CUDA work and standalone network penetration testing.

## 5. Learning pace under the capacity update

The approved capacity update (see [Implementation Roadmap §2](IMPLEMENTATION_ROADMAP.md#2-capacity-and-delivery-approach)) does not change any depth target:

- Familiar technologies, boilerplate, configuration and routine implementation are accelerated and delegated to Claude Code.
- Understanding of unfamiliar technologies is not sacrificed for speed.
- Learning depth is prioritized in: Python, Backend Engineering, Embeddings, RAG, Agents, LangGraph, MCP, Evaluations, Application Security, AI Security and AI Architecture.

## 6. Stage mapping

Derived from the approved stage deliverables in the [Implementation Roadmap](IMPLEMENTATION_ROADMAP.md#7-stages).

| Stage | Primary competencies |
|---|---|
| −1 Repository Setup | Repository hygiene and secret protection (Security) |
| 0 Documentation & Governance | Architecture (ADRs, governance), threat modeling (Security), `CLAUDE.md` baseline (AI Coding Automation) |
| 1 Application Foundation | Backend (Python, FastAPI, Pydantic, SQLAlchemy, Alembic, pytest, uv), OpenAPI contracts, Docker, CI, module boundaries (Architecture) |
| 2 Identity & Access | Authentication/authorization, isolation, quotas (Security); API design (Backend) |
| 3 LLM Engineering | LLM APIs, streaming, structured outputs, token/cost limits (LLM); prompt design (Prompt & context); tokenization (ML fundamentals) |
| 4 Document Ingestion | Parsing, chunking, metadata (RAG); durable jobs, transactions (Backend); secure upload (Security) |
| 5 Embeddings & Vector Search | Embeddings, pgvector, indexing, semantic/hybrid search (Embeddings & vector search); embeddings theory (ML fundamentals) |
| 6 RAG Engineering | Hybrid retrieval, reranking, grounded generation, citations (RAG); context assembly (Prompt & context); RAG access control (Security) |
| 7 Agents & MCP | Workflows vs agents, LangChain, LangGraph, checkpoints, human approval, multi-agent comparison (Agents); MCP client/server and trust boundaries (MCP); tool permissions (Security) |
| 8 Evaluations & Observability | Datasets, metrics, LLM-as-judge (Evaluations); logs/traces, latency and cost (Production); provider comparison (LLM); evaluation theory (ML fundamentals) |
| 9 Security & Reliability | OWASP Web/API/LLM, prompt injection, poisoning, leakage, scans, security evaluations (Security); reliability (Production) |
| 10 Deployment & Portfolio | Docker, CI/CD, deployment, monitoring, AWS IAM/S3 (Production) |
| 11 AI Coding Automation Benchmark | Skills, hooks, subagents, MCP, headless execution, quality gates, measured comparison (AI Coding Automation) |
| 12 AI System Design & Interviews | Software and AI system design, scalability, reliability, cost, trade-offs (Architecture); ML fundamentals consolidation |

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
- [ ] Demonstrate a deployed AI project safely.
- [ ] Explain cloud deployment, IAM permissions and object storage security.
- [ ] Design and enforce architectural module boundaries.
- [ ] Explain context engineering and measure AI coding automation effectiveness.
- [ ] Defend architecture and trade-offs independently.

## 8. Knowledge verification

- Every implementation block ends with a short knowledge check (see the [block execution protocol](IMPLEMENTATION_ROADMAP.md#9-block-execution-protocol)).
- Critical code and its failure modes are explained independently.
- Occasional manual debugging tasks are performed without AI assistance.
- Stage 12 includes interview simulation and an English presentation of the system design.

## 9. Completion criteria

Learning objectives are complete when:

- Every competency in [§3](#3-competencies-and-required-depth) has its listed evidence produced by the project.
- Every outcome in [§7](#7-practical-learning-outcomes) is demonstrated.
- D-level areas can be explained and defended without AI assistance.
- Results and limitations are reported honestly, without claims of mastery beyond the evidence.
