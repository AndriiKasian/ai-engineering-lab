# ADR-0004: Generated OpenAPI-to-TypeScript contracts with CI drift enforcement

| Field | Value |
|---|---|
| Decision status | Accepted |
| Document status | Approved (Stage 0, Block 0.3) |
| Date | 2026-12-02 |
| Related | [Architecture §5.4](../ARCHITECTURE.md#54-api-contract-integration) · [Architecture §6](../ARCHITECTURE.md#6-api-and-streaming-architecture) · [Tech Stack §2](../TECH_STACK.md#2-frontend) |

## Context

The React frontend and FastAPI backend live in one monorepo and evolve together. Hand-written client types drift from the backend silently, and SSE events need typed contracts as well. The Project Brief requires a FastAPI/Pydantic → OpenAPI → generated TypeScript flow with CI drift checks.

## Decision

- The backend's Pydantic models and FastAPI routes are the **source of truth**; the OpenAPI document is generated from them.
- `openapi-typescript` generates types into `packages/api-contract`; `openapi-fetch` provides the typed client used by the frontend's `shared/api` layer.
- Generated artifacts are **committed to Git**; CI regenerates them and **fails on any difference**.
- SSE event types have published, typed schemas as part of the contract.

## Alternatives considered

| Alternative | Why not chosen |
|---|---|
| Hand-written TypeScript types and client | Silent drift; duplicated effort |
| Generate at build time without committing artifacts | Contract changes become invisible in review; drift detection weaker |
| Schema-first (hand-written OpenAPI, generate both sides) | Extra layer for a Python-first backend; Pydantic models already define the schema |
| GraphQL | Not part of the approved stack; adds a schema and query layer and a different caching model without a need shown by the product |
| tRPC | Not part of the approved stack; requires a TypeScript backend, while the backend is Python |

## Rationale and trade-offs

- Contract changes are visible in diffs and reviewed alongside backend changes.
- The frontend gets compile-time safety for requests and responses.
- Trade-offs: generated types and the typed client provide compile-time safety only — they do not validate response payloads at runtime — so runtime validation is added at untrusted boundaries where justified (notably SSE payloads); generator output can churn with tool upgrades.

## Consequences

- A repository script regenerates the contract; it runs locally and in CI ([Engineering Standards §7.1](../ENGINEERING_STANDARDS.md#71-enforcement-matrix)).
- Breaking API changes are visible as contract diffs and must follow the versioning rules ([Engineering Standards §4.1](../ENGINEERING_STANDARDS.md#41-conventions)).
- The SSE runtime validation mechanism is decided before Stage 3. *(Status, 2026-12-17: not decided before Stage 3. The server-side SSE event contract and protocol guarantees are defined in Block 3.8, and frontend runtime validation is implemented in Block 3.9; no validation library is selected yet. Transport and event set: [ADR-0009](0009-llm-execution-budget-reservation-and-streaming.md) D14.)*

## Related documentation

[Architecture §5.4](../ARCHITECTURE.md#54-api-contract-integration) · [Architecture §6.3](../ARCHITECTURE.md#63-sse-event-contracts-approved-event-set) · [Engineering Standards §4.4](../ENGINEERING_STANDARDS.md#44-contracts)
