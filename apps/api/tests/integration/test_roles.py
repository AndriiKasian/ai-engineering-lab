"""Least-privilege roles of the provisioned database (Task 1.3.5).

Runs against the database provisioned by
``infra/postgres/initdb/02-provision-roles.sql`` on the disposable instance, as the
real roles: ``aiel_migrator`` (``AIEL_TEST_MIGRATION_DATABASE_URL``) and
``aiel_app`` (``AIEL_TEST_APP_DATABASE_URL``). The test-only role
``aiel_test_admin`` (``AIEL_TEST_ADMIN_DATABASE_URL``, not a superuser) only reads
the catalog; objects that test migrations create are removed by their owner,
``aiel_migrator``. No permission is verified through the test role, and no
superuser credential is used.

Repeated-provisioning tests re-run the real provisioning script in the disposable
container (``AIEL_TEST_POSTGRES_CONTAINER``) and check that it preserves
object-specific privileges set by migrations (ADR-0007).

Permission tests use temporary, test-only revisions in a copy of the migration
scripts (never in ``apps/api/migrations``). Every test starts with empty
application schemas and leaves them empty: the cleanup drops whatever the test
revisions created and the Alembic version table.
"""

import logging
import shutil
import subprocess
from collections.abc import Callable, Iterator
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy import Connection, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.infrastructure.database import (
    DatabaseSession,
    create_database,
    describe_database_error,
)
from app.infrastructure.database.migrations import (
    MigrationError,
    create_migration_engine,
)
from app.main_api import create_app
from tests.support.alembic_runner import (
    ALEMBIC_INI,
    MIGRATIONS,
    prepare_isolated_project,
    run_alembic,
)
from tests.support.disposable_postgres import (
    UnsafeTestTargetError,
    require_disposable,
)
from tests.support.identity import AUTH_SETTINGS

APP_ROLE = "aiel_app"
MIGRATOR_ROLE = "aiel_migrator"
TEST_ADMIN_ROLE = "aiel_test_admin"
APPLICATION_SCHEMA = "aiel"
VERSION_SCHEMA = "aiel_migrations"
HEAD_REVISION = "f6c9e4b2d857"
INSUFFICIENT_PRIVILEGE = "42501"
MARKER = "Synthetic-Secret-7f3a9c"
SYNTHETIC_ROLE = "aiel_it_synthetic_role"

# Test-only revisions: create, then modify, schema objects as the migration role.
CREATE_REVISION = '''"""Test only: create a table and a standalone sequence."""

from alembic import op

revision = "perm0001"
down_revision = "f6c9e4b2d857"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE TABLE aiel_it_probe ("
        "id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, "
        "label text NOT NULL)"
    )
    op.execute("CREATE SEQUENCE aiel_it_counter")


def downgrade() -> None:
    op.execute("DROP SEQUENCE aiel_it_counter")
    op.execute("DROP TABLE aiel_it_probe")
'''

MODIFY_REVISION = '''"""Test only: modify the table."""

from alembic import op

revision = "perm0002"
down_revision = "perm0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE aiel_it_probe ADD COLUMN note text")
    op.execute("CREATE INDEX ix_aiel_it_probe_label ON aiel_it_probe (label)")


def downgrade() -> None:
    op.execute("DROP INDEX ix_aiel_it_probe_label")
    op.execute("ALTER TABLE aiel_it_probe DROP COLUMN note")
'''

# Test-only revisions for repeated provisioning: objects with default privileges,
# then an object-specific restriction owned by a migration (ADR-0007), then
# objects created after provisioning ran again.
OBJECTS_REVISION = '''"""Test only: tables and sequences with default privileges."""

from alembic import op

revision = "perm0004"
down_revision = "f6c9e4b2d857"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE TABLE aiel_it_restricted (id bigint PRIMARY KEY, label text)")
    op.execute("CREATE TABLE aiel_it_open (id bigint PRIMARY KEY, label text)")
    op.execute("CREATE SEQUENCE aiel_it_restricted_seq")
    op.execute("CREATE SEQUENCE aiel_it_open_seq")


def downgrade() -> None:
    op.execute("DROP SEQUENCE aiel_it_open_seq")
    op.execute("DROP SEQUENCE aiel_it_restricted_seq")
    op.execute("DROP TABLE aiel_it_open")
    op.execute("DROP TABLE aiel_it_restricted")
'''

RESTRICT_REVISION = '''"""Test only: restrict the runtime on a table and a sequence."""

from alembic import op

revision = "perm0005"
down_revision = "perm0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("REVOKE UPDATE, DELETE ON aiel_it_restricted FROM aiel_app")
    op.execute("REVOKE ALL ON SEQUENCE aiel_it_restricted_seq FROM aiel_app")


def downgrade() -> None:
    op.execute("GRANT USAGE, SELECT ON SEQUENCE aiel_it_restricted_seq TO aiel_app")
    op.execute("GRANT UPDATE, DELETE ON aiel_it_restricted TO aiel_app")
'''

LATER_REVISION = '''"""Test only: objects created after provisioning ran again."""

from alembic import op

revision = "perm0006"
down_revision = "perm0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE TABLE aiel_it_later (id bigint PRIMARY KEY, label text)")
    op.execute("CREATE SEQUENCE aiel_it_later_seq")


def downgrade() -> None:
    op.execute("DROP SEQUENCE aiel_it_later_seq")
    op.execute("DROP TABLE aiel_it_later")
'''

# Test only: a migration that attempts an administrative operation.
ADMINISTRATIVE_REVISION = f'''"""Test only: attempts to create a role."""

from alembic import op

revision = "perm0003"
down_revision = "f6c9e4b2d857"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE TABLE aiel_it_partial (id integer)")
    op.execute("CREATE ROLE {SYNTHETIC_ROLE}")


def downgrade() -> None:
    pass
'''


# --- helpers -------------------------------------------------------------------


def _query(url: SecretStr, sql: str, **parameters: object) -> list[tuple[object, ...]]:
    engine = create_migration_engine(url)
    try:
        with engine.connect() as connection:
            result = connection.execute(text(sql), parameters)
            return [tuple(row) for row in result]
    finally:
        engine.dispose()


def _scalar(url: SecretStr, sql: str, **parameters: object) -> object:
    rows = _query(url, sql, **parameters)
    assert len(rows) == 1
    return rows[0][0]


def _execute(url: SecretStr, *statements: str) -> None:
    engine = create_migration_engine(url)
    try:
        with engine.begin() as connection:
            for statement in statements:
                connection.execute(text(statement))
    finally:
        engine.dispose()


def _sqlstate(error: DBAPIError) -> object:
    return getattr(error.orig, "sqlstate", None)


