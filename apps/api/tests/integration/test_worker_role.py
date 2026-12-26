"""Privileges of ``aiel_worker`` and the new grants of ``aiel_app`` (Block 4.3).

Verified with the real roles on the migrated disposable database: column-level
grants are read from the catalog, and each denial is an actual statement run as
the role. Nothing here touches the Owner's development database.
"""

import uuid
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.infrastructure.database import create_database
from app.infrastructure.database.migrations import create_migration_engine

INSUFFICIENT_PRIVILEGE = "42501"
CHECK_VIOLATION = "23514"

JOB_UPDATE_COLUMNS = (
    "attempts,failure_code,fencing_token,finished_at,heartbeat_at,"
    "lease_expires_at,run_after,status"
)


def _query(url: SecretStr, sql: str, **parameters: object) -> list[tuple[Any, ...]]:
    engine = create_migration_engine(url)
    try:
        with engine.connect() as connection:
            return [tuple(row) for row in connection.execute(text(sql), parameters)]
    finally:
        engine.dispose()


async def _as(url: SecretStr, sql: str) -> str | None:
    """Run ``sql`` as the role of ``url``; the SQLSTATE of a refusal, or None."""
    database = create_database(url)
    try:
        async with database.session_factory() as session:
            try:
                async with session.begin():
                    await session.execute(text(sql))
            except DBAPIError as error:
                return getattr(error.orig, "sqlstate", None)
        return None
    finally:
        await database.dispose()


def _grants(
    url: SecretStr, role: str, privilege: str, tables: tuple[str, ...]
) -> list[Any]:
    return _query(
        url,
        "SELECT table_name, string_agg(column_name, ',' ORDER BY column_name) "
        "FROM information_schema.column_privileges WHERE grantee = :role "
        "AND table_schema = 'aiel' AND privilege_type = :privilege "
        "AND table_name = ANY(:tables) GROUP BY table_name ORDER BY 1",
        role=role,
        privilege=privilege,
        tables=list(tables),
    )


def test_the_worker_role_is_least_privilege_and_has_no_other_memberships(
    migrated: Config, migrator_url: SecretStr
) -> None:
    (attributes,) = _query(
        migrator_url,
        "SELECT rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls, "
        "rolcanlogin FROM pg_roles WHERE rolname = 'aiel_worker'",
    )
    assert attributes == (False, False, False, False, False, True)
    assert _query(
        migrator_url,
        "SELECT count(*) FROM pg_auth_members WHERE member = 'aiel_worker'::regrole "
        "OR roleid = 'aiel_worker'::regrole",
    ) == [(0,)]
    assert _query(
        migrator_url,
        "SELECT has_schema_privilege('aiel_worker', 'aiel', 'USAGE'), "
        "has_schema_privilege('aiel_worker', 'aiel', 'CREATE'), "
        "has_schema_privilege('aiel_worker', 'aiel_migrations', 'USAGE'), "
        "has_schema_privilege('aiel_worker', 'public', 'CREATE'), "
        "has_database_privilege('aiel_worker', current_database(), 'CREATE')",
    ) == [(True, False, False, False, False)]


def test_the_grants_are_exactly_the_documented_columns(
    migrated: Config, migrator_url: SecretStr
) -> None:
    tables = ("jobs", "document_versions", "chunks", "documents", "collections")
    # Table-level privileges (everything else is column-level).
    table_level = _query(
        migrator_url,
        "SELECT grantee, table_name, string_agg(privilege_type, ',' "
        "ORDER BY privilege_type) FROM information_schema.role_table_grants "
        "WHERE grantee IN ('aiel_app', 'aiel_worker') AND table_schema = 'aiel' "
        "AND table_name = ANY(:tables) GROUP BY grantee, table_name ORDER BY 1, 2",
        tables=list(tables),
    )
    assert table_level == [
        ("aiel_app", "collections", "SELECT"),
        ("aiel_app", "document_versions", "SELECT"),
        ("aiel_app", "jobs", "SELECT"),
        ("aiel_worker", "chunks", "DELETE,INSERT,SELECT"),
        ("aiel_worker", "collections", "SELECT"),
        ("aiel_worker", "document_versions", "SELECT"),
        ("aiel_worker", "documents", "SELECT"),
        ("aiel_worker", "jobs", "SELECT"),
    ]
    assert _grants(migrator_url, "aiel_worker", "UPDATE", tables) == [
        (
            "document_versions",
            "chunking_config,failure_code,object_removed_at,page_count,parsed_at,status",
        ),
        ("jobs", JOB_UPDATE_COLUMNS),
    ]
    # The application role can neither forge nor clear a lease or a fencing token.
    assert _grants(migrator_url, "aiel_app", "UPDATE", tables) == [
        ("collections", "name,updated_at"),
        ("document_versions", "failure_code,status"),
        ("jobs", "attempts,failure_code,finished_at,run_after,status"),
    ]
    assert _grants(migrator_url, "aiel_app", "INSERT", tables) == [
        ("collections", "id,name,owner_id,owner_kind"),
        ("jobs", "id,kind,subject_id"),
    ]
    assert _grants(migrator_url, "aiel_worker", "INSERT", ("jobs",)) == []
    command.check(migrated)


