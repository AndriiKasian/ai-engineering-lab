# ADR-0005: Asynchronous database access with SQLAlchemy 2 and psycopg 3

| Field | Value |
|---|---|
| Decision status | Accepted |
| Document status | Approved (Task 1.3.1 architecture and security review) |
| Date | 2026-12-03 |
| Related | [Architecture §4.6](../ARCHITECTURE.md#46-composition-and-dependency-injection) · [Architecture §4.7](../ARCHITECTURE.md#47-transaction-ownership) · [Architecture §13](../ARCHITECTURE.md#13-deferred-decisions) · [Engineering Standards §3.3–3.4](../ENGINEERING_STANDARDS.md#33-transactions-and-persistence) · [Engineering Standards §3.6](../ENGINEERING_STANDARDS.md#36-configuration-and-secrets) · [Security](../SECURITY.md) · [ADR-0001](0001-modular-monolith-api-worker.md) · [ADR-0002](0002-postgresql-primary-data-platform.md) · [Tech Stack §3](../TECH_STACK.md#3-backend) |

## Context

[Architecture §13](../ARCHITECTURE.md#13-deferred-decisions) deferred the choice between synchronous and asynchronous database access to a Stage 1 ADR. SQLAlchemy 2, psycopg 3 and Alembic are approved ([Tech Stack](../TECH_STACK.md)); psycopg 3 supports both modes.

Forces:

- The API is FastAPI with async endpoints (the existing `GET /health` handler is `async`). Planned features are I/O-bound and long-lived: SSE streaming of chat and research runs, cancellation, and calls to LLM, embedding, storage and identity providers, each with an explicit timeout ([Engineering Standards §3.4](../ENGINEERING_STANDARDS.md#34-async-io-timeouts-and-cancellation)).
- Each process has its own composition root; FastAPI dependency injection provides a request-scoped session at the HTTP edge ([Architecture §4.6](../ARCHITECTURE.md#46-composition-and-dependency-injection)).
- The application use case owns short, atomic transactions; no external network call is made while a transaction is open ([Architecture §4.7](../ARCHITECTURE.md#47-transaction-ownership)).
- The worker runs durable PostgreSQL-backed jobs with claiming, leases, heartbeats and fencing ([ADR-0002](0002-postgresql-primary-data-platform.md)); CPU-bound work such as parsing must not block an event loop.
- Migrations are owned centrally and run as a separate step, not inside the API or worker process. Runtime and migration database roles are separate ([Security](../SECURITY.md), T13).

### Compatibility with accepted decisions

| Accepted decision | Assessment |
|---|---|
| Modular monolith, separate API and worker processes ([ADR-0001](0001-modular-monolith-api-worker.md)) | Compatible: one engine per process, owned by that process's composition root |
| PostgreSQL with pgvector, full-text search and PostgreSQL-backed jobs ([ADR-0002](0002-postgresql-primary-data-platform.md)) | Compatible in principle; pgvector type registration and vector queries over the async psycopg driver are **pending verification** |
| Request-scoped session through FastAPI dependency injection ([Architecture §4.6](../ARCHITECTURE.md#46-composition-and-dependency-injection)) | Compatible: an async dependency yields one `AsyncSession` per request |
| Use case owns the transaction; repositories never commit; no external calls inside a transaction ([Architecture §4.7](../ARCHITECTURE.md#47-transaction-ownership)) | Compatible and unchanged; async makes the "no external call inside a transaction" rule more important, because an awaited call can otherwise hold a connection and transaction while other requests proceed |
| Native provider SDKs behind the LLM Gateway ([ADR-0003](0003-llm-gateway-native-sdks-first.md)) | Compatible: async provider clients fit the same event loop |
| Generated OpenAPI contracts ([ADR-0004](0004-generated-api-contracts.md)) | Unaffected |
| Event-loop rule: blocking or CPU-bound work in the worker or an explicit executor ([Engineering Standards §3.4](../ENGINEERING_STANDARDS.md#34-async-io-timeouts-and-cancellation)) | Compatible; async database access removes the database as a source of event-loop blocking |

No accepted decision conflicts with this decision.

## Decision

Use **SQLAlchemy 2 asynchronous access (`sqlalchemy.ext.asyncio`) with the psycopg 3 driver** (`postgresql+psycopg`) for runtime database access in the API and worker processes:

- **Engine ownership:** each process's composition root owns exactly one `AsyncEngine` and one `async_sessionmaker`; they are created for and used within that process's event loop and disposed when the process shuts down (for the API, in the application lifespan). Engines and sessions are never shared across processes or event loops.
- **Sessions:** an independent `AsyncSession` per request, job or unit of work; sessions are never shared between concurrent tasks.
- **Transactions:** explicit transaction boundaries owned by the application use case (`async with session.begin()` or equivalent), as in [Architecture §4.7](../ARCHITECTURE.md#47-transaction-ownership); no long-running transactions, in particular none around LLM, embedding, storage or identity-provider calls.
- **Migrations:** Alembic runs separately from the application processes and may use a synchronous engine with the same psycopg 3 driver, with **separate migration credentials** (`AIEL_MIGRATION_DATABASE_URL`, introduced in Task 1.3.4). There is no silent fallback from migration to runtime credentials; the runtime role does not receive migration privileges.
- **Configuration:** the runtime connection is a single secret setting, `AIEL_DATABASE_URL`, with the exact scheme `postgresql+psycopg://`; other schemes are rejected, not rewritten. The setting is optional in the shared settings model; a process that uses the database requires it at its own composition root once database infrastructure exists, rather than by environment alone.

## Alternatives considered

| Alternative | Why not chosen |
|---|---|
| Synchronous SQLAlchemy with psycopg 3 everywhere; sync endpoints run in FastAPI's thread pool | Simplest ORM usage (lazy loading works) and mature tooling. Not chosen because streaming and cancellation-heavy endpoints are async by nature: each database call from async code would need a thread hand-off, and the thread pool bounds concurrency of database-using requests |
| Asynchronous SQLAlchemy with asyncpg | Mature and fast, but asyncpg is not an approved technology; psycopg 3 is approved, supports both modes and lets Alembic use the same driver and URL format synchronously |
| Mixed: async API, synchronous worker | Two access styles for the same repositories and unit-of-work helpers would duplicate infrastructure code across modules shared by both processes |
| psycopg 3 without an ORM (raw async SQL) | Loses SQLAlchemy's mapping, query construction and Alembic integration, which are approved; raw parameterized SQL remains allowed where justified (vector and full-text queries) |

## Rationale and trade-offs

- **Expected** benefits (not yet measured): one concurrency model across HTTP handling, SSE streaming, provider calls and database access; no thread-pool hand-offs for database I/O; cancellation can propagate through awaited database calls.
- Trade-offs:
  - Lazy loading of relationships is not available implicitly in async sessions; loading must be explicit (eager loading options or explicit queries). This also makes queries more visible.
  - Async engines and connections are bound to the event loop that uses them: tests with function-scoped event loops need per-test engines or a pool that does not keep connections across loops; the API disposes its engine in the lifespan.
  - SQLAlchemy's asyncio support requires its `asyncio` extra (greenlet), to be confirmed at installation.
  - Cancellation of an awaited database call must leave the session in a defined state; session cleanup must run on cancellation.
  - Two engine styles exist in the repository (async runtime, sync migrations); they share the dialect, driver and URL format but not the credentials.

## Consequences

- Block 1.3 installs SQLAlchemy (with the asyncio extra), psycopg 3 and Alembic, and adds the engine and session factory to the shared database infrastructure ([Architecture §4.1](../ARCHITECTURE.md#41-modular-monolith-approved)), with integration tests against real PostgreSQL.
- Connection, pool and statement timeouts are set explicitly when the engine is introduced.
- **Pending verification** (not established by this ADR):
  - pgvector type registration and vector queries over the async psycopg driver;
  - SQLAlchemy's parsing of the validated `AIEL_DATABASE_URL` and actual dialect compatibility (Task 1.3.3); the settings validate the URL shape only;
  - sanitization of engine-creation, URL-parsing and connection errors, which can quote the URL;
  - enforcement of separate runtime and migration roles and privileges in the database.
- Settings diagnostics are secret-safe as of Task 1.3.1 ([Engineering Standards §3.6](../ENGINEERING_STANDARDS.md#36-configuration-and-secrets)); database errors must meet the same standard when the engine is introduced.

## Related documentation

[Architecture](../ARCHITECTURE.md) · [Engineering Standards](../ENGINEERING_STANDARDS.md) · [Security](../SECURITY.md) · [Tech Stack](../TECH_STACK.md) · [Project Status](../PROJECT_STATUS.md)