def _assert_denied(url: SecretStr, statement: str) -> None:
    """Run one statement in autocommit mode and require a privilege error.

    Autocommit, because some statements (``CREATE DATABASE``, ``ALTER SYSTEM``)
    are rejected inside a transaction block before privileges are checked.
    """
    engine = create_migration_engine(url).execution_options(
        isolation_level="AUTOCOMMIT"
    )
    try:
        with pytest.raises(DBAPIError) as caught, engine.connect() as connection:
            connection.execute(text(statement))
    finally:
        engine.dispose()
    assert _sqlstate(caught.value) == INSUFFICIENT_PRIVILEGE, describe_database_error(
        caught.value
    )


def _schema_objects(admin_url: SecretStr) -> list[tuple[object, ...]]:
    return _query(
        admin_url,
        "SELECT n.nspname, c.relname, c.relkind FROM pg_class c "
        "JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname IN ('aiel', 'aiel_migrations') ORDER BY 1, 2",
    )


def _execute_as_owner(statement: str, urls: tuple[SecretStr, ...]) -> None:
    """Run a cleanup statement as the first role that owns the object.

    Test migrations create objects as ``aiel_migrator``; a failing negative test
    may have created one as another role. No role here can drop another role's
    objects, so each is tried in turn. Anything left fails the emptiness check.
    """
    for url in urls:
        try:
            _execute(url, statement)
        except DBAPIError:
            continue
        return


def _drop_schema_objects(admin_url: SecretStr, owners: tuple[SecretStr, ...]) -> None:
    drops = _query(
        admin_url,
        "SELECT format('DROP %s IF EXISTS %I.%I CASCADE', "
        "CASE c.relkind WHEN 'v' THEN 'VIEW' WHEN 'm' THEN 'MATERIALIZED VIEW' "
        "WHEN 'S' THEN 'SEQUENCE' ELSE 'TABLE' END, n.nspname, c.relname) "
        "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE (n.nspname IN ('aiel', 'aiel_migrations') "
        "OR (n.nspname = 'public' AND c.relname = 'aiel_it_denied')) "
        "AND c.relkind IN ('r', 'p', 'v', 'm', 'S', 'f') "
        "ORDER BY c.relkind = 'S'",
    )
    for (statement,) in drops:
        _execute_as_owner(str(statement), owners)


# Objects other than relations that the negative tests try to create (relations
# are removed by ``_drop_schema_objects``). They exist only if a privilege check
# failed; removing them keeps a failing test from affecting the next ones.
_DENIED_OBJECT_CLEANUP = (
    "DROP FUNCTION IF EXISTS aiel.aiel_it_denied()",
    "DROP SCHEMA IF EXISTS aiel_it_denied CASCADE",
    "DROP EXTENSION IF EXISTS pg_trgm",
    "DROP DATABASE IF EXISTS aiel_it_denied",
    f"DROP ROLE IF EXISTS {SYNTHETIC_ROLE}",
)


def _drop_denied_objects(owners: tuple[SecretStr, ...]) -> None:
    """Best effort: these objects exist only if a privilege check already failed.

    Each is dropped by the role that could have created it. Leftovers outside the
    application schemas (for example a role) disappear with the disposable
    project, and the failing test has already reported the problem.
    """
    for statement in _DENIED_OBJECT_CLEANUP:
        for url in owners:
            engine = create_migration_engine(url).execution_options(
                isolation_level="AUTOCOMMIT"
            )
            try:
                with engine.connect() as connection:
                    connection.execute(text(statement))
            except DBAPIError:
                continue
            finally:
                engine.dispose()
            break


def _config(script_location: Path) -> Config:
    config = Config(str(ALEMBIC_INI))
    config.attributes["configure_logging"] = False
    config.set_main_option("script_location", str(script_location))
    return config


_VERSION_QUERY = "SELECT version_num FROM aiel_migrations.alembic_version"


def _versions(url: SecretStr) -> list[str]:
    return [
        str(row[0])
        for row in _query(
            url, "SELECT version_num FROM aiel_migrations.alembic_version"
        )
    ]


# --- fixtures ------------------------------------------------------------------


@pytest.fixture(autouse=True)
def empty_application_schemas(
    admin_url: SecretStr, migrator_url: SecretStr, app_url: SecretStr
) -> Iterator[None]:
    """Require empty application schemas before the test; empty them afterwards.

    A negative test whose privilege check fails may leave the object it should
    not have been able to create; the cleanup removes it, but the test itself
    fails first.
    """
    assert _schema_objects(admin_url) == [], "application schemas are not empty"
    try:
        yield
    finally:
        owners = (migrator_url, app_url)
        _drop_schema_objects(admin_url, owners)
        _drop_denied_objects((migrator_url, app_url, admin_url))
        assert _schema_objects(admin_url) == []


@pytest.fixture
def scripts(tmp_path: Path) -> Path:
    """A writable copy of the migration scripts for test-only revisions."""
    target = tmp_path / "migrations"
    shutil.copytree(MIGRATIONS, target, ignore=shutil.ignore_patterns("__pycache__"))
    return target


@pytest.fixture
def as_migrator(monkeypatch: pytest.MonkeyPatch, migrator_url: SecretStr) -> SecretStr:
    monkeypatch.setenv("AIEL_MIGRATION_DATABASE_URL", migrator_url.get_secret_value())
    return migrator_url


@pytest.fixture
def probe_schema(as_migrator: SecretStr, scripts: Path) -> Iterator[Config]:
    """Apply the baseline and both test-only revisions as the migration role."""
    versions = scripts / "versions"
    (versions / "20990101_perm0001_create.py").write_text(CREATE_REVISION, "utf-8")
    (versions / "20990102_perm0002_modify.py").write_text(MODIFY_REVISION, "utf-8")
    config = _config(scripts)
    command.upgrade(config, "head")
    yield config
    command.downgrade(config, "base")


# --- roles, ownership and PUBLIC -------------------------------------------------


def test_roles_have_no_administrative_attributes(admin_url: SecretStr) -> None:
    rows = _query(
        admin_url,
        "SELECT rolname, rolcanlogin, rolsuper, rolcreaterole, rolcreatedb, "
        "rolreplication, rolbypassrls FROM pg_roles "
        "WHERE rolname IN ('aiel_app', 'aiel_migrator') ORDER BY rolname",
    )

    assert rows == [
        (APP_ROLE, True, False, False, False, False, False),
        (MIGRATOR_ROLE, True, False, False, False, False, False),
    ]


def test_roles_inherit_nothing_and_have_no_members(admin_url: SecretStr) -> None:
    rows = _query(
        admin_url,
        "SELECT roleid::regrole::text, member::regrole::text FROM pg_auth_members "
        "WHERE member IN ('aiel_app'::regrole, 'aiel_migrator'::regrole) "
        "OR roleid IN ('aiel_app'::regrole, 'aiel_migrator'::regrole)",
    )
    reachable = _query(
        admin_url,
        "SELECT r.rolname FROM pg_roles r WHERE r.rolname <> 'aiel_app' "
        "AND pg_has_role('aiel_app', r.oid, 'USAGE')",
    )

    assert rows == []
    assert reachable == []


