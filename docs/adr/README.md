# Architecture Decision Records

| Field | Value |
|---|---|
| Purpose | Index, conventions and template for Architecture Decision Records (ADRs) |
| Status | Approved (Stage 0, Block 0.3) |
| Version | 1.6 |
| Last updated | 2026-12-24 |
| Related | [Architecture](../ARCHITECTURE.md) · [Tech Stack](../TECH_STACK.md) · [Engineering Standards](../ENGINEERING_STANDARDS.md) · [Security](../SECURITY.md) |

ADRs record **why** a significant architectural decision was made, which alternatives were considered and what consequences follow. The current design itself is described in [Architecture](../ARCHITECTURE.md); ADRs do not duplicate it.

## Conventions

- **When to write one:** for decisions that are costly to reverse, cross module or process boundaries, or resolve a deferred item in [Architecture §13](../ARCHITECTURE.md#13-deferred-decisions). Not for individual libraries, coding conventions or routine implementation details.
- **Just in time:** an ADR is written when the decision is made, not in advance.
- **Numbering:** `NNNN-short-title.md`, sequential, never reused.
- **Immutability:** the semantics of an accepted decision are immutable. Non-semantic corrections (typos, broken links, formatting) are permitted. A material change to the decision requires a new ADR that supersedes the old one; the old ADR's status is updated to point to it.
- **Two statuses:** *Decision status* records the decision (`Proposed`, `Accepted`, `Superseded by ADR-NNNN`, `Superseded in part by ADR-NNNN`, `Rejected`); *superseded in part* names the replaced statements, which are annotated in place, and the rest of the ADR stays in force; *Document status* records review of the ADR text itself.
- **Evidence:** ADRs cite only real evidence. Expected benefits are labeled as expectations, not results.

## Index

| ID | Title | Decision status | Document status |
|---|---|---|---|
| [ADR-0001](0001-modular-monolith-api-worker.md) | Domain-oriented modular monolith with separate API and worker processes | Accepted | Approved |
| [ADR-0002](0002-postgresql-primary-data-platform.md) | PostgreSQL as the primary data platform | Accepted | Approved |
| [ADR-0003](0003-llm-gateway-native-sdks-first.md) | Provider-independent LLM Gateway with native SDKs before orchestration frameworks | Accepted; superseded in part by ADR-0009 D1/D8 | Approved |
| [ADR-0004](0004-generated-api-contracts.md) | Generated OpenAPI-to-TypeScript contracts with CI drift enforcement | Accepted | Approved |
| [ADR-0005](0005-async-database-access.md) | Asynchronous database access with SQLAlchemy 2 and psycopg 3 | Accepted | Approved |
| [ADR-0006](0006-model-registry-and-routing.md) | Project-owned Model Registry and Model Router in front of the LLM Gateway | Accepted; superseded in part by ADR-0009 D1/D8 | Approved |
| [ADR-0007](0007-database-roles-schemas-and-privilege-ownership.md) | Database roles, application schemas and privilege ownership | Accepted | Approved |
| [ADR-0008](0008-auth0-managed-identity-provider.md) | Auth0 as the managed identity provider, with application-owned authorization | Accepted | Approved |
| [ADR-0009](0009-llm-execution-budget-reservation-and-streaming.md) | LLM execution, budget reservation and streaming runs | Accepted | Accepted at Block 3.1 closure (2026-12-15) |
| [ADR-0010](0010-document-ingestion-and-durable-jobs.md) | Document ingestion, durable jobs and local object storage | Accepted (design; implementation Stage 4) | Pending Architect review (Block 4.1) |

The decisions in ADR-0001 to ADR-0004 were approved in the Project Brief and accepted in [Architecture](../ARCHITECTURE.md) v1.0; the ADRs record their rationale. ADR-0005 resolves the Stage 1 sync vs async database access decision (accepted in Task 1.3.1); its pending-verification items resolved by Task 1.3.3 are recorded in [Project Status](../PROJECT_STATUS.md#task-133--sqlalchemy-engine-connection-pool--async-sessions) without changing the decision. ADR-0006 separates model selection policy from provider execution for the Automatic Model Routing scope; it was accepted with clarifications (mandatory policy enforcement, budget reservation, LLM-based classifier, fallback and escalation, provider data handling) on 2026-12-05. ADR-0007 records the local database roles, application schemas, default privilege policy, privilege ownership and local credential provisioning implemented in Task 1.3.5. It implements ADR-0005's role separation without changing ADR-0005; decision and text were approved at the final acceptance of Task 1.3.5 (2026-12-07). ADR-0008 resolves the Stage 2 identity-provider and token-transport decision: Auth0 (Supabase Auth rejected), RFC 9068 bearer access tokens validated by the API, in-memory browser tokens, application-owned authorization, demo principal and insert-only security audit; accepted at the Task 2.1.2 architecture review (2026-12-09). ADR-0009 records the Stage 3 LLM execution design: execution grants binding each provider attempt to its model, parameters and reservation; the Identity-owned budget ledger and reservation lifecycle; retry and timeout policy; run lifecycle, SSE, cancellation and recovery; dated provider evidence (Block 3.1; accepted 2026-12-15).

## Decision index

[Decision Index](DECISION_INDEX.md) lists the material architectural decisions, technology choices and engineering patterns, each with its authoritative record, the documents that depend on it, its implementing block and its primary evidence. It holds pointers only; rationale, guarantees and limitations stay in the ADRs and canonical documents.

## Expected future ADRs

Created when the corresponding decision is made (see [Architecture §13](../ARCHITECTURE.md#13-deferred-decisions)), for example:

- ~~Job claiming, lease and fencing mechanism (Stage 4).~~ Written: [ADR-0010](0010-document-ingestion-and-durable-jobs.md).
- Knowledge search contract mechanism (Stage 5).
- Ownership of the reusable citation/evidence-validation contract (Stage 6).
- MCP minimum scenario and server credential model (Stage 7).
- Hosting and deployment topology (Stage 10).

## Template

```markdown
# ADR-NNNN: <Title>

| Field | Value |
|---|---|
| Decision status | Proposed / Accepted / Superseded by ADR-NNNN / Rejected |
| Document status | Draft — pending review / Approved |
| Date | YYYY-MM-DD |
| Related | Links to canonical documents and other ADRs |

## Context

The problem, forces and constraints. Reference requirements rather than repeating them.

## Decision

The decision, stated in one or two short paragraphs.

## Alternatives considered

| Alternative | Why not chosen |
|---|---|

## Rationale and trade-offs

Why this option fits; what is given up.

## Consequences

Positive, negative and follow-up obligations (tests, checks, future ADRs).

## Related documentation

Links.
```
