# ADR-0007: Database roles, application schemas and privilege ownership

| Field | Value |
|---|---|
| Decision status | Accepted |
| Document status | Approved (Task 1.3.5 final acceptance, 2026-12-07) |
| Date | 2026-12-07 |
| Related | [ADR-0005](0005-async-database-access.md) · [Architecture §4.6](../ARCHITECTURE.md#46-composition-and-dependency-injection) · [Engineering Standards §3.9](../ENGINEERING_STANDARDS.md#39-migrations-and-schema-evolution) · [Security T13 and SE-01](../SECURITY.md#8-threats-controls-and-verification) · [`infra/README.md`](../../infra/README.md#roles-and-privileges) · [Project Status — Task 1.3.5](../PROJECT_STATUS.md#task-135--integration-verification--documentation-block-13-closure) |

## Context

[ADR-0005](0005-async-database-access.md) requires separate runtime and migration credentials, and says the runtime role receives no migration privileges ([Security](../SECURITY.md) T13). Task 1.3.5 had to turn that into concrete PostgreSQL roles for the local stack. Four questions had to be answered:

- which schema holds application objects, and who owns it;
- how the runtime gets access to tables created by later migrations;
- how the Alembic version table is protected from the runtime;
- how role credentials reach PostgreSQL.

These choices are costly to reverse once tables and migrations exist. They also span process boundaries: provisioning, the migration command and the API. The developer approved the schema layout, the privilege mechanism and credential provisioning on 2026-12-07, before implementation. The code review of the same day added the privilege ownership rule and the provisioning scope.

## Decision

**Roles and schemas.** Three roles:

| Role | Use | Owns |
|---|---|---|
| Bootstrap superuser | Provisioning and local administration only | The database and the `vector` extension in `public` |
| `aiel_migrator` | Migrations | Schemas `aiel` (application objects) and `aiel_migrations` (the Alembic version table) |
| `aiel_app` | Runtime | Nothing |

- Neither application role has an administrative attribute or any role membership.
- `PUBLIC` has no privileges on the application database or the `aiel` schemas.
- Both application roles use `search_path = aiel, public`. Migrations refuse to run unless the current schema is `aiel`.

**Privilege ownership.**

- **Provisioning** owns role configuration, schema configuration and the baseline default privileges for future objects. Through default privileges of `aiel_migrator` in `aiel`, the runtime receives:
  - `SELECT`, `INSERT`, `UPDATE` and `DELETE` on new tables;
  - `USAGE` and `SELECT` on new sequences;
  - nothing else.
- **Migrations** own every object-specific privilege change: restricting or extending the runtime's access to an existing table, sequence or function. Revisions may therefore name the runtime role.
- Provisioning never grants or revokes privileges on existing tables or sequences, so running it again preserves restrictions that migrations made.
- Sensitive tables are protected by restricting their privileges in the migration that creates them, or by a separate schema introduced through a reviewed change.

**Credentials and scope.**

- Role passwords come from the local container environment and are applied by one idempotent, transactional provisioning script with invariant checks. The script runs on first initialization and explicitly on existing volumes.
- The script is only for the dedicated AIEL local PostgreSQL instance, because it changes database-level `PUBLIC` privileges across that instance.
- Shared, managed or production instances need a separate, deployment-specific provisioning and role-management policy (Stage 10).

### Clarifications (final acceptance, 2026-12-07)

- **Default privileges are a baseline, not a least-privilege guarantee.** They are the approved access policy for new tables and sequences. They do not make every future table least-privilege: the migration that creates a table decides whether it needs restricted privileges or its own schema.
- **Guarantees are limited to the configured and verified privilege model.** They cover what provisioning configures and the integration suite verifies. They do not extend to privileges changed outside migrations, to other instances, or to deployment.
- **Container-environment credentials are an accepted local-development risk.** The role passwords are visible to anyone who can inspect the local container. This is accepted for local development only, not for shared or deployed environments.
- **Functions need an explicit `EXECUTE` grant.** Functions created by `aiel_migrator` are not executable by `PUBLIC` by default, so a migration must grant the runtime `EXECUTE` explicitly.
- **Provisioning does not repair privilege drift.** It preserves object-specific privileges set by migrations, but it does not detect or revert arbitrary object-level grants or revokes made by hand. The integration suite detects drift only in disposable test environments.

## Alternatives considered

| Alternative | Why not chosen |
|---|---|
| Application tables in `public`, with `CREATE` on `public` for the migration role | Application and extension objects would share one schema, and `public` would stay owned by `pg_database_owner`, not by the migration role |
| `aiel_migrator` owning `public` | It could drop or alter extension objects installed by the bootstrap role |
| Explicit `GRANT` to the runtime in every revision, with no default privileges | Every revision would have to remember the runtime grant, and a forgotten grant fails at runtime. Default privileges give a safe baseline; revisions still restrict where needed |
| Provisioning re-granting privileges on all existing objects | Running provisioning again would silently undo restrictions made by migrations (found in review) |
| `alembic_version` in the application schema, revoked per table | Default privileges would grant the runtime access to it on creation; a separate schema needs no exception |
| Passwords supplied only by an explicit host-side step | Fresh volumes would need a manual step. The container environment already holds the bootstrap password locally, so the extra exposure is small |

## Rationale and trade-offs

- **Privileges follow schema-owned migrations.** The migration role owns everything it creates, the runtime owns nothing, and history and migrations stay out of the runtime's reach.
- **Default privileges make the safe case the easy case.** The trade-off is that the runtime can modify every new table unless the creating migration restricts it.
- **Passwords in the container environment** are visible locally, for example through `docker inspect`. That is an explicitly accepted local-development risk, not acceptable for shared or deployed environments.
- **Instance-wide `PUBLIC` changes** are acceptable only because the local instance is dedicated to this project.

## Consequences

- **Positive:**
  - A compromised runtime credential cannot change the schema or the migration history, create objects, or assume other roles.
  - Repeated provisioning is safe for object-specific restrictions.
- **Negative:**
  - Migrations that create sensitive tables must restrict runtime privileges explicitly.
  - Revisions may reference the runtime role name.
  - The provisioning script is not reusable for managed databases.
- **Follow-up:**
  - Integration tests run as the real roles, including repeated provisioning (`apps/api/tests/integration/test_roles.py`). The script is re-run only in a container that a guard identifies as labelled, disposable test infrastructure for the configured test database (`apps/api/tests/support/disposable_postgres.py`, `infra/compose.test.yaml`).
  - Roles for the worker and the MCP server are decided when those processes are introduced.
  - Row-level security and application authorization follow in Stage 2.
  - Production roles and provisioning follow in Stage 10.

## Related documentation

- [`infra/README.md` — Roles and privileges](../../infra/README.md#roles-and-privileges)
- [Architecture §4.6](../ARCHITECTURE.md#46-composition-and-dependency-injection)
- [Engineering Standards §3.9](../ENGINEERING_STANDARDS.md#39-migrations-and-schema-evolution)
- [Security §8.1 and §9](../SECURITY.md#81-verified-implementation-evidence-not-control-status)