def _bootstrap_role(url: SecretStr) -> str:
    """The image's bootstrap superuser: the owner of the test database."""
    owner, superuser = _query(
        url,
        "SELECT r.rolname, r.rolsuper FROM pg_database d "
        "JOIN pg_roles r ON r.oid = d.datdba WHERE d.datname = current_database()",
    )[0]
    assert superuser is True
    assert owner not in (APP_ROLE, MIGRATOR_ROLE, TEST_ADMIN_ROLE)
    return str(owner)


def test_schema_and_database_ownership(admin_url: SecretStr) -> None:
    bootstrap = _bootstrap_role(admin_url)
    schemas = _query(
        admin_url,
        "SELECT nspname, nspowner::regrole::text FROM pg_namespace "
        "WHERE nspname IN ('aiel', 'aiel_migrations', 'public') ORDER BY 1",
    )
    database_owner = _scalar(
        admin_url,
        "SELECT datdba::regrole::text FROM pg_database "
        "WHERE datname = current_database()",
    )
    extension = _query(
        admin_url,
        "SELECT n.nspname, e.extowner::regrole::text FROM pg_extension e "
        "JOIN pg_namespace n ON n.oid = e.extnamespace WHERE e.extname = 'vector'",
    )

    assert schemas == [
        (APPLICATION_SCHEMA, MIGRATOR_ROLE),
        (VERSION_SCHEMA, MIGRATOR_ROLE),
        ("public", "pg_database_owner"),
    ]
    assert database_owner == bootstrap
    # pgvector initialization is preserved and stays with the bootstrap role.
    assert extension == [("public", bootstrap)]


def test_runtime_role_owns_no_object(admin_url: SecretStr) -> None:
    owned = _query(
        admin_url,
        "SELECT classid::regclass::text, objid FROM pg_shdepend "
        "WHERE refclassid = 'pg_authid'::regclass "
        "AND refobjid = 'aiel_app'::regrole AND deptype = 'o'",
    )

    assert owned == []


def test_public_has_no_privileges_on_the_database_or_application_schemas(
    admin_url: SecretStr,
) -> None:
    # Grantee 0 is PUBLIC in aclexplode.
    database_public = _query(
        admin_url,
        "SELECT a.privilege_type FROM pg_database d, aclexplode(d.datacl) a "
        "WHERE d.datname = current_database() AND a.grantee = 0",
    )
    schema_public = _query(
        admin_url,
        "SELECT n.nspname, a.privilege_type FROM pg_namespace n, "
        "aclexplode(n.nspacl) a WHERE a.grantee = 0 "
        "AND n.nspname IN ('aiel', 'aiel_migrations', 'public') ORDER BY 1, 2",
    )
    other_databases = _query(
        admin_url,
        "SELECT d.datname, a.privilege_type FROM pg_database d, "
        "aclexplode(d.datacl) a WHERE a.grantee = 0 AND d.datallowconn",
    )

    assert database_public == []
    # PUBLIC keeps only USAGE on public (PostgreSQL 15+ default), for extension types.
    assert schema_public == [("public", "USAGE")]
    assert other_databases == []


@pytest.mark.parametrize("role", [APP_ROLE, MIGRATOR_ROLE])
def test_effective_database_and_schema_privileges(
    admin_url: SecretStr, role: str
) -> None:
    row = _query(
        admin_url,
        "SELECT has_database_privilege(:role, current_database(), 'CONNECT'), "
        "has_database_privilege(:role, current_database(), 'CREATE'), "
        "has_database_privilege(:role, current_database(), 'TEMPORARY'), "
        "has_schema_privilege(:role, 'public', 'CREATE'), "
        "has_schema_privilege(:role, 'aiel', 'USAGE'), "
        "has_schema_privilege(:role, 'aiel', 'CREATE'), "
        "has_schema_privilege(:role, 'aiel_migrations', 'USAGE'), "
        "has_database_privilege(:role, 'postgres', 'CONNECT')",
        role=role,
    )[0]

    migrator = role == MIGRATOR_ROLE
    assert row == (True, False, False, False, True, migrator, migrator, False)


def test_default_privileges_policy(admin_url: SecretStr) -> None:
    rows = _query(
        admin_url,
        "SELECT d.defaclrole::regrole::text, coalesce(n.nspname, '-'), "
        "d.defaclobjtype, d.defaclacl::text FROM pg_default_acl d "
        "LEFT JOIN pg_namespace n ON n.oid = d.defaclnamespace ORDER BY 2, 3",
    )

    assert rows == [
        # Global: functions of aiel_migrator are not executable by PUBLIC.
        (MIGRATOR_ROLE, "-", "f", "{aiel_migrator=X/aiel_migrator}"),
        # Sequences: USAGE and SELECT; tables: SELECT, INSERT, UPDATE, DELETE.
        (MIGRATOR_ROLE, APPLICATION_SCHEMA, "S", "{aiel_app=rU/aiel_migrator}"),
        (MIGRATOR_ROLE, APPLICATION_SCHEMA, "r", "{aiel_app=arwd/aiel_migrator}"),
    ]


# --- connections -----------------------------------------------------------------


@pytest.mark.parametrize("role", [APP_ROLE, MIGRATOR_ROLE])
def test_each_role_connects_with_the_provisioned_settings(
    app_url: SecretStr, migrator_url: SecretStr, role: str
) -> None:
    url = app_url if role == APP_ROLE else migrator_url

    row = _query(
        url,
        "SELECT current_user, session_user, current_schema(), "
        "current_setting('search_path'), current_setting('statement_timeout'), "
        "current_setting('is_superuser')",
    )[0]

    assert row == (role, role, APPLICATION_SCHEMA, "aiel, public", "30s", "off")


@pytest.mark.parametrize("role", [APP_ROLE, MIGRATOR_ROLE])
def test_roles_cannot_connect_to_other_databases(
    app_url: SecretStr, migrator_url: SecretStr, role: str
) -> None:
    url = app_url if role == APP_ROLE else migrator_url
    other = SecretStr(
        make_url(url.get_secret_value())
        .set(database="postgres")
        .render_as_string(hide_password=False)
    )

    with pytest.raises(OperationalError) as caught:
        _query(other, "SELECT 1")

    assert "permission denied for database" in str(caught.value.orig)


# --- migrations as aiel_migrator ----------------------------------------------------