@pytest.mark.parametrize(
    "statement",
    [
        # The application role cannot forge or clear lease and fencing fields.
        "UPDATE jobs SET fencing_token = 0",
        "UPDATE jobs SET lease_expires_at = now()",
        "UPDATE jobs SET lease_expires_at = NULL",
        "UPDATE jobs SET heartbeat_at = now()",
        "INSERT INTO jobs (id, kind, subject_id, fencing_token) "
        "VALUES (gen_random_uuid(), 'ingest_version', gen_random_uuid(), 9)",
        "INSERT INTO jobs (id, kind, subject_id, status) "
        "VALUES (gen_random_uuid(), 'ingest_version', gen_random_uuid(), 'running')",
        "INSERT INTO jobs (id, kind, subject_id, attempts) "
        "VALUES (gen_random_uuid(), 'ingest_version', gen_random_uuid(), 2)",
        "INSERT INTO jobs (id, kind, subject_id, lease_expires_at) VALUES "
        "(gen_random_uuid(), 'ingest_version', gen_random_uuid(), now())",
        "UPDATE jobs SET kind = 'cleanup_version'",
        "UPDATE jobs SET subject_id = gen_random_uuid()",
        "UPDATE jobs SET max_attempts = 10",
        "DELETE FROM jobs",
        "TRUNCATE jobs",
        # Version columns the application role may not change.
        "UPDATE document_versions SET deleted_at = now()",
        "UPDATE document_versions SET storage_key = 'x'",
        "UPDATE document_versions SET object_removed_at = now()",
        "UPDATE document_versions SET size_bytes = 1",
        "DELETE FROM document_versions",
        "SELECT 1 FROM chunks",
        "SELECT 1 FROM documents",
    ],
)
@pytest.mark.asyncio
async def test_the_application_role_cannot_touch_leases_fencing_or_removal(
    migrated: Config, app_url: SecretStr, statement: str
) -> None:
    assert await _as(app_url, statement) == INSUFFICIENT_PRIVILEGE


@pytest.mark.parametrize(
    "statement",
    [
        # The worker reads and updates the queue, but does not create or delete it.
        "INSERT INTO jobs (id, kind, subject_id) "
        "VALUES (gen_random_uuid(), 'ingest_version', gen_random_uuid())",
        "DELETE FROM jobs",
        "TRUNCATE jobs",
        "UPDATE jobs SET kind = 'cleanup_version'",
        "UPDATE jobs SET subject_id = gen_random_uuid()",
        "UPDATE jobs SET max_attempts = 10",
        "UPDATE jobs SET created_at = now()",
        # Knowledge: only the processing and removal columns; nothing owner-related.
        "UPDATE document_versions SET deleted_at = now()",
        "UPDATE document_versions SET storage_key = 'x'",
        "UPDATE document_versions SET size_bytes = 1",
        "UPDATE document_versions SET sha256 = '\\x00'",
        "UPDATE document_versions SET document_id = gen_random_uuid()",
        "INSERT INTO document_versions (id) VALUES (gen_random_uuid())",
        "DELETE FROM document_versions",
        "UPDATE documents SET active_version_id = gen_random_uuid()",
        "UPDATE documents SET last_version_number = 1",
        "UPDATE documents SET deleted_at = now()",
        "INSERT INTO documents (id, collection_id, title) "
        "VALUES (gen_random_uuid(), gen_random_uuid(), 't')",
        "DELETE FROM documents",
        "UPDATE collections SET name = 'x'",
        "INSERT INTO collections (id, owner_kind, owner_id, name) "
        "VALUES (gen_random_uuid(), 'demo', gen_random_uuid(), 'n')",
        "DELETE FROM collections",
        "UPDATE chunks SET content = 'x'",
        "TRUNCATE chunks",
        "TRUNCATE document_versions",
        # Everything else in the application schema is closed to the worker.
        "SELECT 1 FROM users",
        "SELECT 1 FROM demo_sessions",
        "SELECT 1 FROM quota_counters",
        "SELECT 1 FROM security_audit_events",
        "SELECT 1 FROM budget_windows",
        "SELECT 1 FROM budget_reservations",
        "SELECT 1 FROM budget_reservation_scopes",
        "SELECT 1 FROM llm_usage_records",
        "SELECT 1 FROM chat_attempts",
        "SELECT 1 FROM conversations",
        "SELECT 1 FROM chat_runs",
        "SELECT 1 FROM chat_messages",
        "SELECT 1 FROM chat_run_usage",
        "UPDATE users SET id = id",
        "DELETE FROM security_audit_events",
        # No schema access beyond use of aiel, and no DDL.
        "SELECT 1 FROM aiel_migrations.alembic_version",
        "CREATE TABLE aiel.worker_probe (id integer)",
        "CREATE TABLE public.worker_probe (id integer)",
        "CREATE SCHEMA worker_probe",
        "CREATE TEMPORARY TABLE worker_probe (id integer)",
        "ALTER TABLE jobs ADD COLUMN worker_probe integer",
        "DROP TABLE jobs",
    ],
)
@pytest.mark.asyncio
async def test_the_worker_role_is_confined_to_the_queue_and_the_processing_columns(
    migrated: Config, worker_url: SecretStr, statement: str
) -> None:
    assert await _as(worker_url, statement) == INSUFFICIENT_PRIVILEGE


