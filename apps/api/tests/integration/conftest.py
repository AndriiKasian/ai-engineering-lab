"""Fixtures for integration tests against a real PostgreSQL.

The suite is not part of the default ``pytest`` run (``testpaths`` is the unit
suite). Run it with ``scripts/api-integration-tests.sh`` from the repository root,
which starts a disposable PostgreSQL project, sets the variables below, runs
``uv run --locked pytest tests/integration`` and removes the project. A direct
``pytest tests/integration`` works against such a project too, but only after the
same guard has accepted it.

Configuration (all required; read once at import, because the shared isolation
fixture removes every ``AIEL_*`` variable before each test), for the same
provisioned database of the disposable instance:

- ``AIEL_TEST_ADMIN_DATABASE_URL``: the test-only role ``aiel_test_admin``
  (``LOGIN CREATEDB``, ``CONNECT`` and ``CREATE`` on the test database; created
  only by ``infra/postgres/test-initdb``). Engine, session and migration-mechanics
  tests use it in test-owned schemas (``aiel_it_<hex>``) and databases
  (``aiel_it_mig_<hex>``); the role tests use it to read the catalog;
- ``AIEL_TEST_APP_DATABASE_URL``: the runtime role ``aiel_app``;
- ``AIEL_TEST_MIGRATION_DATABASE_URL``: the migration role ``aiel_migrator``, which
  also removes the objects that test migrations created in its schemas;
- ``AIEL_TEST_POSTGRES_CONTAINER`` (``<project>-postgres-1``) and
  ``AIEL_TEST_COMPOSE_PROJECT``: the disposable container and its Compose project.

No superuser URL exists in the suite. The only superuser action is the guarded
re-run of the provisioning script inside the container (``provision``), which
uses the image's own local administrative access, not a test credential.

Mandatory guard (``disposable_target``, session-scoped and autouse): before the
first test's fixtures open any connection it requires the complete configuration,
checks every URL and the container (``tests/support/disposable_postgres.py``), and
then, with read-only queries, that each URL connects as its expected role and that
none of them is a superuser or has administrative attributes beyond the test
role's ``CREATEDB``. Any failure fails every test; nothing is skipped. Tests drop
what they create; nothing else is changed.
"""

import os
import secrets
import shutil
import subprocess
from collections.abc import AsyncIterator, Callable, Iterator
from typing import NoReturn

import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from pydantic import SecretStr
from sqlalchemy import Column, Integer, MetaData, String, Table, text
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.schema import CreateSchema, DropSchema

from app.infrastructure.database import Database, create_database
from app.infrastructure.database.migrations import create_migration_engine
from tests.support.alembic_runner import ALEMBIC_INI
from tests.support.disposable_postgres import (
    ADMIN_ROLE,
    APP_ROLE,
    MIGRATOR_ROLE,
    REQUIRED_VARIABLES,
    WORKER_ROLE,
    WORKER_URL_VARIABLE,
    IntegrationTargets,
    UnsafeTestTargetError,
    require_disposable,
    require_disposable_targets,
    targets_from_environment,
)

_ENVIRONMENT = {
    name: os.environ.get(name) for name in (*REQUIRED_VARIABLES, WORKER_URL_VARIABLE)
}

# Runs the provisioning script mounted from infra/postgres/initdb, exactly as
# documented for existing volumes. ``sh -c`` expands the variables inside the
# container, so no password is passed on a command line.
_PROVISION = (
    'psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" '
    "-f /docker-entrypoint-initdb.d/02-provision-roles.sql"
)

# Role attributes each URL must have: (rolsuper, rolcreaterole, rolcreatedb,
# rolreplication, rolbypassrls).
_EXPECTED_ATTRIBUTES = {
    ADMIN_ROLE: (False, False, True, False, False),
    APP_ROLE: (False, False, False, False, False),
    MIGRATOR_ROLE: (False, False, False, False, False),
    WORKER_ROLE: (False, False, False, False, False),
}


def _docker() -> str:
    docker = shutil.which("docker")
    if docker is None:
        pytest.fail(
            "the integration suite needs the docker command for its guard",
            pytrace=False,
        )
    return docker


def _role_problems(targets: IntegrationTargets) -> list[str]:
    """Connect once per URL, read-only, and compare the role with the expectation."""
    found: list[str] = []
    for name, url in targets.urls().items():
        engine = create_migration_engine(url)
        try:
            with engine.connect() as connection:
                row = connection.execute(
                    text(
                        "SELECT current_user, rolsuper, rolcreaterole, rolcreatedb, "
                        "rolreplication, rolbypassrls FROM pg_roles "
                        "WHERE rolname = current_user"
                    )
                ).one()
        finally:
            engine.dispose()
        role = str(row[0])
        if _EXPECTED_ATTRIBUTES.get(role) != tuple(row[1:]):
            found.append(f"{name} connects as a role with unexpected attributes")
    return found


def _refuse(message: str) -> NoReturn:
    """Fail without a traceback: frames would show the raw configuration."""
    pytest.fail(message, pytrace=False)


@pytest.fixture(scope="session", autouse=True)
def disposable_target() -> IntegrationTargets:
    """Mandatory guard; runs before any fixture of the suite connects."""
    refusal: str | None = None
    try:
        targets = targets_from_environment(_ENVIRONMENT)
        require_disposable_targets(_docker(), targets)
    except UnsafeTestTargetError as error:
        refusal = str(error)
    if refusal is not None:
        _refuse(refusal)
    found = _role_problems(targets)
    if found:
        _refuse("refusing to run the integration suite: " + "; ".join(found))
    return targets