def test_migrator_applies_the_migrations_without_drift(
    as_migrator: SecretStr, scripts: Path, admin_url: SecretStr
) -> None:
    config = _config(scripts)

    command.upgrade(config, "head")
    command.check(config)  # raises on drift

    assert _versions(as_migrator) == [HEAD_REVISION]
    assert _schema_objects(admin_url) == [
        (APPLICATION_SCHEMA, "budget_reservation_scopes", "r"),
        (APPLICATION_SCHEMA, "budget_reservations", "r"),
        (APPLICATION_SCHEMA, "budget_windows", "r"),
        (APPLICATION_SCHEMA, "chat_attempts", "r"),
        (APPLICATION_SCHEMA, "chat_messages", "r"),
        (APPLICATION_SCHEMA, "chat_run_usage", "v"),
        (APPLICATION_SCHEMA, "chat_runs", "r"),
        (APPLICATION_SCHEMA, "chunks", "r"),
        (APPLICATION_SCHEMA, "collections", "r"),
        (APPLICATION_SCHEMA, "conversations", "r"),
        (APPLICATION_SCHEMA, "demo_sessions", "r"),
        (APPLICATION_SCHEMA, "document_versions", "r"),
        (APPLICATION_SCHEMA, "documents", "r"),
        (APPLICATION_SCHEMA, "ix_collections_owner_created", "i"),
        (APPLICATION_SCHEMA, "ix_conversations_owner_created", "i"),
        (APPLICATION_SCHEMA, "ix_documents_collection_created", "i"),
        (APPLICATION_SCHEMA, "ix_jobs_claimable", "i"),
        (APPLICATION_SCHEMA, "ix_jobs_lease_expiry", "i"),
        (APPLICATION_SCHEMA, "jobs", "r"),
        (APPLICATION_SCHEMA, "llm_usage_records", "r"),
        (APPLICATION_SCHEMA, "pk_budget_reservation_scopes", "i"),
        (APPLICATION_SCHEMA, "pk_budget_reservations", "i"),
        (APPLICATION_SCHEMA, "pk_budget_windows", "i"),
        (APPLICATION_SCHEMA, "pk_chat_attempts", "i"),
        (APPLICATION_SCHEMA, "pk_chat_messages", "i"),
        (APPLICATION_SCHEMA, "pk_chat_runs", "i"),
        (APPLICATION_SCHEMA, "pk_chunks", "i"),
        (APPLICATION_SCHEMA, "pk_collections", "i"),
        (APPLICATION_SCHEMA, "pk_conversations", "i"),
        (APPLICATION_SCHEMA, "pk_demo_sessions", "i"),
        (APPLICATION_SCHEMA, "pk_document_versions", "i"),
        (APPLICATION_SCHEMA, "pk_documents", "i"),
        (APPLICATION_SCHEMA, "pk_jobs", "i"),
        (APPLICATION_SCHEMA, "pk_llm_usage_records", "i"),
        (APPLICATION_SCHEMA, "pk_quota_counters", "i"),
        (APPLICATION_SCHEMA, "pk_security_audit_events", "i"),
        (APPLICATION_SCHEMA, "pk_users", "i"),
        (APPLICATION_SCHEMA, "quota_counters", "r"),
        (APPLICATION_SCHEMA, "security_audit_events", "r"),
        (APPLICATION_SCHEMA, "uq_budget_reservations_attempt_id", "i"),
        (APPLICATION_SCHEMA, "uq_chat_attempts_reservation_id", "i"),
        (APPLICATION_SCHEMA, "uq_chat_attempts_run_id_attempt_number", "i"),
        (APPLICATION_SCHEMA, "uq_chat_messages_conversation_id_position", "i"),
        (APPLICATION_SCHEMA, "uq_chat_messages_run_id_role", "i"),
        (APPLICATION_SCHEMA, "uq_chat_runs_conversation_id_client_request_id", "i"),
        (APPLICATION_SCHEMA, "uq_chat_runs_id_conversation_id", "i"),
        (APPLICATION_SCHEMA, "uq_chat_runs_one_active_per_conversation", "i"),
        (APPLICATION_SCHEMA, "uq_chunks_version_id_ordinal", "i"),
        (APPLICATION_SCHEMA, "uq_demo_sessions_token_hash", "i"),
        (APPLICATION_SCHEMA, "uq_document_versions_document_id_id", "i"),
        (APPLICATION_SCHEMA, "uq_document_versions_document_id_version_number", "i"),
        (APPLICATION_SCHEMA, "uq_document_versions_storage_key", "i"),
        (APPLICATION_SCHEMA, "uq_jobs_kind_subject", "i"),
        (APPLICATION_SCHEMA, "uq_jobs_one_active_without_subject", "i"),
        (APPLICATION_SCHEMA, "uq_llm_usage_records_attempt_id_source", "i"),
        (APPLICATION_SCHEMA, "uq_users_issuer_subject", "i"),
        (APPLICATION_SCHEMA, "users", "r"),
        (VERSION_SCHEMA, "alembic_version", "r"),
        (VERSION_SCHEMA, "alembic_version_pkc", "i"),
    ]
    owner = _scalar(
        admin_url,
        "SELECT tableowner FROM pg_tables WHERE schemaname = 'aiel_migrations' "
        "AND tablename = 'alembic_version'",
    )
    assert owner == MIGRATOR_ROLE
    command.downgrade(config, "base")
    assert _versions(as_migrator) == []