@pytest.mark.asyncio
async def test_the_worker_role_can_do_exactly_what_a_worker_needs(
    migrated: Config, worker_url: SecretStr, migrator_url: SecretStr
) -> None:
    version = uuid.uuid4()
    document, collection, job = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    engine = create_migration_engine(migrator_url)
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO aiel.collections (id, owner_kind, owner_id, name) "
                    "VALUES (:c, 'demo', gen_random_uuid(), 'n')"
                ),
                {"c": collection},
            )
            connection.execute(
                text(
                    "INSERT INTO aiel.documents (id, collection_id, title) "
                    "VALUES (:d, :c, 't')"
                ),
                {"d": document, "c": collection},
            )
            connection.execute(
                text(
                    "INSERT INTO aiel.document_versions (id, document_id, "
                    "version_number, storage_key, filename, media_type, size_bytes, "
                    "sha256) VALUES (:v, :d, 1, :k, 'a.pdf', 'application/pdf', 5, "
                    "decode(repeat('ab', 32), 'hex'))"
                ),
                {"v": version, "d": document, "k": uuid.uuid4().hex},
            )
            connection.execute(
                text(
                    "INSERT INTO aiel.jobs (id, kind, subject_id) "
                    "VALUES (:j, 'ingest_version', :v)"
                ),
                {"j": job, "v": version},
            )
    finally:
        engine.dispose()
    ver, jid = f"'{version}'", f"'{job}'"  # UUIDs generated by this test
    allowed = [
        "SELECT 1 FROM jobs",
        "SELECT 1 FROM collections",
        "SELECT 1 FROM documents",
        "SELECT 1 FROM document_versions",
        "SELECT 1 FROM chunks",
        f"UPDATE jobs SET status = 'running', attempts = 1, fencing_token = 1, "  # noqa: S608
        f"lease_expires_at = now(), heartbeat_at = now() WHERE id = {jid}",
        f"UPDATE document_versions SET status = 'processing' WHERE id = {ver}",  # noqa: S608
        f"UPDATE document_versions SET status = 'parsed', parsed_at = now(), "  # noqa: S608
        'page_count = 2, chunking_config = \'{"tokenizer": "cl100k_base"}\' '
        f"WHERE id = {ver}",
        f"INSERT INTO chunks (id, version_id, ordinal, content, token_count) "  # noqa: S608
        f"VALUES (gen_random_uuid(), {ver}, 0, 'text', 2)",
        f"DELETE FROM chunks WHERE version_id = {ver}",  # noqa: S608
        f"UPDATE document_versions SET status = 'failed', failure_code = 'x_code' "  # noqa: S608
        f"WHERE id = {ver}",
    ]
    for statement in allowed:
        assert await _as(worker_url, statement) is None, statement


@pytest.mark.asyncio
async def test_the_running_and_lease_constraint_holds_for_every_role(
    migrated: Config, worker_url: SecretStr, migrator_url: SecretStr
) -> None:
    job = uuid.uuid4()
    engine = create_migration_engine(migrator_url)
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO aiel.jobs (id, kind, subject_id) VALUES "
                    "(:j, 'ingest_version', gen_random_uuid())"
                ),
                {"j": job},
            )
    finally:
        engine.dispose()
    # A running job without a lease, and a lease on a job that is not running,
    # are impossible, whoever writes (the worker role holds the lease columns).
    assert (
        await _as(
            worker_url,
            f"UPDATE jobs SET status = 'running', attempts = 1 WHERE id = '{job}'",  # noqa: S608
        )
        == CHECK_VIOLATION
    )
    assert (
        await _as(
            worker_url,
            f"UPDATE jobs SET lease_expires_at = now() WHERE id = '{job}'",  # noqa: S608
        )
        == CHECK_VIOLATION
    )
