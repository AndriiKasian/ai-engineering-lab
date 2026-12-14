"""``GET /api/v1/me`` on a real PostgreSQL (Task 2.3.3).

The real application (``create_app``) with its production route runs with its
lifespan, as the runtime role ``aiel_app``, on the migrated, provisioned
database of the disposable instance. Only the identity provider's key set is
synthetic (``httpx.MockTransport``); tokens are signed with local test keys.
Every SQL statement the application's engine executes is recorded, so tests can
show where the database was, and was not, used.
"""

import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest
from alembic.config import Config
from pydantic import SecretStr
from sqlalchemy import event, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError

from app.config import Settings
from app.infrastructure.database import Database, create_database
from app.infrastructure.database.session import DATABASE_STATE_ATTRIBUTE
from app.main_api import create_app
from tests.support.identity import (
    AUTH_SETTINGS,
    SYNTHETIC_ISSUER,
    KeySetServer,
    key_set,
    public_jwk,
    serving,
    sign,
    valid_claims,
)

ME = "/api/v1/me"
KEY_SET = key_set(public_jwk("key-1"))
SUBJECT = "auth0|synthetic-user-1"
EMAIL = "synthetic-user@example.test"
MARKER = "Synthetic-Secret-4b8e1d"


@dataclass
class _Api:
    client: httpx.AsyncClient
    database: Database
    statements: list[str] = field(default_factory=list)

    def user_statements(self) -> list[str]:
        return [s for s in self.statements if "users" in s]

    def writes(self) -> list[str]:
        return [s for s in self.statements if s.lstrip().upper().startswith("INSERT")]


@asynccontextmanager
async def _api(
    database_url: SecretStr, server: KeySetServer | None = None
) -> AsyncIterator[_Api]:
    server = server or KeySetServer(serving(KEY_SET))
    settings = Settings(environment="test", database_url=database_url, **AUTH_SETTINGS)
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
            yield _Api(client, database, statements)


def _token(subject: str = SUBJECT) -> str:
    return sign(valid_claims(sub=subject, email=EMAIL))


def _bearer(subject: str = SUBJECT) -> dict[str, str]:
    return {"Authorization": f"Bearer {_token(subject)}"}


async def _users(app_url: SecretStr) -> list[tuple[object, ...]]:
    database = create_database(app_url)
    try:
        async with database.session_factory() as session:
            rows = await session.execute(
                text("SELECT id, issuer, subject FROM users ORDER BY created_at, id")
            )
            return [tuple(row) for row in rows]
    finally:
        await database.dispose()


# --- successful requests -------------------------------------------------------------


@pytest.mark.asyncio
async def test_first_request_provisions_and_returns_the_internal_id(
    migrated: Config, app_url: SecretStr
) -> None:
    async with _api(app_url) as api:
        response = await api.client.get(ME, headers=_bearer())

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["Content-Type"] == "application/json"
    assert set(response.json()) == {"user_id"}
    user_id = uuid.UUID(response.json()["user_id"])
    assert await _users(app_url) == [(user_id, SYNTHETIC_ISSUER, SUBJECT)]
    # Provisioning only: one lookup and one insert, no further user query.
    assert len(api.user_statements()) == 2
    # The user and its mandatory provisioning audit record (Block 2.6).
    assert [w.split()[2] for w in api.writes()] == ["users", "security_audit_events"]


@pytest.mark.asyncio
async def test_repeated_requests_return_a_stable_id_without_writes(
    migrated: Config, app_url: SecretStr
) -> None:
    async with _api(app_url) as api:
        first = await api.client.get(ME, headers=_bearer())
        api.statements.clear()
        repeated = [await api.client.get(ME, headers=_bearer()) for _ in range(3)]

    assert {response.status_code for response in repeated} == {200}
    assert {response.json()["user_id"] for response in [first, *repeated]} == {
        first.json()["user_id"]
    }
    assert api.writes() == []
    # Exactly one user lookup per request: no redundant lookup by the route.
    assert len(api.user_statements()) == 3
    assert len(await _users(app_url)) == 1


@pytest.mark.asyncio
async def test_different_identities_get_different_ids(
    migrated: Config, app_url: SecretStr
) -> None:
    async with _api(app_url) as api:
        responses = [
            await api.client.get(ME, headers=_bearer(subject))
            for subject in ("auth0|user-a", "auth0|user-b", "auth0|USER-A")
        ]

    identifiers = {response.json()["user_id"] for response in responses}
    assert len(identifiers) == 3
    assert {str(row[0]) for row in await _users(app_url)} == identifiers


