# Decision Index

| Field | Value |
|---|---|
| Purpose | Pointer-only index of material architectural decisions, technology choices and engineering patterns: where each is recorded, what depends on it, where it was built and what verifies it |
| Status | Approved structure (architecture documentation audit, 2026-12-17) |
| Version | 1.3 |
| Last updated | 2026-12-17 |
| Related | [ADR index](README.md) · [Architecture](../ARCHITECTURE.md) · [Engineering Standards](../ENGINEERING_STANDARDS.md) · [Security](../SECURITY.md) · [Project Status](../PROJECT_STATUS.md) |

## How to use and maintain it

- **Pointers only.** The index never states rationale, guarantees or limitations. Read the **Authoritative record**; it is the source of truth. If a row and its record disagree, the record wins and the row is corrected.
- **Dependents** are the documents that restate or rely on the decision. When a decision changes, every dependent is aligned or annotated in the same block (closure check K1, [Engineering Standards §8](../ENGINEERING_STANDARDS.md#8-definition-of-done-and-git-workflow)).
- **Inclusion:** decisions and patterns with architectural, operational, security or educational value:
  - consistency, concurrency, transactions, money, security boundaries, external side effects and module ownership;
  - technology choices that shape the architecture;
  - named engineering patterns worth explaining.
  Routine tooling versions, UI styling and private working practices are excluded.
- **Status:** `Implemented` (built and verified in the named block), `Partial`, `Accepted` (accepted design, not implemented yet; the target block is named), `Practice` (an applied rule with no single artifact).
- New rows are added at block closure for each new material decision. IDs are never reused.

## Index

### Governance and quality

| ID | Decision or pattern | Status | Authoritative record | Dependents | Block | Primary evidence |
|---|---|---|---|---|---|---|
| DI-01 | Approved repository documents are the source of truth; conflicts are reported | Practice | [Project Brief §13](../PROJECT_BRIEF.md#canonical-documentation) | CLAUDE.md | Stage 0 | — |
| DI-02 | Definition of Done, block protocol and architecture knowledge check (K1–K4) | Practice | [Engineering Standards §8](../ENGINEERING_STANDARDS.md#8-definition-of-done-and-git-workflow) | [Roadmap §9](../IMPLEMENTATION_ROADMAP.md#9-block-execution-protocol) | Stage 0; 3.6; audit | Closure reports in Project Status |
| DI-03 | Deterministic gates decide; AI review is advisory; developer-approved exceptions only | Practice | [Engineering Standards §7.2–§7.3](../ENGINEERING_STANDARDS.md#72-deterministic-gates-vs-ai-assisted-review) | Security §9 | Block 0.3 | — |
| DI-04 | **Architecture Enforcement**: a rule counts as automated only with a negative control | Implemented | [Engineering Standards §7.4](../ENGINEERING_STANDARDS.md#74-architecture-enforcement-as-implemented) | Architecture §4.3, §5.2; Tech Stack §11 | 1.6.1; 2.x; 3.2–3.6 | Import Linter (10 contracts), ESLint rules, recorded probe violations |
| DI-05 | Frontend feature-boundary rules (`features` ↛ `app`, public `index.ts`) | Accepted (not yet automated) | [Architecture §5.2](../ARCHITECTURE.md#52-dependency-rules-approved) | Engineering Standards §2.2, §7.4; Project Brief §11 | 3.9 | — |
| DI-06 | Proportionate verification: reuse unchanged evidence, never skip mandatory gates | Practice | [Engineering Standards §1](../ENGINEERING_STANDARDS.md#1-general-engineering-principles) | Roadmap §2 | Stage 1–2 | — |
| DI-07 | Mutation checks as test-quality evidence for material guarantees | Practice | [Engineering Standards §6.1](../ENGINEERING_STANDARDS.md#61-test-types) | ADR-0009 I2–I10 | 2.6; 3.6 | Recorded mutation checks in ADR-0009 |
| DI-08 | Security controls stay Planned until end-to-end evidence exists; evidence is recorded separately | Practice | [Security §8, §8.1](../SECURITY.md#8-threats-controls-and-verification) | Project Status | Stage 0 → | Security §8.1 rows |
| DI-09 | Terminal and worktree isolation for measured agent work | Practice | [Engineering Standards §8.1](../ENGINEERING_STANDARDS.md#81-terminal-and-session-isolation) | [Benchmark tooling](../benchmarks/tools/README.md) | TB-003 | — |
| DI-10 | Track B baseline vs optimized comparison with frozen tasks and outcomes | Practice | [Benchmark protocol](../benchmarks/BENCHMARK_PROTOCOL.md) | [Baseline configuration](../benchmarks/BASELINE_CONFIGURATION.md); CLAUDE.md | Stage 0 → 11 | TB-001…TB-005 results |
| DI-11 | CI on every push; direct-to-main without required status checks | Implemented | [Engineering Standards §7.6](../ENGINEERING_STANDARDS.md#76-continuous-integration) | Security §10; README | 1.6.4–1.6.5 | CI runs recorded in Project Status |
| DI-12 | Secret scanning and dependency audits as blocking gates; exit 2 is never clean | Implemented | [Engineering Standards §7.5](../ENGINEERING_STANDARDS.md#75-security-and-dependency-checks) | Security §10; Tech Stack §12 | 1.6.3 | `scripts/secret-scan.sh`, audit scripts |
| DI-13 | Dependency constraint and supply-chain policy (floor, cap, lock, review before install) | Practice | [ADR-0009 D20](0009-llm-execution-budget-reservation-and-streaming.md#d20--dependencies-accepted-in-principle-findings-2026-12-15) | Tech Stack | Stage 1; 3.1 | — |

### Backend structure and data

| ID | Decision or pattern | Status | Authoritative record | Dependents | Block | Primary evidence |
|---|---|---|---|---|---|---|
| DI-20 | Domain-oriented modular monolith; separate API and worker processes | Partial (API only; worker Stage 4) | [ADR-0001](0001-modular-monolith-api-worker.md) | Architecture §2, §4.1; Project Brief §11 | Stage 0 → | — |
| DI-21 | Module ownership: one owner per table, public interface via package `__init__`/`__all__` | Implemented (identity, conversations) | [Architecture §4.1, §4.4](../ARCHITECTURE.md#44-public-module-interfaces-and-ownership) | Architecture §7.2; Engineering Standards §3.2 | 2.2; 3.6 | Import Linter `*-internals-private` contracts |
| DI-22 | **Application Factory** and per-process composition roots | Implemented | [Architecture §4.6](../ARCHITECTURE.md#46-composition-and-dependency-injection) | Engineering Standards §4.1 | 1.2; 2.3.3 | `app/main_api.py` `create_app()`; `test_main_api.py` |
| DI-23 | **Transaction Ownership**: the use case owns the transaction; no external call inside it | Implemented | [Architecture §4.7](../ARCHITECTURE.md#47-transaction-ownership) | Engineering Standards §3.3; ADR-0009 D9–D10, I4 | 1.3; 2.3; 2.6; 3.6 | Integration tests per module |
| DI-24 | Async SQLAlchemy 2 + psycopg 3, one engine per process | Implemented | [ADR-0005](0005-async-database-access.md) | Architecture §4.6; Engineering Standards §3.4 | 1.3 | `test_database*.py` |
| DI-25 | Strict database URL policy and the database exception boundary | Implemented | [Engineering Standards §3.5–§3.6](../ENGINEERING_STANDARDS.md#36-configuration-and-secrets) | Architecture §4.6; Security §8.1 | 1.3.1–1.3.3 | `test_database_errors.py`, `test_database_connection_environment.py` |
| DI-26 | Fully sanitized typed settings (`AIEL_*`, `SecretStr`) | Implemented | [Engineering Standards §3.6](../ENGINEERING_STANDARDS.md#36-configuration-and-secrets) | Security §8.1 (T10) | TB-001; 1.3.1 | `test_settings*.py` |
| DI-27 | Alembic as a separate migration process with its own role and no fallback | Implemented | [ADR-0005](0005-async-database-access.md) | Engineering Standards §3.9 | 1.3.4 | `test_migrations.py` |
| DI-28 | Roles, schemas and privilege ownership; per-table least privilege by migration | Implemented | [ADR-0007](0007-database-roles-schemas-and-privilege-ownership.md) | Engineering Standards §3.9; Security §8.1 (T13) | 1.3.5; 2.3–3.6 | `test_roles.py`, privilege tests |
| DI-29 | Persistent development database change procedure | Practice | [Engineering Standards §3.9](../ENGINEERING_STANDARDS.md#39-migrations-and-schema-evolution) | Project Status (per block) | 2.3 → 3.6 | Per-block migration records |
| DI-30 | Disposable, guarded PostgreSQL integration testing without superuser credentials | Implemented | [Engineering Standards §6.1](../ENGINEERING_STANDARDS.md#61-test-types) | Security §9 (SE-01) | 1.6.2 | `disposable_target` guard; `test_test_admin_role.py` |
| DI-31 | Durable PostgreSQL-backed jobs with at-least-once semantics, lease and fencing | Accepted | [ADR-0002](0002-postgresql-primary-data-platform.md) | Architecture §8 | Stage 4 | — |

### API and frontend

| ID | Decision or pattern | Status | Authoritative record | Dependents | Block | Primary evidence |
|---|---|---|---|---|---|---|
| DI-40 | **Generated Contracts**: Pydantic → OpenAPI → TypeScript, committed, drift-checked | Implemented | [ADR-0004](0004-generated-api-contracts.md) | Architecture §5.4; Engineering Standards §4.4 | 1.5 | `contract:check` in CI |
| DI-41 | Typed client with origin-only base URL and narrow development proxy | Implemented | [Architecture §5.4](../ARCHITECTURE.md#54-api-contract-integration) | Engineering Standards §4.4 | 1.5.3; 1.7.2 | `e2e/api.spec.ts` |
| DI-42 | Endpoint conventions: `/api/v1`, `/me` singleton exception, `404` for inaccessible resources | Implemented | [Engineering Standards §4.1–§4.2](../ENGINEERING_STANDARDS.md#41-conventions) | Architecture §6.1 | 2.3.3 | Generated contract |
| DI-43 | **Dependency Inversion** for the authenticated client: `shared/api` takes a token provider; `features/auth` supplies the SDK | Implemented | [Architecture §5.4](../ARCHITECTURE.md#54-api-contract-integration) | Engineering Standards §4.4 | 2.4.3 | Vitest and Playwright tests of Task 2.4.3 |
| DI-44 | SSE transport, event envelope and no event replay | Accepted | [ADR-0009 D14](0009-llm-execution-budget-reservation-and-streaming.md#d14--sse-cancellation-and-recovery-accepted-details-proposed) | Architecture §6.3–§6.4; Engineering Standards §4.4 | 3.8 (server), 3.9 (client) | — |
| DI-45 | SSE event contract and frontend runtime validation | Accepted (mechanism open) | [ADR-0004](0004-generated-api-contracts.md) consequences | Architecture §13; Engineering Standards §2.1 | 3.8; 3.9 | — |
| DI-46 | Cancellation semantics: explicit cancel, own-stream disconnect, local and provider cancellation, settlement | Accepted (attempt settlement implemented) | [ADR-0009 D14 clarification](0009-llm-execution-budget-reservation-and-streaming.md#d14--sse-cancellation-and-recovery-accepted-details-proposed) | Architecture §6.4, §11.2; Engineering Standards §2.4, §6.2; UI spec §5 | 3.6 (attempts); 3.8 (runs) | `test_cancellation_settles_as_possibly_executed_…` |
| DI-47 | Safe Markdown rendering of untrusted content | Accepted | [Architecture §6.5](../ARCHITECTURE.md#65-provisional-vs-validated-final-content) | Engineering Standards §2.5; Security §5 (T05) | 3.9 | — |
| DI-48 | State ownership: server state in TanStack Query, URL state in the router | Accepted | [Architecture §5.3](../ARCHITECTURE.md#53-state-management-approved) | Engineering Standards §2.3 | 3.9 | — |
| DI-49 | React Router Data Mode with central routes and a single application shell | Implemented | [Architecture §5.1](../ARCHITECTURE.md#51-structure) | UI spec §4; Tech Stack §2 | 1.4 | TB-004 contract; shell tests |

### Identity, security and access

| ID | Decision or pattern | Status | Authoritative record | Dependents | Block | Primary evidence |
|---|---|---|---|---|---|---|
| DI-60 | Auth0 authenticates, the application authorizes | Implemented | [ADR-0008](0008-auth0-managed-identity-provider.md) | Architecture §6.2; Security §5; Tech Stack §9 | 2.1–2.4 | Task 2.4.4 hosted verification |
| DI-61 | RFC 9068 access-token validation policy | Implemented | [ADR-0008 D3](0008-auth0-managed-identity-provider.md#decision) | Architecture §6.2; Security T01 | 2.2 | `test_identity_access_tokens.py` |
| DI-62 | **Single-flight Refresh** of the key set with bounded cache and cooldown; fail closed with `503` | Implemented | [ADR-0008 D5](0008-auth0-managed-identity-provider.md#decision) | Architecture §6.2 | 2.2 | `test_identity_signing_keys.py` |
| DI-63 | In-memory browser tokens with Refresh Token Rotation | Implemented | [ADR-0008 D2](0008-auth0-managed-identity-provider.md#decision) | Architecture §6.2; Security §9 | 2.4 | Task 2.4.1–2.4.4 tests and manual verification |
| DI-64 | Users keyed by issuer and subject; just-in-time provisioning; `PrivatePrincipal` | Implemented | [Architecture §6.2](../ARCHITECTURE.md#62-authentication-and-authorization-boundaries) | Engineering Standards §4.1 | 2.3 | `test_identity_users.py`, `test_identity_provisioning.py` |
| DI-65 | Owner-scoped resource authorization inside queries | Accepted (rules; no business resource yet) | [Architecture §6.2](../ARCHITECTURE.md#62-authentication-and-authorization-boundaries) | Engineering Standards §4.1; Security T02 | 2.3.3 → each module | — |
| DI-66 | Separate `DemoPrincipal` with an opaque, hashed session token (`Authorization: Demo`) | Implemented | [ADR-0008 demo mechanism](0008-auth0-managed-identity-provider.md#demo-access-mechanism-block-25-completed-2026-12-14) | Architecture §6.2; Security T26 | 2.5 | `test_identity_demo.py` |
| DI-67 | Request quotas: fixed-window atomic counters in PostgreSQL; anchored session window | Implemented | [ADR-0008 quota mechanism](0008-auth0-managed-identity-provider.md#quota-and-audit-mechanisms-block-26-completed-2026-12-14); [ADR-0009 I1](0009-llm-execution-budget-reservation-and-streaming.md#block-36-implementation-record-accepted-2026-12-16) | Architecture §6.2, §11.3; Engineering Standards §3.7 | 2.6; 3.6 | `test_quotas.py` |
| DI-68 | Insert-only, bounded security audit through telemetry | Implemented | [ADR-0008 D7](0008-auth0-managed-identity-provider.md#decision) | Architecture §11.3; Engineering Standards §3.7 | 2.6 | `test_security_audit.py` |
| DI-69 | Threat model, trust boundaries and residual risks | Practice | [Security §1–§4, §9](../SECURITY.md#4-trust-boundaries) | Architecture §2.3, §11.1 | Stage 0 → | — |
| DI-70 | Provider data handling verified before private data; private-data approval separate from enablement | Implemented (all approvals false) | [ADR-0009 enablement](0009-llm-execution-budget-reservation-and-streaming.md#model-catalog-enablement-accepted-provisionally), [D19](0009-llm-execution-budget-reservation-and-streaming.md#d19--provider-features-accepted) | Security T18; Architecture §9.5 | 3.1; 3.6 | Registry tests |
| DI-71 | No model-driven tools in ordinary chat | Implemented (gateway refuses tool requests) | [Architecture §9.1](../ARCHITECTURE.md#91-components-and-boundaries) | Engineering Standards §5; Security §6 | 3.3–3.4 | Gateway and adapter tests |

### LLM execution and money

| ID | Decision or pattern | Status | Authoritative record | Dependents | Block | Primary evidence |
|---|---|---|---|---|---|---|
| DI-80 | Native provider SDKs behind a project-owned gateway | Implemented | [ADR-0003](0003-llm-gateway-native-sdks-first.md) | Tech Stack §5 | 3.3–3.4 | Import Linter `provider-sdks-in-adapters` |
| DI-81 | Registry / Router / Gateway separation; no silent switching | Implemented (Block 3.7, accepted 2026-12-17) | [ADR-0006](0006-model-registry-and-routing.md); [ADR-0009 R1, R6](0009-llm-execution-budget-reservation-and-streaming.md#block-37-implementation-record) | Architecture §9.5; Project Brief §5.11 | 3.2–3.7 | `test_llm_router.py`; Import Linter `llm-infrastructure-independent` |
| DI-82 | Ownership split: application reserves, retries and settles; gateway revalidates a grant | Implemented | [ADR-0009 D1](0009-llm-execution-budget-reservation-and-streaming.md#d1--ownership-and-interfaces-accepted) (supersedes ADR-0003/0006 in part) | Architecture §4.1, §9.1, §9.5, §11.3; Engineering Standards §5; Security §6 | 3.3–3.6 | Import Linter `llm-infrastructure-independent` |
| DI-83 | **Provider Adapter** on a common streaming contract with normalized usage and execution evidence | Implemented | [ADR-0009 D1 notes](0009-llm-execution-budget-reservation-and-streaming.md#d1--ownership-and-interfaces-accepted) | Architecture §9.5 | 3.3–3.4 | `test_llm_openai_adapter.py`, `test_llm_anthropic_adapter.py` |
| DI-84 | Static, typed, repository-versioned Model Registry with dated price sets | Implemented | [ADR-0009 D2–D5](0009-llm-execution-budget-reservation-and-streaming.md#d2d5--registry-pricing-money-and-token-estimation-accepted-mechanisms-proposed) | Architecture §13; Tech Stack §5 | 3.2 | `test_llm_registry.py` |
| DI-85 | Model enablement, eligibility and private-data approval as separate properties | Implemented | [ADR-0009 enablement](0009-llm-execution-budget-reservation-and-streaming.md#model-catalog-enablement-accepted-provisionally) | Architecture §9.5; Project Status | 3.6 | `catalog.py`; registry tests |
| DI-86 | Money in integer micro-USD; cost formulas rounded once per attempt; conservative byte-based estimate | Implemented | [ADR-0009 D2–D5](0009-llm-execution-budget-reservation-and-streaming.md#d2d5--registry-pricing-money-and-token-estimation-accepted-mechanisms-proposed) | Tech Stack §5 | 3.5 | `test_llm_accounting.py` |
| DI-87 | Immutable, single-use execution grant | Implemented | [ADR-0009 D1, I5](0009-llm-execution-budget-reservation-and-streaming.md#d1--ownership-and-interfaces-accepted) | Architecture §9.1 | 3.3; 3.6 | `test_llm_gateway.py`; `test_grant_deadline_is_the_attempt_deadline` |
| DI-88 | **Atomic Reservation**: multi-scope conditional upserts in one transaction, fixed lock order | Implemented | [ADR-0009 D6–D7, I2–I3](0009-llm-execution-budget-reservation-and-streaming.md#block-36-implementation-record-accepted-2026-12-16) | Architecture §11.3; Security T24 | 3.6 | `test_concurrent_admission_never_exceeds_the_budget` |
| DI-89 | Quota (logical runs) separate from monetary budget (attempts) | Implemented | [ADR-0009 I1](0009-llm-execution-budget-reservation-and-streaming.md#block-36-implementation-record-accepted-2026-12-16) | Architecture §11.3 | 3.6 | `test_run_quota_is_consumed_once_per_run_…` |
| DI-90 | Short transactions around paid execution; provider call outside any transaction | Implemented | [ADR-0009 D9–D10, I4](0009-llm-execution-budget-reservation-and-streaming.md#d9d10--transactions-and-execution-ordering-accepted-details-proposed) | Architecture §4.7 | 3.6 | `execution.py` structure; cancellation and recovery tests |
| DI-91 | **Atomic Execution Claim** and stale-attempt recovery | Implemented (run-level triggers 3.8) | [ADR-0009 I5, I10](0009-llm-execution-budget-reservation-and-streaming.md#block-36-implementation-record-accepted-2026-12-16) | ADR-0009 D14 | 3.6 | `test_concurrent_claims_execute_an_attempt_once`, `test_expired_and_abandoned_attempts_are_recovered_once` |
| DI-92 | **Idempotent Settlement**, late reconciliation and conservative cost basis | Implemented | [ADR-0009 D7, I6, I7, I9](0009-llm-execution-budget-reservation-and-streaming.md#block-36-implementation-record-accepted-2026-12-16) | Security §9; Architecture §11.3 | 3.5–3.6 | `test_finalization_recovery_and_reconciliation_charge_once` |
| DI-93 | Conservative LLM retry: only established non-execution, each retry a new attempt | Implemented | [ADR-0009 D8, I8](0009-llm-execution-budget-reservation-and-streaming.md#d8--timeouts-and-retries-accepted-classification-proposed) | Architecture §9.5, §11.2; Engineering Standards §3.5, §6.2; Tech Stack §3 | 3.6 | `test_only_connection_failures_are_retried`, `test_retries_stop_after_three_attempts` |
| DI-94 | Financial ledger separate from insert-only usage history | Implemented | [ADR-0009 I11](0009-llm-execution-budget-reservation-and-streaming.md#block-36-implementation-record-accepted-2026-12-16) | Architecture §7.2, §11.3 | 3.6 | `test_runtime_role_cannot_rewrite_the_ledger_or_read_usage` |
| DI-95 | Controlled live inference verification harness | Implemented | [ADR-0009 I12](0009-llm-execution-budget-reservation-and-streaming.md#block-36-implementation-record-accepted-2026-12-16) | Project Status 3.6 | 3.6 | `test_inference_verification_tool.py`; final totals in the enablement section |
| DI-96 | Reasoning observability without content | Implemented | [ADR-0009 I13](0009-llm-execution-budget-reservation-and-streaming.md#block-36-implementation-record-accepted-2026-12-16) | Project Status 3.6 | 3.6 | Anthropic adapter tests; R5 probe |
| DI-97 | Layered spending protection (ledger, verification allowance, provider controls) | Implemented | [ADR-0009 I14](0009-llm-execution-budget-reservation-and-streaming.md#block-36-implementation-record-accepted-2026-12-16) | Architecture §11.3; Security §9 | 3.1; 3.6 | Ledger tests; account configuration in Project Status |
| DI-98 | Idempotent run creation, one active run per conversation, partial output as `incomplete` | Accepted | [ADR-0009 D14](0009-llm-execution-budget-reservation-and-streaming.md#d14--sse-cancellation-and-recovery-accepted-details-proposed) | Architecture §6.4 | 3.8 | — |
| DI-99 | Router policies (`rule.cost_first`, `rule.balanced`, `budget.aware`); the snapshot only ranks, the reservation is authoritative | Implemented (Block 3.7, accepted 2026-12-17) | [ADR-0009 D12–D13](0009-llm-execution-budget-reservation-and-streaming.md#d12d13--model-authorization-and-routing-accepted-details-proposed), [R4–R5, R8](0009-llm-execution-budget-reservation-and-streaming.md#block-37-implementation-record) | Architecture §9.5; Security T30–T31 | 3.7 | `test_a_stale_snapshot_is_refused_by_the_reservation_without_rerouting` |
| DI-100 | Provider features off: no hosted tools, caching, fallback or background mode; `store=false` | Implemented | [ADR-0009 D19](0009-llm-execution-budget-reservation-and-streaming.md#d19--provider-features-accepted) | Security T18 | 3.3–3.4 | Adapter request-shape tests |
| DI-101 | Shared eligibility rules for the router and the gateway's grant revalidation | Implemented (Block 3.7, accepted 2026-12-17) | [ADR-0009 R3](0009-llm-execution-budget-reservation-and-streaming.md#block-37-implementation-record) | Architecture §9.5; ADR-0009 D1 gateway revalidation | 3.7 | `test_eligibility_and_gateway_revalidation_agree` (144 cases) |
| DI-102 | Versioned routing policy table (allowed policies per principal kind, provisional preferences) and deterministic tie-breaking by catalog order | Implemented (Block 3.7, accepted 2026-12-17) | [ADR-0009 R2, R4](0009-llm-execution-budget-reservation-and-streaming.md#block-37-implementation-record) | Architecture §9.5, §13 | 3.7 | `test_catalog_order_is_the_tie_breaker`, `test_shipped_policy_table_matches_the_approved_policy` |
| DI-103 | Routed admission: `admit()` accepts only a routing decision and replays the router; the reservation is recomputed, never taken from the decision | Implemented (Block 3.7, accepted 2026-12-17) | [ADR-0009 R6](0009-llm-execution-budget-reservation-and-streaming.md#block-37-implementation-record) | Architecture §9.5; Security §8.1 (T30) | 3.7 | `test_forged_stale_and_mismatched_decisions_are_refused_before_any_write` |
| DI-104 | Decision persistence on attempts and usage records; historical rows marked `unavailable`, new rows complete by constraint; runtime `UPDATE` limited to lifecycle columns and `INSERT` excluding creation timestamps | Implemented (Block 3.7, accepted 2026-12-17) | [ADR-0009 R7](0009-llm-execution-budget-reservation-and-streaming.md#block-37-implementation-record) | Architecture §7.2; Engineering Standards §3.9; Security §8.1 | 3.7 | `test_the_database_rejects_new_rows_without_complete_routing_metadata`, `test_routing_migration_preserves_block_36_rows_as_unavailable`, `test_runtime_role_cannot_insert_unrouted_rows_by_backdating` |
| DI-105 | Routing API trust boundary: clients supply only a selection; the server routes and admits in the same request; no client-supplied decision, snapshot, reason, estimate or version | Accepted (requirement) | [ADR-0009 R9](0009-llm-execution-budget-reservation-and-streaming.md#block-37-implementation-record) | Architecture §6.1, §9.5; Security §8.1 (T30) | 3.8 | — (Block 3.8 negative API tests) |
