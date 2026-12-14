"""Just-in-time provisioning of private principals on a real PostgreSQL (Task 2.3.2).

The real application (``create_app``) runs with its lifespan, as the runtime role
``aiel_app``, on the migrated, provisioned database of the disposable instance.
Only the identity provider's key set is synthetic (``httpx.MockTransport``). A
test-only route consumes ``CurrentPrincipal``; no production route is added.
Every SQL statement the application's engine executes is recorded, so tests can
show where the database was, and was not, used.
"""

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Annotated, Any

import httpx
import pytest
from alembic.config import Config
from fastapi import Depends, FastAPI
from pydantic import SecretStr
from sqlalchemy import event, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError

from app.config import Settings
from app.infrastructure.database import Database, create_database
from app.infrastructure.database.session import DATABASE_STATE_ATTRIBUTE
from app.main_api import create_app
from app.modules.identity import CurrentPrincipal, PrivatePrincipal, VerifiedIdentity
from app.modules.identity.provisioning import provision_private_principal
from tests.support.identity import (
    AUTH_SETTINGS,
    SYNTHETIC_CLIENT_ID,
    SYNTHETIC_ISSUER,
    KeySetServer,
    key_set,
    public_jwk,
    serving,
    sign,
    valid_claims,
)

KEY_SET = key_set(public_jwk("key-1"))
SUBJECT = "auth0|synthetic-user-1"
OTHER_ISSUER = "https://aiel-other-tenant.auth.example/"
MARKER = "Synthetic-Secret-7f3a9c"
NOW = datetime(2026, 12, 9, tzinfo=UTC)


@dataclass
class _Api:
    client: httpx.AsyncClient
    database: Database
    statements: list[str] = field(default_factory=list)
    endpoint_calls: list[PrivatePrincipal] = field(default_factory=list)

    def writes(self) -> list[str]:
        return [s for s in self.statements if s.lstrip().upper().startswith("INSERT")]


async def _consumer(principal: CurrentPrincipal) -> PrivatePrincipal:
    return principal


def _routes(application: FastAPI, api_calls: list[PrivatePrincipal]) -> None:
    async def whoami(principal: CurrentPrincipal) -> dict[str, str]:
        api_calls.append(principal)
        return {"user_id": str(principal.user_id)}

    async def twice(
        principal: CurrentPrincipal,
        again: Annotated[PrivatePrincipal, Depends(_consumer)],
    ) -> dict[str, str]:
        api_calls.append(principal)
        assert again is principal
        return {"user_id": str(principal.user_id)}

    application.add_api_route("/test/principal", whoami, methods=["GET"])
    application.add_api_route("/test/principal-twice", twice, methods=["GET"])


@asynccontextmanager
async def _api(
    database_url: SecretStr, server: KeySetServer | None = None
) -> AsyncIterator[_Api]:
    server = server or KeySetServer(serving(KEY_SET))
    settings = Settings(environment="test", database_url=database_url, **AUTH_SETTINGS)
    application = create_app(settings, key_set_transport=server.transport())
    calls: list[PrivatePrincipal] = []
    _routes(application, calls)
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
            yield _Api(client, database, statements, calls)


def _bearer(subject: str = SUBJECT) -> dict[str, str]:
    return {"Authorization": f"Bearer {sign(valid_claims(sub=subject))}"}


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


# --- provisioning through the dependency -------------------------------------------


@pytest.mark.asyncio
async def test_first_request_provisions_the_user(
    migrated: Config, app_url: SecretStr
) -> None:
    async with _api(app_url) as api:
        response = await api.client.get("/test/principal", headers=_bearer())

    assert response.status_code == 200
    user_id = uuid.UUID(response.json()["user_id"])
    assert await _users(app_url) == [(user_id, SYNTHETIC_ISSUER, SUBJECT)]
    # The user and its mandatory provisioning audit record (Block 2.6).
    assert [w.split()[2] for w in api.writes()] == ["users", "security_audit_events"]
    assert api.endpoint_calls == [PrivatePrincipal(user_id=user_id)]


