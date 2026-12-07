"""Fixtures for integration tests against a real PostgreSQL.

The suite is not part of the default ``pytest`` run (``testpaths`` is the unit
suite). Run it explicitly against a disposable database with synthetic
credentials, from ``apps/api``:

    AIEL_TEST_DATABASE_URL=postgresql+psycopg://... \
        uv run --locked pytest tests/integration

Three URLs, all for the same provisioned database of the disposable instance
(``POSTGRES_DB``, provisioned by ``infra/postgres/initdb/02-provision-roles.sql``):

- ``AIEL_TEST_DATABASE_URL``: the disposable bootstrap superuser (Security
  exception SE-01). Used for engine and session tests in test-owned schemas
  (``aiel_it_<random hex>``) or databases (``aiel_it_mig_<random hex>``), and
  for setup, inspection and cleanup around the least-privilege tests;
- ``AIEL_TEST_APP_DATABASE_URL``: the runtime role ``aiel_app``;
- ``AIEL_TEST_MIGRATION_DATABASE_URL``: the migration role ``aiel_migrator``.

``AIEL_TEST_POSTGRES_CONTAINER`` names the disposable project's PostgreSQL
container (``<project>-postgres-1``) and ``AIEL_TEST_COMPOSE_PROJECT`` its Compose
project; the repeated-provisioning tests run the mounted provisioning script in it
with ``docker exec``, but only after ``tests/support/disposable_postgres.py`` has
confirmed that the container is labelled disposable test infrastructure (started
with ``infra/compose.test.yaml``) and serves the configured test database.

The URLs are read once at import, because the shared isolation fixture removes
every ``AIEL_*`` variable before each test. A missing URL fails the tests that
need it; nothing is skipped. Tests drop what they create; nothing else is
changed.
"""

import os
import re
import secrets
import shutil
import subprocess
from collections.abc import AsyncIterator, Callable

import pytest
import pytest_asyncio
from pydantic import SecretStr
from sqlalchemy import Column, Integer, MetaData, String, Table, text
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.schema import CreateSchema, DropSchema

from app.infrastructure.database import Database, create_database
from tests.support.disposable_postgres import (
    UnsafeTestTargetError,
    require_disposable,
)

_TEST_DATABASE_URL = os.environ.get("AIEL_TEST_DATABASE_URL")
_TEST_APP_DATABASE_URL = os.environ.get("AIEL_TEST_APP_DATABASE_URL")
_TEST_MIGRATION_DATABASE_URL = os.environ.get("AIEL_TEST_MIGRATION_DATABASE_URL")
_TEST_POSTGRES_CONTAINER = os.environ.get("AIEL_TEST_POSTGRES_CONTAINER")
_TEST_COMPOSE_PROJECT = os.environ.get("AIEL_TEST_COMPOSE_PROJECT")

# Compose container names of the form <project>-postgres-<n>.
_CONTAINER_NAME = re.compile(r"[a-z0-9][a-z0-9_-]*-postgres-[0-9]+")

# Runs the provisioning script mounted from infra/postgres/initdb, exactly as
# documented for existing volumes. ``sh -c`` expands the variables inside the
# container, so no password is passed on a command line.
_PROVISION = (
    'psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" '
    "-f /docker-entrypoint-initdb.d/02-provision-roles.sql"
)


def _required(value: str | None, name: str) -> SecretStr:
    if not value:
        pytest.fail(
            f"{name} is not set: the integration suite needs a disposable, "
            "provisioned PostgreSQL (see tests/integration/conftest.py)"
        )
    return SecretStr(value)


@pytest.fixture
def database_url() -> SecretStr:
    """Bootstrap superuser of the disposable instance (SE-01)."""
    return _required(_TEST_DATABASE_URL, "AIEL_TEST_DATABASE_URL")


@pytest.fixture
def app_url() -> SecretStr:
    """Runtime role ``aiel_app``."""
    return _required(_TEST_APP_DATABASE_URL, "AIEL_TEST_APP_DATABASE_URL")


@pytest.fixture
def migrator_url() -> SecretStr:
    """Migration role ``aiel_migrator``."""
    return _required(_TEST_MIGRATION_DATABASE_URL, "AIEL_TEST_MIGRATION_DATABASE_URL")


@pytest.fixture
def guard_target() -> tuple[str, str, str]:
    """Docker command, test container and Compose project for the guard tests."""
    docker = shutil.which("docker")
    container = _TEST_POSTGRES_CONTAINER
    project = _TEST_COMPOSE_PROJECT
    if docker is None or not container or not project:
        pytest.fail(
            "the guard tests need the docker command, AIEL_TEST_POSTGRES_CONTAINER "
            "and AIEL_TEST_COMPOSE_PROJECT"
        )
    return docker, container, project


@pytest.fixture
def provision(
    database_url: SecretStr,
) -> Callable[[], subprocess.CompletedProcess[str]]:
    """Re-run the real provisioning script in the disposable container.

    Fails closed: the guard runs before every execution, and nothing runs in the
    container unless all of its checks pass.
    """
    container = _TEST_POSTGRES_CONTAINER
    project = _TEST_COMPOSE_PROJECT
    if not container or not _CONTAINER_NAME.fullmatch(container):
        pytest.fail(
            "AIEL_TEST_POSTGRES_CONTAINER must name the disposable project's "
            "PostgreSQL container (<project>-postgres-1); see "
            "tests/integration/conftest.py"
        )
    if not project:
        pytest.fail(
            "AIEL_TEST_COMPOSE_PROJECT must name the disposable Compose project; "
            "see tests/integration/conftest.py"
        )
    docker = shutil.which("docker")
    if docker is None:
        pytest.fail("the docker command is required by the provisioning tests")

    def run() -> subprocess.CompletedProcess[str]:
        try:
            require_disposable(docker, container, project, database_url)
        except UnsafeTestTargetError as error:
            pytest.fail(str(error))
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
async def database(database_url: SecretStr) -> AsyncIterator[Database]:
    """A new engine and session factory per test, disposed afterwards.

    Async engines are bound to the event loop that uses them, and every test has
    its own loop, so engines are never shared between tests.
    """
    database = create_database(database_url)
    try:
        yield database
    finally:
        await database.dispose()


async def _schema_exists(connection: AsyncConnection, name: str) -> bool:
    query = text("SELECT 1 FROM information_schema.schemata WHERE schema_name = :name")
    return (await connection.execute(query, {"name": name})).first() is not None


@pytest_asyncio.fixture
async def items(database_url: SecretStr) -> AsyncIterator[Table]:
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
    admin = create_database(database_url)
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