@pytest.fixture
def admin_url(disposable_target: IntegrationTargets) -> SecretStr:
    """Test-only role ``aiel_test_admin`` (not a superuser)."""
    return disposable_target.admin_url


@pytest.fixture
def app_url(disposable_target: IntegrationTargets) -> SecretStr:
    """Runtime role ``aiel_app``."""
    return disposable_target.app_url


@pytest.fixture
def migrator_url(disposable_target: IntegrationTargets) -> SecretStr:
    """Migration role ``aiel_migrator``."""
    return disposable_target.migrator_url


@pytest.fixture
def worker_url(disposable_target: IntegrationTargets) -> SecretStr:
    """Background-worker role ``aiel_worker`` (Block 4.3)."""
    if disposable_target.worker_url is None:
        pytest.fail(
            "this suite needs AIEL_TEST_WORKER_DATABASE_URL "
            "(use scripts/api-integration-tests.sh)",
            pytrace=False,
        )
    return disposable_target.worker_url


@pytest.fixture
def guard_target(disposable_target: IntegrationTargets) -> tuple[str, str, str]:
    """Docker command, test container and Compose project for the guard tests."""
    return _docker(), disposable_target.container, disposable_target.project


@pytest.fixture
def provision(
    disposable_target: IntegrationTargets,
) -> Callable[[], subprocess.CompletedProcess[str]]:
    """Re-run the real provisioning script in the disposable container.

    The only superuser operation of the suite (the script runs as the image's
    administrative user inside the container). Fails closed: the guard runs
    again before every execution, and nothing runs in the container unless all
    of its checks pass.
    """
    docker = _docker()
    container = disposable_target.container
    project = disposable_target.project

    def run() -> subprocess.CompletedProcess[str]:
        refusal: str | None = None
        try:
            require_disposable(docker, container, project, disposable_target.admin_url)
        except UnsafeTestTargetError as error:
            refusal = str(error)
        if refusal is not None:
            _refuse(refusal)
        # Fixed argv without a shell on the host; the target was verified above.
        return subprocess.run(  # noqa: S603
            [docker, "exec", container, "sh", "-c", _PROVISION],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=60,
            check=False,
        )

    return run


@pytest_asyncio.fixture
async def database(admin_url: SecretStr) -> AsyncIterator[Database]:
    """A new engine and session factory per test, disposed afterwards.

    Async engines are bound to the event loop that uses them, and every test has
    its own loop, so engines are never shared between tests.
    """
    database = create_database(admin_url)
    try:
        yield database
    finally:
        await database.dispose()


async def _schema_exists(connection: AsyncConnection, name: str) -> bool:
    query = text("SELECT 1 FROM information_schema.schemata WHERE schema_name = :name")
    return (await connection.execute(query, {"name": name})).first() is not None


@pytest_asyncio.fixture
async def items(admin_url: SecretStr) -> AsyncIterator[Table]:
    """A table in a test-owned schema, dropped with its schema after the test.

    Uses its own engine so that cleanup does not depend on the state of the
    engine under test.
    """
    schema = f"aiel_it_{secrets.token_hex(6)}"
    table = Table(
        "items",
        MetaData(schema=schema),
        Column("id", Integer, primary_key=True, autoincrement=False),
        Column("label", String(50), nullable=False),
    )
    admin = create_database(admin_url)
    try:
        async with admin.engine.begin() as connection:
            await connection.execute(CreateSchema(schema))
            await connection.run_sync(table.metadata.create_all)
        yield table
    finally:
        async with admin.engine.begin() as connection:
            await connection.execute(DropSchema(schema, cascade=True, if_exists=True))
        async with admin.engine.connect() as connection:
            assert not await _schema_exists(connection, schema)
        await admin.dispose()


def _application_relations(admin_url: SecretStr) -> list[tuple[object, ...]]:
    engine = create_migration_engine(admin_url)
    try:
        with engine.connect() as connection:
            rows = connection.execute(
                text(
                    "SELECT n.nspname, c.relname FROM pg_class c "
                    "JOIN pg_namespace n ON n.oid = c.relnamespace "
                    "WHERE n.nspname IN ('aiel', 'aiel_migrations') ORDER BY 1, 2"
                )
            )
            return [tuple(row) for row in rows]
    finally:
        engine.dispose()


@pytest.fixture
def migrated(
    monkeypatch: pytest.MonkeyPatch, migrator_url: SecretStr, admin_url: SecretStr
) -> Iterator[Config]:
    """Apply the repository's migrations as ``aiel_migrator``; remove them after.

    Requires empty application schemas and leaves them empty: ``downgrade base``
    drops the tables, then the migration role drops the version table.
    """
    assert _application_relations(admin_url) == [], "application schemas not empty"
    monkeypatch.setenv("AIEL_MIGRATION_DATABASE_URL", migrator_url.get_secret_value())
    config = Config(str(ALEMBIC_INI))
    config.attributes["configure_logging"] = False
    command.upgrade(config, "head")
    try:
        yield config
    finally:
        command.downgrade(config, "base")
        assert _application_relations(admin_url) == [
            ("aiel_migrations", "alembic_version"),
            ("aiel_migrations", "alembic_version_pkc"),
        ]
        engine = create_migration_engine(migrator_url)
        try:
            with engine.begin() as connection:
                connection.execute(text("DROP TABLE aiel_migrations.alembic_version"))
        finally:
            engine.dispose()
        assert _application_relations(admin_url) == []