@pytest.mark.asyncio
async def test_existing_user_is_resolved_without_writes(
    migrated: Config, app_url: SecretStr
) -> None:
    async with _api(app_url) as api:
        first = await api.client.get("/test/principal", headers=_bearer())
        api.statements.clear()
        repeated = [
            await api.client.get("/test/principal", headers=_bearer()) for _ in range(3)
        ]

    identifiers = {response.json()["user_id"] for response in [first, *repeated]}
    assert len(identifiers) == 1  # stable internal ID
    assert api.writes() == []
    # One lookup per request; no insert.
    assert sum("FROM users" in s for s in api.statements) == 3
    assert len(await _users(app_url)) == 1


@pytest.mark.asyncio
async def test_different_users_get_different_identifiers(
    migrated: Config, app_url: SecretStr
) -> None:
    async with _api(app_url) as api:
        responses = [
            await api.client.get("/test/principal", headers=_bearer(subject))
            for subject in ("auth0|user-a", "auth0|user-b", "auth0|USER-A")
        ]

    identifiers = {response.json()["user_id"] for response in responses}
    assert len(identifiers) == 3
    assert len(await _users(app_url)) == 3


@pytest.mark.asyncio
async def test_concurrent_first_requests_resolve_to_one_user(
    migrated: Config, app_url: SecretStr
) -> None:
    async with _api(app_url) as api:
        responses = await asyncio.gather(
            *(api.client.get("/test/principal", headers=_bearer()) for _ in range(10))
        )

    assert {response.status_code for response in responses} == {200}
    identifiers = {response.json()["user_id"] for response in responses}
    assert len(identifiers) == 1
    assert await _users(app_url) == [
        (uuid.UUID(identifiers.pop()), SYNTHETIC_ISSUER, SUBJECT)
    ]


@pytest.mark.asyncio
async def test_principal_is_provisioned_once_per_request(
    migrated: Config, app_url: SecretStr
) -> None:
    async with _api(app_url) as api:
        response = await api.client.get("/test/principal-twice", headers=_bearer())

    assert response.status_code == 200
    # One lookup and one insert for two consumers of the principal.
    assert sum("FROM users" in s for s in api.statements) == 1
    # The user and its mandatory provisioning audit record (Block 2.6).
    assert [w.split()[2] for w in api.writes()] == ["users", "security_audit_events"]


# --- failures: no principal, no endpoint, sanitized responses ----------------------


@pytest.mark.parametrize(
    ("headers", "status", "challenge"),
    [
        ({}, 401, "Bearer"),
        ({"Authorization": "Token abc"}, 401, 'Bearer error="invalid_request"'),
        (
            {"Authorization": f"Bearer {sign(valid_claims(), key='untrusted')}"},
            401,
            'Bearer error="invalid_token"',
        ),
        (
            {"Authorization": f"Bearer {sign(valid_claims(exp=1, iat=0))}"},
            401,
            'Bearer error="invalid_token"',
        ),
    ],
    ids=["missing", "malformed", "untrusted-key", "expired"],
)
@pytest.mark.asyncio
async def test_authentication_failure_prevents_database_access(
    migrated: Config,
    app_url: SecretStr,
    headers: dict[str, str],
    status: int,
    challenge: str,
) -> None:
    async with _api(app_url) as api:
        response = await api.client.get("/test/principal", headers=headers)

    assert response.status_code == status
    assert response.headers["WWW-Authenticate"] == challenge
    assert api.statements == []
    assert api.endpoint_calls == []
    assert await _users(app_url) == []


@pytest.mark.asyncio
async def test_unverifiable_credentials_prevent_database_access(
    migrated: Config, app_url: SecretStr
) -> None:
    server = KeySetServer(lambda request: httpx.Response(503))
    async with _api(app_url, server) as api:
        response = await api.client.get("/test/principal", headers=_bearer())

    assert response.status_code == 503
    assert "WWW-Authenticate" not in response.headers
    assert api.statements == []
    assert api.endpoint_calls == []
    assert await _users(app_url) == []


