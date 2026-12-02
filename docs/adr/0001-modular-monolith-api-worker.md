# ADR-0001: Domain-oriented modular monolith with separate API and worker processes

| Field | Value |
|---|---|
| Decision status | Accepted |
| Document status | Approved (Stage 0, Block 0.3) |
| Date | 2026-12-02 |
| Related | [Architecture §4](../ARCHITECTURE.md#4-backend-architecture) · [Architecture §8](../ARCHITECTURE.md#8-background-processing) · [Project Brief §11](../PROJECT_BRIEF.md#11-approved-architectural-constraints-summary) |

## Context

The backend must support synchronous API requests with streaming, long-running and retryable ingestion work, bounded agent runs and evaluations. It is built and operated by one developer, must remain explainable for learning purposes, and must enforce strict data isolation. The Project Brief excludes microservices and Kubernetes and requires separate API and worker processes from one codebase.

## Decision

Build the backend as one Python codebase organized as a **domain-oriented modular monolith** — modules identity, knowledge, ingestion, retrieval, conversations, research and evaluations, plus shared infrastructure (database, LLM, storage, MCP, telemetry, jobs) — with pragmatic layering and enforced module boundaries.

Run it as **separate processes** from the same codebase: an API process and a worker process (and, in the P1 extended MCP scope, an MCP knowledge server process acting as a restricted API client). One shared backend codebase produces these as **independently deployable and scalable processes**, each with its own entry point and composition root; sharing code does not mean sharing a runtime.

## Alternatives considered

| Alternative | Why not chosen |
|---|---|
| Microservices | Operational overhead, distributed transactions and network failure modes without a scaling need; excluded by the Project Brief |
| Single process running jobs in-request or in background threads | Long ingestion and evaluation work would compete with request handling; crash recovery and retries would be weaker |
| Layer-first monolith (global `routers/`, `services/`, `models/`) | Weak ownership; encourages cross-module database access and cycles |
| Strict four-layer structure for every module | Boilerplate for trivial modules; rejected in favor of pragmatic layering |

## Rationale and trade-offs

- One deployable codebase keeps development, testing and deployment simple while module boundaries keep ownership explicit and allow later extraction if ever justified.
- Separate API and worker processes isolate long-running work from request latency and let the worker scale and restart independently.
- Trade-off: module boundaries are enforced by tooling and review, not by the network; a shared database makes accidental coupling easier, which is why table ownership and the Knowledge search contract are explicit.

## Consequences

- Automated boundary checks are required in CI (Import Linter is the candidate tool, confirmed in Stage 1).
- Cross-module access goes through public interfaces; each table has one owning module.
- Job handlers must assume at-least-once execution (see [ADR-0002](0002-postgresql-primary-data-platform.md)).
- The exact package layout and the form of module public interfaces are decided in Stage 1.

## Related documentation

[Architecture §2.2](../ARCHITECTURE.md#22-containers-processes-and-external-services) · [Architecture §4](../ARCHITECTURE.md#4-backend-architecture) · [Engineering Standards §3.2](../ENGINEERING_STANDARDS.md#32-modules-layers-and-routers)