def test_migrator_creates_and_modifies_schema_objects(
    probe_schema: Config, admin_url: SecretStr, as_migrator: SecretStr
) -> None:
    objects = _query(
        admin_url,
        "SELECT c.relname, c.relkind, c.relowner::regrole::text FROM pg_class c "
        "JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = 'aiel' ORDER BY 1",
    )
    # information_schema lists only columns the caller has privileges on.
    columns = _query(
        as_migrator,
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = 'aiel' AND table_name = 'aiel_it_probe' "
        "ORDER BY ordinal_position",
    )

    assert _versions(as_migrator) == ["perm0002"]
    assert objects == [
        ("aiel_it_counter", "S", MIGRATOR_ROLE),
        ("aiel_it_probe", "r", MIGRATOR_ROLE),
        ("aiel_it_probe_id_seq", "S", MIGRATOR_ROLE),
        ("aiel_it_probe_pkey", "i", MIGRATOR_ROLE),
        ("budget_reservation_scopes", "r", MIGRATOR_ROLE),
        ("budget_reservations", "r", MIGRATOR_ROLE),
        ("budget_windows", "r", MIGRATOR_ROLE),
        ("chat_attempts", "r", MIGRATOR_ROLE),
        ("chat_messages", "r", MIGRATOR_ROLE),
        ("chat_run_usage", "v", MIGRATOR_ROLE),
        ("chat_runs", "r", MIGRATOR_ROLE),
        ("chunks", "r", MIGRATOR_ROLE),
        ("collections", "r", MIGRATOR_ROLE),
        ("conversations", "r", MIGRATOR_ROLE),
        ("demo_sessions", "r", MIGRATOR_ROLE),
        ("document_versions", "r", MIGRATOR_ROLE),
        ("documents", "r", MIGRATOR_ROLE),
        ("ix_aiel_it_probe_label", "i", MIGRATOR_ROLE),
        ("ix_collections_owner_created", "i", MIGRATOR_ROLE),
        ("ix_conversations_owner_created", "i", MIGRATOR_ROLE),
        ("ix_documents_collection_created", "i", MIGRATOR_ROLE),
        ("ix_jobs_claimable", "i", MIGRATOR_ROLE),
        ("ix_jobs_lease_expiry", "i", MIGRATOR_ROLE),
        ("jobs", "r", MIGRATOR_ROLE),
        ("llm_usage_records", "r", MIGRATOR_ROLE),
        ("pk_budget_reservation_scopes", "i", MIGRATOR_ROLE),
        ("pk_budget_reservations", "i", MIGRATOR_ROLE),
        ("pk_budget_windows", "i", MIGRATOR_ROLE),
        ("pk_chat_attempts", "i", MIGRATOR_ROLE),
        ("pk_chat_messages", "i", MIGRATOR_ROLE),
        ("pk_chat_runs", "i", MIGRATOR_ROLE),
        ("pk_chunks", "i", MIGRATOR_ROLE),
        ("pk_collections", "i", MIGRATOR_ROLE),
        ("pk_conversations", "i", MIGRATOR_ROLE),
        ("pk_demo_sessions", "i", MIGRATOR_ROLE),
        ("pk_document_versions", "i", MIGRATOR_ROLE),
        ("pk_documents", "i", MIGRATOR_ROLE),
        ("pk_jobs", "i", MIGRATOR_ROLE),
        ("pk_llm_usage_records", "i", MIGRATOR_ROLE),
        ("pk_quota_counters", "i", MIGRATOR_ROLE),
        ("pk_security_audit_events", "i", MIGRATOR_ROLE),
        ("pk_users", "i", MIGRATOR_ROLE),
        ("quota_counters", "r", MIGRATOR_ROLE),
        ("security_audit_events", "r", MIGRATOR_ROLE),
        ("uq_budget_reservations_attempt_id", "i", MIGRATOR_ROLE),
        ("uq_chat_attempts_reservation_id", "i", MIGRATOR_ROLE),
        ("uq_chat_attempts_run_id_attempt_number", "i", MIGRATOR_ROLE),
        ("uq_chat_messages_conversation_id_position", "i", MIGRATOR_ROLE),
        ("uq_chat_messages_run_id_role", "i", MIGRATOR_ROLE),
        ("uq_chat_runs_conversation_id_client_request_id", "i", MIGRATOR_ROLE),
        ("uq_chat_runs_id_conversation_id", "i", MIGRATOR_ROLE),
        ("uq_chat_runs_one_active_per_conversation", "i", MIGRATOR_ROLE),
        ("uq_chunks_version_id_ordinal", "i", MIGRATOR_ROLE),
        ("uq_demo_sessions_token_hash", "i", MIGRATOR_ROLE),
        ("uq_document_versions_document_id_id", "i", MIGRATOR_ROLE),
        ("uq_document_versions_document_id_version_number", "i", MIGRATOR_ROLE),
        ("uq_document_versions_storage_key", "i", MIGRATOR_ROLE),
        ("uq_jobs_kind_subject", "i", MIGRATOR_ROLE),
        ("uq_jobs_one_active_without_subject", "i", MIGRATOR_ROLE),
        ("uq_llm_usage_records_attempt_id_source", "i", MIGRATOR_ROLE),
        ("uq_users_issuer_subject", "i", MIGRATOR_ROLE),
        ("users", "r", MIGRATOR_ROLE),
    ]
    assert columns == [("id",), ("label",), ("note",)]

    command.downgrade(probe_schema, "perm0001")
    assert _versions(as_migrator) == ["perm0001"]
    command.upgrade(probe_schema, "head")
    assert _versions(as_migrator) == ["perm0002"]


MIGRATOR_DENIED = [
    pytest.param("CREATE SCHEMA aiel_it_denied", id="create-schema"),
    pytest.param(
        "CREATE TABLE public.aiel_it_denied (id integer)", id="table-in-public"
    ),
    pytest.param("CREATE TEMPORARY TABLE aiel_it_denied (id integer)", id="temporary"),
    pytest.param("CREATE EXTENSION pg_trgm", id="create-extension"),
    pytest.param("DROP EXTENSION vector", id="drop-extension"),
    pytest.param("DROP SCHEMA public", id="drop-public"),
]

ADMINISTRATIVE_DENIED = [
    pytest.param(f"CREATE ROLE {SYNTHETIC_ROLE}", id="create-role"),
    pytest.param("CREATE DATABASE aiel_it_denied", id="create-database"),
    pytest.param("ALTER SYSTEM SET work_mem = '8MB'", id="alter-system"),
    pytest.param("SELECT pg_read_file('postgresql.conf')", id="read-server-file"),
    pytest.param("COPY (SELECT 1) TO PROGRAM 'true'", id="copy-to-program"),
    pytest.param("SELECT rolpassword FROM pg_authid", id="read-pg-authid"),
    pytest.param("SELECT pg_reload_conf()", id="reload-configuration"),
]


@pytest.mark.parametrize("statement", MIGRATOR_DENIED + ADMINISTRATIVE_DENIED)
def test_migrator_is_denied_administrative_operations(
    migrator_url: SecretStr, statement: str
) -> None:
    _assert_denied(migrator_url, statement)


@pytest.mark.parametrize(
    "statement",
    [
        pytest.param("SET ROLE aiel_app", id="set-role-app"),
        pytest.param("ALTER ROLE aiel_app NOLOGIN", id="alter-app-role"),
        pytest.param("GRANT aiel_migrator TO aiel_app", id="grant-membership"),
    ],
)
def test_migrator_cannot_act_on_other_roles(
    migrator_url: SecretStr, statement: str
) -> None:
    _assert_denied(migrator_url, statement)


def test_administrative_migration_fails_sanitized_and_rolls_back(
    as_migrator: SecretStr, scripts: Path, admin_url: SecretStr
) -> None:
    versions = scripts / "versions"
    (versions / "20990103_perm0003_admin.py").write_text(
        ADMINISTRATIVE_REVISION, "utf-8"
    )
    config = _config(scripts)

    with pytest.raises(MigrationError) as caught:
        command.upgrade(config, "head")

    assert str(caught.value) == (
        "Migration failed with a database error: sqlalchemy.exc.ProgrammingError "
        "driver=psycopg.errors.InsufficientPrivilege sqlstate=42501"
    )
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None
    for value in (SYNTHETIC_ROLE, MIGRATOR_ROLE, as_migrator.get_secret_value()):
        assert value not in str(caught.value)
    # One transaction per run: neither the version table, the earlier revisions
    # nor the partial table remains.
    assert _schema_objects(admin_url) == []