@pytest.mark.asyncio
async def test_failed_commit_returns_no_principal_and_persists_nothing(
    migrated: Config, app_url: SecretStr, caplog: pytest.LogCaptureFixture
) -> None:
    async with _api(app_url) as api:

        def fail_commit(connection: object) -> None:
            raise SQLAlchemyError(f"synthetic commit failure {MARKER}")

        engine = api.database.engine.sync_engine
        event.listen(engine, "commit", fail_commit)
        try:
            failed = await api.client.get("/test/principal", headers=_bearer())
        finally:
            event.remove(engine, "commit", fail_commit)
        users_after_failure = await _users(app_url)
        recovered = await api.client.get("/test/principal", headers=_bearer())

    assert failed.status_code == 500
    assert failed.text == "Internal Server Error"
    assert users_after_failure == []  # the insert was rolled back
    assert MARKER not in caplog.text
    assert recovered.status_code == 200
    assert len(api.endpoint_calls) == 1  # only the recovered request
    assert len(await _users(app_url)) == 1


@pytest.mark.asyncio
async def test_unavailable_database_returns_no_principal(
    migrated: Config, app_url: SecretStr, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    wrong = SecretStr(
        make_url(app_url.get_secret_value())
        .set(password=MARKER)
        .render_as_string(hide_password=False)
    )
    headers = _bearer()

    async with _api(wrong) as api:
        response = await api.client.get("/test/principal", headers=headers)

    assert response.status_code == 500
    assert response.text == "Internal Server Error"
    assert api.endpoint_calls == []
    token = headers["Authorization"].removeprefix("Bearer ")
    for value in (MARKER, token, SUBJECT):
        assert value not in caplog.text
        assert value not in response.text
    assert "Database failure while handling a request" in caplog.text


@pytest.mark.asyncio
async def test_health_stays_public_and_database_free(
    migrated: Config, app_url: SecretStr
) -> None:
    async with _api(app_url) as api:
        response = await api.client.get("/health")
        with_token = await api.client.get("/health", headers=_bearer())

    assert response.status_code == with_token.status_code == 200
    assert api.statements == []
    assert await _users(app_url) == []


@pytest.mark.asyncio
async def test_provisioning_logs_no_identity_or_token(
    migrated: Config, app_url: SecretStr, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    headers = _bearer()
    async with _api(app_url) as api:
        response = await api.client.get("/test/principal", headers=headers)

    token = headers["Authorization"].removeprefix("Bearer ")
    # The issuer is public configuration (it appears in the key-set URL).
    for value in (token, SUBJECT, response.json()["user_id"]):
        assert value not in caplog.text


# --- the use case directly: issuers -------------------------------------------------


def _identity(issuer: str, subject: str = SUBJECT) -> VerifiedIdentity:
    return VerifiedIdentity(
        issuer=issuer,
        subject=subject,
        client_id=SYNTHETIC_CLIENT_ID,
        token_id="synthetic-token-id",  # noqa: S106 (a token ID, not a secret)
        issued_at=NOW,
        expires_at=NOW,
    )


@pytest.mark.asyncio
async def test_identical_subjects_under_different_issuers_stay_distinct(
    migrated: Config, app_url: SecretStr
) -> None:
    # The API accepts one configured issuer, so this runs the use case directly.
    database = create_database(app_url)
    try:
        principals = []
        for issuer in (SYNTHETIC_ISSUER, OTHER_ISSUER, SYNTHETIC_ISSUER):
            async with database.session_factory() as session:
                principals.append(
                    await provision_private_principal(session, _identity(issuer))
                )
    finally:
        await database.dispose()

    assert principals[0] == principals[2]
    assert principals[0] != principals[1]
    assert len(await _users(app_url)) == 2


@pytest.mark.asyncio
async def test_use_case_requires_a_session_without_a_transaction(
    migrated: Config, app_url: SecretStr
) -> None:
    database = create_database(app_url)
    try:
        async with database.session_factory() as session:
            await session.execute(text("SELECT 1"))  # autobegins a transaction
            with pytest.raises(SQLAlchemyError):
                await provision_private_principal(session, _identity(SYNTHETIC_ISSUER))
    finally:
        await database.dispose()

    assert await _users(app_url) == []
