"""Demo sessions on a real PostgreSQL (Block 2.5).

The real application (``create_app``) runs with its lifespan, as the runtime role
``aiel_app``, on the migrated database of the disposable instance; the schema,
privilege and stored-data checks run as the migration role, which owns the table. Every
SQL statement the application's engine executes is recorded.
"""

import asyncio
import hashlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

import httpx
import pytest
from alembic import command
from alembic.config import Config
from pydantic import SecretStr
from sqlalchemy import event, text
from sqlalchemy.exc import DBAPIError

from app.config import Settings
from app.infrastructure.database import Database, create_database
from app.infrastructure.database.migrations import create_migration_engine
from app.infrastructure.database.session import DATABASE_STATE_ATTRIBUTE
from app.main_api import create_app
from app.modules.identity.demo_sessions import resolve_demo_principal
from tests.support.identity import (
    AUTH_SETTINGS,
    KeySetServer,
    key_set,
    public_jwk,
    serving,
)

CREATE = "/api/v1/auth/demo-sessions"
CURRENT = "/api/v1/auth/demo-sessions/current"
ME = "/api/v1/me"
KEY_SET = key_set(public_jwk("key-1"))
INSUFFICIENT_PRIVILEGE = "42501"


@dataclass
class _Api:
    client: httpx.AsyncClient
    statements: list[str] = field(default_factory=list)

    def writes(self) -> list[str]:
        return [s for s in self.statements if s.lstrip().upper().startswith("INSERT")]


@asynccontextmanager
async def _api(database_url: SecretStr) -> AsyncIterator[_Api]:
    settings = Settings(environment="test", database_url=database_url, **AUTH_SETTINGS)
    server = KeySetServer(serving(KEY_SET))
    application = create_app(settings, key_set_transport=server.transport())
    async with application.router.lifespan_context(application):
        database: Database = getattr(application.state, DATABASE_STATE_ATTRIBUTE)
        statements: list[str] = []

        def record(*args: Any) -> None:
            statements.append(str(args[2]))  # (conn, cursor, statement, ...)

        event.listen(database.engine.sync_engine, "before_cursor_execute", record)
        transport = httpx.ASGITransport(app=application, raise_app_exceptions=False)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            yield _Api(client, statements)


def _query(url: SecretStr, sql: str, **parameters: object) -> list[tuple[Any, ...]]:
    engine = create_migration_engine(url)
    try:
        with engine.connect() as connection:
            return [tuple(row) for row in connection.execute(text(sql), parameters)]
    finally:
        engine.dispose()


async def _runtime_execute(app_url: SecretStr, sql: str, **parameters: object) -> None:
    database = create_database(app_url)
    try:
        async with database.session_factory() as session, session.begin():
            await session.execute(text(sql), parameters)
    finally:
        await database.dispose()


def _demo(token: str) -> dict[str, str]:
    return {"Authorization": f"Demo {token}"}


# --- schema and privileges ------------------------------------------------------------


def test_table_shape_owner_and_runtime_privileges(
    migrated: Config, migrator_url: SecretStr
) -> None:
    columns = _query(
        migrator_url,
        "SELECT column_name, data_type, is_nullable, column_default "
        "FROM information_schema.columns "
        "WHERE table_schema = 'aiel' AND table_name = 'demo_sessions' "
        "ORDER BY ordinal_position",
    )
    constraints = _query(
        migrator_url,
        "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint "
        "WHERE conrelid = 'aiel.demo_sessions'::regclass AND contype <> 'n' "
        "ORDER BY conname",
    )
    owner = _query(
        migrator_url,
        "SELECT tableowner FROM pg_tables "
        "WHERE schemaname = 'aiel' AND tablename = 'demo_sessions'",
    )
    privileges = _query(
        migrator_url,
        "SELECT privilege_type FROM information_schema.role_table_grants "
        "WHERE grantee = 'aiel_app' AND table_schema = 'aiel' "
        "AND table_name = 'demo_sessions' ORDER BY 1",
    )

    assert columns == [
        ("id", "uuid", "NO", "gen_random_uuid()"),
        ("token_hash", "bytea", "NO", None),
        ("created_at", "timestamp with time zone", "NO", "now()"),
        ("expires_at", "timestamp with time zone", "NO", None),
    ]
    assert constraints == [
        (
            "ck_demo_sessions_expires_after_creation",
            "CHECK ((expires_at > created_at))",
        ),
        (
            "ck_demo_sessions_token_hash_length",
            "CHECK ((octet_length(token_hash) = 32))",
        ),
        ("pk_demo_sessions", "PRIMARY KEY (id)"),
        ("uq_demo_sessions_token_hash", "UNIQUE (token_hash)"),
    ]
    assert owner == [("aiel_migrator",)]
    assert privileges == [("INSERT",), ("SELECT",)]
    command.check(migrated)  # the model and the migrated schema match


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE demo_sessions SET expires_at = expires_at + interval '1 day'",
        "DELETE FROM demo_sessions",
        "TRUNCATE demo_sessions",
    ],
    ids=["update", "delete", "truncate"],
)
@pytest.mark.asyncio
async def test_runtime_cannot_extend_or_remove_sessions(
    migrated: Config, app_url: SecretStr, statement: str
) -> None:
    with pytest.raises(DBAPIError) as caught:
        await _runtime_execute(app_url, statement)

    assert getattr(caught.value.orig, "sqlstate", None) == INSUFFICIENT_PRIVILEGE