def test_cli_migrations_with_the_migration_role(
    tmp_path: Path, migrator_url: SecretStr
) -> None:
    prepare_isolated_project(tmp_path)
    environment = {"AIEL_MIGRATION_DATABASE_URL": migrator_url.get_secret_value()}
    password = make_url(migrator_url.get_secret_value()).password
    assert password

    upgrade = run_alembic(tmp_path, ["upgrade", "head"], environment)
    check = run_alembic(tmp_path, ["check"], environment)
    current = run_alembic(tmp_path, ["current"], environment)
    downgrade = run_alembic(tmp_path, ["downgrade", "base"], environment)

    for result in (upgrade, check, current, downgrade):
        assert result.returncode == 0, result.stdout
        assert password not in result.stdout
    assert "No new upgrade operations detected." in check.stdout
    assert f"{HEAD_REVISION} (head)" in current.stdout


def test_cli_wrong_migrator_password_is_sanitized(
    tmp_path: Path, migrator_url: SecretStr
) -> None:
    prepare_isolated_project(tmp_path)
    wrong = (
        make_url(migrator_url.get_secret_value())
        .set(password=MARKER)
        .render_as_string(hide_password=False)
    )

    result = run_alembic(
        tmp_path, ["upgrade", "head"], {"AIEL_MIGRATION_DATABASE_URL": wrong}
    )

    assert result.returncode != 0
    assert "FAILED: Migration failed with a database error: " in result.stdout
    assert "Traceback" not in result.stdout
    for value in (MARKER, MIGRATOR_ROLE, wrong):
        assert value not in result.stdout


# --- runtime as aiel_app ----------------------------------------------------------


@pytest.mark.asyncio
async def test_runtime_reads_and_writes_tables_created_by_migrations(
    probe_schema: Config, app_url: SecretStr
) -> None:
    database = create_database(app_url)
    try:
        async with database.session_factory() as session, session.begin():
            inserted = await session.execute(
                text("INSERT INTO aiel_it_probe (label) VALUES ('alpha') RETURNING id")
            )
            identifier = inserted.scalar_one()
            await session.execute(
                text("UPDATE aiel_it_probe SET note = 'n' WHERE id = :id"),
                {"id": identifier},
            )
            counter = await session.execute(text("SELECT nextval('aiel_it_counter')"))
            assert counter.scalar_one() == 1
        async with database.session_factory() as session, session.begin():
            rows = (
                await session.execute(text("SELECT label, note FROM aiel_it_probe"))
            ).all()
            await session.execute(text("DELETE FROM aiel_it_probe"))
        assert [tuple(row) for row in rows] == [("alpha", "n")]
    finally:
        await database.dispose()


async def _insert_then_fail(session: AsyncSession, label: str) -> None:
    async with session.begin():
        await session.execute(
            text("INSERT INTO aiel_it_probe (label) VALUES (:label)"), {"label": label}
        )
        raise RuntimeError("abort the unit of work")


@pytest.mark.asyncio
async def test_runtime_transactions_commit_and_roll_back(
    probe_schema: Config, app_url: SecretStr
) -> None:
    database = create_database(app_url)
    try:
        async with database.session_factory() as session:
            async with session.begin():
                await session.execute(
                    text("INSERT INTO aiel_it_probe (label) VALUES ('kept')")
                )
            with pytest.raises(RuntimeError, match="abort the unit of work"):
                await _insert_then_fail(session, "discarded")
        async with database.session_factory() as session:
            labels = (
                await session.execute(text("SELECT label FROM aiel_it_probe"))
            ).scalars()
            assert list(labels) == ["kept"]
    finally:
        await database.dispose()


RUNTIME_DENIED = [
    pytest.param("CREATE TABLE aiel_it_denied (id integer)", id="create-table"),
    pytest.param(
        "CREATE TABLE public.aiel_it_denied (id integer)", id="table-in-public"
    ),
    pytest.param("CREATE TEMPORARY TABLE aiel_it_denied (id integer)", id="temporary"),
    pytest.param("CREATE SCHEMA aiel_it_denied", id="create-schema"),
    pytest.param("CREATE VIEW aiel_it_denied AS SELECT 1", id="create-view"),
    pytest.param(
        "CREATE FUNCTION aiel_it_denied() RETURNS integer LANGUAGE sql AS 'SELECT 1'",
        id="create-function",
    ),
    pytest.param("ALTER TABLE aiel_it_probe ADD COLUMN extra text", id="alter-table"),
    pytest.param("DROP TABLE aiel_it_probe", id="drop-table"),
    pytest.param("TRUNCATE aiel_it_probe", id="truncate"),
    pytest.param("CREATE INDEX aiel_it_denied ON aiel_it_probe (note)", id="index"),
    pytest.param("SELECT setval('aiel_it_counter', 100)", id="setval"),
    pytest.param("CREATE EXTENSION pg_trgm", id="create-extension"),
    pytest.param("DROP EXTENSION vector", id="drop-extension"),
]

