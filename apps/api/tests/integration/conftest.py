"""Fixtures for integration tests against a real PostgreSQL.

The suite is not part of the default ``pytest`` run (``testpaths`` is the unit
suite). Run it explicitly against a disposable database with synthetic
credentials, from ``apps/api``:

    AIEL_TEST_DATABASE_URL=postgresql+psycopg://... \
        uv run --locked pytest tests/integration

``AIEL_TEST_DATABASE_URL`` is read once at import, because the shared isolation
fixture removes every ``AIEL_*`` variable before each test. The URL must allow
``CREATE SCHEMA`` in its database. Tests create only objects inside a schema they
own (``aiel_it_<random hex>``) and drop it afterwards; nothing else is changed.
"""

import os
import secrets
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from pydantic import SecretStr
from sqlalchemy import Column, Integer, MetaData, String, Table, text
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.schema import CreateSchema, DropSchema

from app.infrastructure.database import Database, create_database

_TEST_DATABASE_URL = os.environ.get("AIEL_TEST_DATABASE_URL")


@pytest.fixture
def database_url() -> SecretStr:
    if not _TEST_DATABASE_URL:
        pytest.fail(
            "AIEL_TEST_DATABASE_URL is not set: the integration suite needs a "
            "disposable PostgreSQL (see tests/integration/conftest.py)"
        )
    return SecretStr(_TEST_DATABASE_URL)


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