def test_downgrade_removes_the_table_and_upgrade_restores_it(
    migrated: Config, migrator_url: SecretStr
) -> None:
    command.downgrade(migrated, "c80d1a7929f1")
    after_downgrade = _query(
        migrator_url, "SELECT to_regclass('aiel.demo_sessions') IS NULL"
    )
    command.upgrade(migrated, "head")

    assert after_downgrade == [(True,)]
    assert _query(
        migrator_url, "SELECT to_regclass('aiel.demo_sessions') IS NOT NULL"
    ) == [(True,)]
    command.check(migrated)


# --- issuing and resolving sessions ---------------------------------------------------


@pytest.mark.asyncio
async def test_session_is_stored_as_a_hash_with_a_two_hour_lifetime(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _api(app_url) as api:
        created = await api.client.post(CREATE)
        current = await api.client.get(CURRENT, headers=_demo(created.json()["token"]))

    assert created.status_code == 201
    token = created.json()["token"]
    rows = _query(
        migrator_url,
        "SELECT token_hash, expires_at - created_at, "
        "row_to_json(s)::text FROM aiel.demo_sessions s",
    )
    assert len(rows) == 1
    stored_hash, lifetime, whole_row = rows[0]
    assert bytes(stored_hash) == hashlib.sha256(token.encode()).digest()
    assert lifetime == timedelta(hours=2)
    assert token not in whole_row  # the raw token is not persisted anywhere
    assert current.status_code == 200
    assert current.json() == {"expires_at": created.json()["expires_at"]}


@pytest.mark.asyncio
async def test_expired_session_is_rejected(
    migrated: Config, app_url: SecretStr
) -> None:
    token = "E" * 43
    await _runtime_execute(
        app_url,
        "INSERT INTO demo_sessions (token_hash, created_at, expires_at) "
        "VALUES (:hash, now() - interval '3 hours', now() - interval '1 hour')",
        hash=hashlib.sha256(token.encode()).digest(),
    )

    async with _api(app_url) as api:
        response = await api.client.get(CURRENT, headers=_demo(token))

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == 'Demo error="invalid_token"'


@pytest.mark.asyncio
async def test_unknown_token_is_rejected_without_a_write(
    migrated: Config, app_url: SecretStr
) -> None:
    async with _api(app_url) as api:
        response = await api.client.get(CURRENT, headers=_demo("U" * 43))

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == 'Demo error="invalid_token"'
    assert api.writes() == []


@pytest.mark.asyncio
async def test_credential_mix_ups_are_rejected_without_database_access(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _api(app_url) as api:
        token = (await api.client.post(CREATE)).json()["token"]
        api.statements.clear()
        demo_on_private = await api.client.get(ME, headers=_demo(token))
        bearer_on_demo = await api.client.get(
            CURRENT, headers={"Authorization": f"Bearer {token}"}
        )
        credentials_on_create = await api.client.post(CREATE, headers=_demo(token))

    assert demo_on_private.status_code == 401
    assert bearer_on_demo.status_code == 401
    assert credentials_on_create.status_code == 400
    assert api.statements == []
    assert _query(migrator_url, "SELECT count(*) FROM aiel.demo_sessions") == [(1,)]
    assert _query(migrator_url, "SELECT count(*) FROM aiel.users") == [(0,)]


@pytest.mark.asyncio
async def test_concurrent_creation_issues_distinct_sessions(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _api(app_url) as api:
        responses = await asyncio.gather(*(api.client.post(CREATE) for _ in range(10)))

    assert {response.status_code for response in responses} == {201}
    tokens = {response.json()["token"] for response in responses}
    assert len(tokens) == 10
    assert _query(
        migrator_url, "SELECT count(DISTINCT token_hash) FROM aiel.demo_sessions"
    ) == [(10,)]


@pytest.mark.asyncio
async def test_sessions_are_independent_principals(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    """Each token resolves to its own session, and one session's expiry leaves
    the other usable (Block 2.7)."""
    async with _api(app_url) as api:
        first, second = [
            (await api.client.post(CREATE)).json()["token"] for _ in range(2)
        ]

    rows = dict(_query(migrator_url, "SELECT token_hash, id FROM aiel.demo_sessions"))
    database = create_database(app_url)
    try:
        resolved = []
        for token in (first, second):
            async with database.session_factory() as session:
                resolved.append(await resolve_demo_principal(session, token))
    finally:
        await database.dispose()
    assert [principal.session_id if principal else None for principal in resolved] == [
        rows[hashlib.sha256(token.encode()).digest()] for token in (first, second)
    ]
    assert resolved[0] != resolved[1]

    # Expire only the first session (as the table owner; the runtime cannot update).
    engine = create_migration_engine(migrator_url)
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE aiel.demo_sessions SET created_at = now() - interval "
                    "'3 hours', expires_at = now() - interval '1 hour' "
                    "WHERE token_hash = :hash"
                ),
                {"hash": hashlib.sha256(first.encode()).digest()},
            )
    finally:
        engine.dispose()

    async with _api(app_url) as api:
        expired = await api.client.get(CURRENT, headers=_demo(first))
        active = await api.client.get(CURRENT, headers=_demo(second))

    assert expired.status_code == 401
    assert expired.headers["WWW-Authenticate"] == 'Demo error="invalid_token"'
    assert active.status_code == 200


@pytest.mark.asyncio
async def test_tokens_are_not_logged(
    migrated: Config, app_url: SecretStr, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    async with _api(app_url) as api:
        token = (await api.client.post(CREATE)).json()["token"]
        await api.client.get(CURRENT, headers=_demo(token))
        await api.client.get(ME, headers=_demo(token))

    assert token not in caplog.text
