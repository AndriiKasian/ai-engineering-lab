# AI Engineering Lab

An AI Knowledge & Research Assistant built as an applied AI engineering portfolio project: grounded question answering over private engineering documents with verifiable citations, bounded agentic research, measured evaluations and AI security by design.

> **Status:** Stage 0 — Documentation & Governance is complete. Stage 1 — Application Foundation is in progress: the backend foundation in `apps/api` (FastAPI application factory, typed and validated settings, an unauthenticated `GET /health` availability endpoint and tests) is implemented and verified. No business features, database, authentication or frontend exist yet; the capabilities below are planned. Current progress: [Project Status](docs/PROJECT_STATUS.md).

## Planned capabilities

- **Workspace** — chat over document collections in LLM-only and RAG modes, with streamed answers, validated citations and a source inspector.
- **Documents** — secure upload (PDF, Markdown, TXT), versioning, durable ingestion and indexing.
- **Agent Research** — bounded, read-only research runs with an observable tool trace; a single-agent workflow compared against a multi-agent variant.
- **Evaluations** — reproducible retrieval, answer, citation and groundedness measurements, provider comparisons and security experiments.
- **Access** — an authenticated private workspace and an isolated, bounded public demo on sanitized or synthetic data.

## Engineering tracks

| Track | Focus |
|---|---|
| **A — AI & LLM Systems Engineering** | LLM integration, embeddings, hybrid retrieval, RAG, agents, MCP, evaluations, security and deployment |
| **B — AI Coding Automation & Agentic Engineering** | Measured Claude Code automation: a minimal baseline first, then incremental, evidence-based optimizations |

## Planned architecture and stack

- **Architecture:** domain-oriented modular monolith; separate API and worker processes from one Python codebase; generated OpenAPI → TypeScript contracts; SSE streaming.
- **Frontend:** React, TypeScript, Vite, Tailwind, shadcn/ui, TanStack Query.
- **Backend:** Python, FastAPI, Pydantic, SQLAlchemy, Alembic.
- **Data:** PostgreSQL with pgvector and full-text search; object storage for original files.
- **AI:** provider-isolating LLM Gateway with native OpenAI and Anthropic SDKs first; LangChain/LangGraph after the native baseline; MCP.
- **Tooling:** `corepack pnpm` for JavaScript, `uv` for Python, Docker Compose locally, GitHub Actions for CI.

Details and decision status: [Architecture](docs/ARCHITECTURE.md) · [Tech Stack](docs/TECH_STACK.md) · [ADRs](docs/adr/README.md).

## Documentation

| Document | Purpose |
|---|---|
| [Project Brief](docs/PROJECT_BRIEF.md) | Requirements, scope and completion criteria |
| [Project Status](docs/PROJECT_STATUS.md) | Verified progress and next steps |
| [Implementation Roadmap](docs/IMPLEMENTATION_ROADMAP.md) | Stages, milestones and effort planning |
| [Learning Roadmap](docs/LEARNING_ROADMAP.md) | Learning objectives and depth |
| [Architecture](docs/ARCHITECTURE.md) · [ADRs](docs/adr/README.md) | System design and decision records |
| [Tech Stack](docs/TECH_STACK.md) | Technologies, rationale and status |
| [Engineering Standards](docs/ENGINEERING_STANDARDS.md) | Coding, testing, quality gates, Definition of Done |
| [Security](docs/SECURITY.md) | Threat model and planned controls |
| [Benchmarks](docs/benchmarks/README.md) | Track B baseline and benchmark protocol |

## Development approach

- Incremental delivery in small, reviewed blocks, each ending with actual verification and a focused commit.
- Baselines first; optimizations are kept only when measurements justify them.
- Deterministic quality gates, architecture-boundary checks and negative security tests.
- Honest reporting: no fabricated metrics, benchmark results or implementation claims.
- AI-assisted development with the developer accountable for decisions and verification.

## License

[MIT](LICENSE)