HISTORY_DENIED = [
    pytest.param("SELECT version_num FROM aiel_migrations.alembic_version", id="read"),
    pytest.param(
        "INSERT INTO aiel_migrations.alembic_version VALUES ('x')", id="insert"
    ),
    pytest.param(
        "UPDATE aiel_migrations.alembic_version SET version_num = 'x'", id="update"
    ),
    pytest.param("DELETE FROM aiel_migrations.alembic_version", id="delete"),
    pytest.param("DROP TABLE aiel_migrations.alembic_version", id="drop"),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("statement", RUNTIME_DENIED + HISTORY_DENIED)
async def test_runtime_cannot_change_the_schema_or_migration_history(
    probe_schema: Config, app_url: SecretStr, statement: str
) -> None:
    database = create_database(app_url)
    try:
        with pytest.raises(DBAPIError) as caught:
            async with database.session_factory() as session, session.begin():
                await session.execute(text(statement))
    finally:
        await database.dispose()

    assert _sqlstate(caught.value) == INSUFFICIENT_PRIVILEGE, describe_database_error(
        caught.value
    )


@pytest.mark.parametrize(
    "statement",
    [
        *ADMINISTRATIVE_DENIED,
        pytest.param("SET ROLE aiel_migrator", id="set-role-migrator"),
        pytest.param("ALTER ROLE aiel_migrator NOLOGIN", id="alter-migrator-role"),
        pytest.param("GRANT aiel_migrator TO aiel_app", id="grant-membership"),
    ],
)
def test_runtime_is_denied_administrative_operations(
    app_url: SecretStr, statement: str
) -> None:
    _assert_denied(app_url, statement)


@pytest.mark.parametrize("role", [APP_ROLE, MIGRATOR_ROLE])
def test_roles_cannot_terminate_other_sessions(
    admin_url: SecretStr, app_url: SecretStr, migrator_url: SecretStr, role: str
) -> None:
    url = app_url if role == APP_ROLE else migrator_url
    admin = create_migration_engine(admin_url)
    try:
        with admin.connect() as connection:
            pid = connection.execute(text("SELECT pg_backend_pid()")).scalar_one()
            _assert_denied(url, f"SELECT pg_terminate_backend({int(pid)})")
            still_alive = connection.execute(text("SELECT 1")).scalar_one()
    finally:
        admin.dispose()

    assert still_alive == 1


def test_runtime_bootstrap_role_cannot_be_assumed(
    app_url: SecretStr, admin_url: SecretStr
) -> None:
    bootstrap = _bootstrap_role(admin_url)
    engine = create_migration_engine(app_url)
    try:
        with pytest.raises(DBAPIError) as caught, engine.connect() as connection:
            _set_role(connection, bootstrap)
    finally:
        engine.dispose()

    assert _sqlstate(caught.value) == INSUFFICIENT_PRIVILEGE


def _set_role(connection: Connection, role: str) -> None:
    quoted = connection.dialect.identifier_preparer.quote(role)
    connection.execute(text(f"SET ROLE {quoted}"))


# --- repeated provisioning preserves object-specific privileges (ADR-0007) --------

TABLE_PRIVILEGES = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES")
SEQUENCE_PRIVILEGES = ("USAGE", "SELECT", "UPDATE")


# Privilege checks name objects as ``aiel.<name>``. Resolving such a name needs
# USAGE on the schema, which only the roles under test have, so these read-only
# checks run as the schema owner ``aiel_migrator``.


def _table_privileges(owner_url: SecretStr, table: str) -> dict[str, bool]:
    columns = ", ".join(
        f"has_table_privilege('aiel_app', :name, '{privilege}')"
        for privilege in TABLE_PRIVILEGES
    )
    row = _query(owner_url, f"SELECT {columns}", name=f"aiel.{table}")[0]
    return dict(zip(TABLE_PRIVILEGES, (bool(value) for value in row), strict=True))


def _sequence_privileges(owner_url: SecretStr, sequence: str) -> dict[str, bool]:
    columns = ", ".join(
        f"has_sequence_privilege('aiel_app', :name, '{privilege}')"
        for privilege in SEQUENCE_PRIVILEGES
    )
    row = _query(owner_url, f"SELECT {columns}", name=f"aiel.{sequence}")[0]
    return dict(zip(SEQUENCE_PRIVILEGES, (bool(value) for value in row), strict=True))


def _acls(admin_url: SecretStr) -> list[tuple[object, ...]]:
    return _query(
        admin_url,
        "SELECT c.relname, c.relacl::text FROM pg_class c "
        "JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = 'aiel' AND c.relkind IN ('r', 'S') ORDER BY 1",
    )


DEFAULT_TABLE = {
    "SELECT": True,
    "INSERT": True,
    "UPDATE": True,
    "DELETE": True,
    "TRUNCATE": False,
    "REFERENCES": False,
}
RESTRICTED_TABLE = DEFAULT_TABLE | {"UPDATE": False, "DELETE": False}
DEFAULT_SEQUENCE = {"USAGE": True, "SELECT": True, "UPDATE": False}
RESTRICTED_SEQUENCE = {"USAGE": False, "SELECT": False, "UPDATE": False}


@pytest.fixture
def reprovisioned(
    as_migrator: SecretStr,
    scripts: Path,
    admin_url: SecretStr,
    app_url: SecretStr,
    migrator_url: SecretStr,
    provision: Callable[[], subprocess.CompletedProcess[str]],
) -> Iterator[Config]:
    """Steps 1-5: objects, baseline privileges, restriction, provisioning again."""
    versions = scripts / "versions"
    (versions / "20990104_perm0004_objects.py").write_text(OBJECTS_REVISION, "utf-8")
    (versions / "20990105_perm0005_restrict.py").write_text(RESTRICT_REVISION, "utf-8")
    config = _config(scripts)

    command.upgrade(config, "perm0004")
    # Baseline: every new table and sequence gets the default privileges.
    for table in ("aiel_it_restricted", "aiel_it_open"):
        assert _table_privileges(migrator_url, table) == DEFAULT_TABLE
    for sequence in ("aiel_it_restricted_seq", "aiel_it_open_seq"):
        assert _sequence_privileges(migrator_url, sequence) == DEFAULT_SEQUENCE

    command.upgrade(config, "perm0005")
    assert _table_privileges(migrator_url, "aiel_it_restricted") == RESTRICTED_TABLE
    restricted_acls = _acls(admin_url)

    result = provision()

    assert result.returncode == 0, "provisioning failed"
    assert "provision: OK" in result.stdout
    for url in (app_url, migrator_url, admin_url):
        password = make_url(url.get_secret_value()).password
        assert password
        assert password not in result.stdout
    # Provisioning changed no privilege on an existing table or sequence.
    assert _acls(admin_url) == restricted_acls
    yield config
    command.downgrade(config, "base")


def test_reprovisioning_keeps_revoked_privileges_revoked(
    reprovisioned: Config, migrator_url: SecretStr
) -> None:
    assert _table_privileges(migrator_url, "aiel_it_restricted") == RESTRICTED_TABLE
    assert (
        _sequence_privileges(migrator_url, "aiel_it_restricted_seq")
        == RESTRICTED_SEQUENCE
    )
    # Unrestricted objects keep exactly the default privileges.
    assert _table_privileges(migrator_url, "aiel_it_open") == DEFAULT_TABLE
    assert _sequence_privileges(migrator_url, "aiel_it_open_seq") == DEFAULT_SEQUENCE


@pytest.mark.parametrize(
    "statement",
    [
        pytest.param("UPDATE aiel_it_restricted SET label = 'x'", id="update"),
        pytest.param("DELETE FROM aiel_it_restricted", id="delete"),
        pytest.param("TRUNCATE aiel_it_restricted", id="truncate"),
        pytest.param("SELECT nextval('aiel_it_restricted_seq')", id="nextval"),
        pytest.param("SELECT last_value FROM aiel_it_restricted_seq", id="read-seq"),
        pytest.param("TRUNCATE aiel_it_open", id="truncate-open"),
        pytest.param("SELECT setval('aiel_it_open_seq', 10)", id="setval-open"),
    ],
)
def test_reprovisioning_does_not_restore_revoked_privileges(
    reprovisioned: Config, app_url: SecretStr, statement: str
) -> None:
    _assert_denied(app_url, statement)


def test_permitted_operations_still_succeed_after_reprovisioning(
    reprovisioned: Config, app_url: SecretStr
) -> None:
    engine = create_migration_engine(app_url)
    try:
        with engine.begin() as connection:
            connection.execute(
                text("INSERT INTO aiel_it_restricted VALUES (1, 'kept')")
            )
            restricted = connection.execute(
                text("SELECT label FROM aiel_it_restricted")
            ).scalars()
            assert list(restricted) == ["kept"]
            connection.execute(text("INSERT INTO aiel_it_open VALUES (1, 'a')"))
            connection.execute(text("UPDATE aiel_it_open SET label = 'b'"))
            assert (
                connection.execute(
                    text("SELECT nextval('aiel_it_open_seq')")
                ).scalar_one()
                == 1
            )
            connection.execute(text("DELETE FROM aiel_it_open"))
    finally:
        engine.dispose()


def test_objects_created_after_reprovisioning_get_the_default_privileges(
    reprovisioned: Config,
    scripts: Path,
    migrator_url: SecretStr,
    app_url: SecretStr,
) -> None:
    later = scripts / "versions" / "20990106_perm0006_later.py"
    later.write_text(LATER_REVISION, "utf-8")

    command.upgrade(reprovisioned, "perm0006")

    assert _table_privileges(migrator_url, "aiel_it_later") == DEFAULT_TABLE
    assert _sequence_privileges(migrator_url, "aiel_it_later_seq") == DEFAULT_SEQUENCE
    _execute(
        app_url,
        "INSERT INTO aiel_it_later VALUES (1, 'a')",
        "UPDATE aiel_it_later SET label = 'b'",
        "SELECT nextval('aiel_it_later_seq')",
        "DELETE FROM aiel_it_later",
    )
    _assert_denied(app_url, "TRUNCATE aiel_it_later")
    _assert_denied(app_url, "ALTER TABLE aiel_it_later ADD COLUMN extra text")
    # The earlier restriction is still in place.
    assert _table_privileges(migrator_url, "aiel_it_restricted") == RESTRICTED_TABLE


# --- disposable test infrastructure guard ----------------------------------------


def test_guard_accepts_the_labelled_disposable_container(
    guard_target: tuple[str, str, str], admin_url: SecretStr
) -> None:
    docker, container, project = guard_target

    require_disposable(docker, container, project, admin_url)


def test_guard_refuses_another_project(
    guard_target: tuple[str, str, str], admin_url: SecretStr
) -> None:
    docker, container, _ = guard_target

    with pytest.raises(UnsafeTestTargetError, match="Compose project"):
        require_disposable(docker, container, "aiel-main", admin_url)


def test_guard_refuses_a_url_for_another_server(
    guard_target: tuple[str, str, str], admin_url: SecretStr
) -> None:
    docker, container, project = guard_target
    other = SecretStr(
        make_url(admin_url.get_secret_value())
        .set(port=1)
        .render_as_string(hide_password=False)
    )

    with pytest.raises(UnsafeTestTargetError) as caught:
        require_disposable(docker, container, project, other)

    assert "port" in str(caught.value)
    password = make_url(admin_url.get_secret_value()).password
    assert password
    assert password not in str(caught.value)


def test_guard_refuses_another_database(
    guard_target: tuple[str, str, str], admin_url: SecretStr
) -> None:
    docker, container, project = guard_target
    other = SecretStr(
        make_url(admin_url.get_secret_value())
        .set(database="postgres")
        .render_as_string(hide_password=False)
    )

    with pytest.raises(UnsafeTestTargetError, match="POSTGRES_DB"):
        require_disposable(docker, container, project, other)


def test_guard_refuses_a_missing_container(
    guard_target: tuple[str, str, str], admin_url: SecretStr
) -> None:
    docker, _, project = guard_target

    with pytest.raises(UnsafeTestTargetError, match="could not be inspected"):
        require_disposable(docker, f"{project}-missing-1", project, admin_url)


# --- API with the runtime role ----------------------------------------------------


async def _get(application: FastAPI, path: str) -> httpx.Response:
    async with application.router.lifespan_context(application):
        transport = httpx.ASGITransport(app=application)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            return await client.get(path)


@pytest.mark.asyncio
async def test_api_starts_and_serves_health_with_the_runtime_role(
    app_url: SecretStr, admin_url: SecretStr
) -> None:
    application = create_app(
        Settings(environment="test", **AUTH_SETTINGS, database_url=app_url)
    )

    response = await _get(application, "/health")

    assert response.status_code == 200
    # Startup neither creates nor migrates anything.
    assert _schema_objects(admin_url) == []


@pytest.mark.asyncio
async def test_api_session_writes_permitted_data(
    probe_schema: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    application = create_app(
        Settings(environment="test", **AUTH_SETTINGS, database_url=app_url)
    )

    async def write(session: DatabaseSession) -> dict[str, str]:
        async with session.begin():
            await session.execute(
                text("INSERT INTO aiel_it_probe (label) VALUES ('from-api')")
            )
        return {"status": "written"}

    application.add_api_route("/write", write, methods=["GET"])

    response = await _get(application, "/write")

    assert response.status_code == 200
    labels = _query(migrator_url, "SELECT label FROM aiel.aiel_it_probe")
    assert labels == [("from-api",)]


@pytest.mark.asyncio
async def test_api_permission_error_is_sanitized(
    probe_schema: Config,
    app_url: SecretStr,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    application = create_app(
        Settings(environment="test", **AUTH_SETTINGS, database_url=app_url)
    )

    async def tamper(session: DatabaseSession) -> None:
        async with session.begin():
            await session.execute(text("DELETE FROM aiel_migrations.alembic_version"))

    application.add_api_route("/tamper", tamper, methods=["GET"])

    response = await _get(application, "/tamper")

    assert response.status_code == 500
    assert response.text == "Internal Server Error"
    assert (
        "sqlalchemy.exc.ProgrammingError driver=psycopg.errors.InsufficientPrivilege "
        "sqlstate=42501"
    ) in caplog.text
    for value in (VERSION_SCHEMA, APP_ROLE, app_url.get_secret_value()):
        assert value not in caplog.text
        assert value not in response.text


@pytest.mark.asyncio
async def test_api_wrong_runtime_password_is_sanitized(
    app_url: SecretStr, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    wrong = SecretStr(
        make_url(app_url.get_secret_value())
        .set(password=MARKER)
        .render_as_string(hide_password=False)
    )
    application = create_app(
        Settings(environment="test", **AUTH_SETTINGS, database_url=wrong)
    )

    async def probe(session: DatabaseSession) -> None:
        await session.execute(text("SELECT 1"))

    application.add_api_route("/probe", probe, methods=["GET"])

    response = await _get(application, "/probe")

    assert response.status_code == 500
    for value in (MARKER, APP_ROLE):
        assert value not in caplog.text
        assert value not in response.text


def test_runtime_and_migration_database_are_the_same(
    app_url: SecretStr, migrator_url: SecretStr, admin_url: SecretStr
) -> None:
    """Guard: all three URLs name the same provisioned database."""
    names = {
        make_url(url.get_secret_value()).database
        for url in (app_url, migrator_url, admin_url)
    }
    assert len(names) == 1