@pytest.mark.asyncio
async def test_caller_supplied_identity_fields_cannot_change_the_principal(
    migrated: Config, app_url: SecretStr
) -> None:
    async with _api(app_url) as api:
        other = (await api.client.get(ME, headers=_bearer("auth0|other"))).json()
        response = await api.client.get(
            ME,
            params={"user_id": other["user_id"], "sub": "auth0|other"},
            headers={
                **_bearer(),
                "X-User-Id": other["user_id"],
                "X-Subject": "auth0|other",
                "X-Forwarded-User": "auth0|other",
            },
        )

    assert response.status_code == 200
    assert response.json()["user_id"] != other["user_id"]
    users = await _users(app_url)
    assert (uuid.UUID(response.json()["user_id"]), SYNTHETIC_ISSUER, SUBJECT) in users


@pytest.mark.asyncio
async def test_response_contains_no_external_identity_or_token(
    migrated: Config, app_url: SecretStr, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    token = _token()
    async with _api(app_url) as api:
        response = await api.client.get(
            ME, headers={"Authorization": f"Bearer {token}"}
        )

    for value in (token, SUBJECT, SYNTHETIC_ISSUER, EMAIL):
        assert value not in response.text
    # The issuer is public configuration (it appears in the key-set URL).
    for value in (token, SUBJECT, EMAIL, response.json()["user_id"]):
        assert value not in caplog.text


# --- failures -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("headers", "challenge"),
    [
        ({}, "Bearer"),
        ({"Authorization": "Token abc"}, 'Bearer error="invalid_request"'),
        ({"Authorization": "Bearer not-a-jwt"}, 'Bearer error="invalid_token"'),
        (
            {"Authorization": f"Bearer {sign(valid_claims(exp=1, iat=0))}"},
            'Bearer error="invalid_token"',
        ),
        (
            {"Authorization": f"Bearer {sign(valid_claims(), key='untrusted')}"},
            'Bearer error="invalid_token"',
        ),
    ],
    ids=["missing", "malformed", "invalid", "expired", "untrusted-key"],
)
@pytest.mark.asyncio
async def test_authentication_failure_prevents_database_access(
    migrated: Config,
    app_url: SecretStr,
    headers: dict[str, str],
    challenge: str,
) -> None:
    async with _api(app_url) as api:
        response = await api.client.get(ME, headers=headers)

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == challenge
    assert "user_id" not in response.text
    assert api.statements == []
    assert await _users(app_url) == []


@pytest.mark.asyncio
async def test_unverifiable_credentials_return_503_without_database_access(
    migrated: Config, app_url: SecretStr
) -> None:
    server = KeySetServer(lambda request: httpx.Response(503))
    async with _api(app_url, server) as api:
        response = await api.client.get(ME, headers=_bearer())

    assert response.status_code == 503
    assert response.json() == {"detail": "Authentication is temporarily unavailable"}
    assert api.statements == []
    assert await _users(app_url) == []


@pytest.mark.asyncio
async def test_failed_provisioning_commit_returns_a_sanitized_500(
    migrated: Config, app_url: SecretStr, caplog: pytest.LogCaptureFixture
) -> None:
    async with _api(app_url) as api:

        def fail_commit(connection: object) -> None:
            raise SQLAlchemyError(f"synthetic commit failure {MARKER}")

        engine = api.database.engine.sync_engine
        event.listen(engine, "commit", fail_commit)
        try:
            response = await api.client.get(ME, headers=_bearer())
        finally:
            event.remove(engine, "commit", fail_commit)

    assert response.status_code == 500
    assert response.text == "Internal Server Error"
    assert "Cache-Control" not in response.headers
    assert MARKER not in caplog.text
    assert await _users(app_url) == []


@pytest.mark.asyncio
async def test_unavailable_database_returns_a_sanitized_500(
    migrated: Config, app_url: SecretStr, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    wrong = SecretStr(
        make_url(app_url.get_secret_value())
        .set(password=MARKER)
        .render_as_string(hide_password=False)
    )
    token = _token()

    async with _api(wrong) as api:
        response = await api.client.get(
            ME, headers={"Authorization": f"Bearer {token}"}
        )

    assert response.status_code == 500
    assert response.text == "Internal Server Error"
    for value in (MARKER, token, SUBJECT):
        assert value not in caplog.text
        assert value not in response.text


@pytest.mark.asyncio
async def test_health_stays_public_and_database_free(
    migrated: Config, app_url: SecretStr
) -> None:
    async with _api(app_url) as api:
        response = await api.client.get("/health")
        with_bad_token = await api.client.get(
            "/health", headers={"Authorization": "Bearer not-a-jwt"}
        )

    assert response.status_code == with_bad_token.status_code == 200
    assert api.statements == []
    assert await _users(app_url) == []
