# ADR-0002: PostgreSQL as the primary data platform

| Field | Value |
|---|---|
| Decision status | Accepted |
| Document status | Approved (Stage 0, Block 0.3) |
| Date | 2026-12-02 |
| Related | [Architecture §7](../ARCHITECTURE.md#7-data-and-persistence-architecture) · [Architecture §8](../ARCHITECTURE.md#8-background-processing) · [Tech Stack §4](../TECH_STACK.md#4-database-and-storage) |

## Context

The system needs relational data with strict ownership, vector similarity search, lexical search for hybrid retrieval, durable background jobs, usage and evaluation results, and audit records. Authorization must be enforced inside retrieval queries. Original files need durable storage outside the database. The project favors operational simplicity and is operated by one developer.

## Decision

Use **PostgreSQL** as the single primary data platform:

- relational system of record for all domain entities, usage, evaluation results and audit events;
- **pgvector** for embeddings (exact cosine baseline, then HNSW comparison);
- **PostgreSQL full-text search** for lexical retrieval and hybrid fusion;
- **durable PostgreSQL-backed jobs** with atomic claiming, leases, fencing, bounded retries and at-least-once semantics.

Original files are stored in **object storage** (local adapter in development, managed storage in deployment).

## Alternatives considered

| Alternative | Why not chosen |
|---|---|
| Dedicated vector database alongside PostgreSQL | A second store to operate and keep consistent; authorization filters would have to be duplicated across stores |
| External search engine for lexical retrieval | Additional infrastructure; PostgreSQL full-text search is sufficient to start and is measured before any change |
| External queue framework (for example Celery with a broker), optionally with a transactional outbox | Viable: an outbox can make enqueueing consistent with state changes. Not chosen because it adds a broker and an outbox relay to operate; PostgreSQL-backed jobs give atomic enqueueing directly with less infrastructure |
| Storing original files in the database | Database bloat and backup cost; object storage is the natural fit |

## Rationale and trade-offs

- Keeping vectors, text search and relational data together lets authorization scope (owner, collection, active version, deletion state) be applied inside a single query.
- Writing a state change and its job in one transaction removes a class of lost-job and phantom-job failures without an additional outbox relay. The choice is driven by simpler atomic enqueueing and operational simplicity, not by an inability of alternatives to achieve consistency.
- Trade-offs: PostgreSQL vector search may need tuning as data grows, and filtered approximate search must be verified for both security and performance (deferred to Stage 5). Full-text search alone does not guarantee exact identifier matching; that mechanism is deferred to Stage 5. A PostgreSQL job queue requires careful claiming, lease and fencing design (deferred to Stage 4).

## Consequences

- Managed deployment requires a PostgreSQL offering with pgvector support, verified in Stage 10.
- Database and object storage cannot share a transaction; storage-first writes with orphan cleanup and logical deletion are required.
- Integration tests run against real PostgreSQL with pgvector.
- Follow-up ADRs: job claiming/lease/fencing mechanism (Stage 4), Knowledge search contract mechanism (Stage 5).

## Related documentation

[Architecture §7](../ARCHITECTURE.md#7-data-and-persistence-architecture) · [Architecture §8](../ARCHITECTURE.md#8-background-processing) · [Engineering Standards §3.8](../ENGINEERING_STANDARDS.md#38-background-jobs)
