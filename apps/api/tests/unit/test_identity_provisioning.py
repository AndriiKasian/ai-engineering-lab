"""Private principal, just-in-time provisioning and its dependency, without a database.

Provisioning runs here against session and data-access doubles; the dependency
runs in the real application with the provisioning use case replaced. The same
behavior on a real PostgreSQL, as the runtime role, is verified in
``tests/integration/test_identity_provisioning.py``.
"""

import dataclasses
import logging
import socket
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import TracebackType
from typing import Annotated, Any

import httpx
import pytest
from fastapi import Depends, FastAPI
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

import app.modules.identity.dependencies as dependencies_module
import app.modules.identity.provisioning as provisioning_module
from app.config import Settings
from app.infrastructure.telemetry import SecurityEvent
from app.main_api import create_app
from app.modules.identity import (
    CurrentPrincipal,
    PrivatePrincipal,
    VerifiedIdentity,
    get_private_principal,
)
from app.modules.identity.infrastructure.models import User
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

SUBJECT = "auth0|synthetic-user-1"
USER_ID = uuid.UUID("0b6c8f9e-4a43-4c4e-9a0d-6f1e2d3c4b5a")
KEY_SET = key_set(public_jwk("key-1"))
NOW = datetime(2026, 12, 9, tzinfo=UTC)


def _identity(
    issuer: str = SYNTHETIC_ISSUER, subject: str = SUBJECT
) -> VerifiedIdentity:
    return VerifiedIdentity(
        issuer=issuer,
        subject=subject,
        client_id=SYNTHETIC_CLIENT_ID,
        token_id="synthetic-token-id",  # noqa: S106 (a token ID, not a secret)
        issued_at=NOW,
        expires_at=NOW,
    )


# --- PrivatePrincipal -------------------------------------------------------------


def test_principal_holds_only_the_internal_user_id() -> None:
    principal = PrivatePrincipal(user_id=USER_ID)

    assert [field.name for field in dataclasses.fields(principal)] == ["user_id"]
    assert principal.user_id == USER_ID
    assert not hasattr(principal, "__dict__")  # no ad-hoc attributes


def test_principal_is_immutable_and_a_value() -> None:
    principal = PrivatePrincipal(user_id=USER_ID)

    with pytest.raises(dataclasses.FrozenInstanceError):
        principal.user_id = uuid.uuid4()  # type: ignore[misc]
    assert principal == PrivatePrincipal(user_id=USER_ID)
    assert hash(principal) == hash(PrivatePrincipal(user_id=USER_ID))


def test_principal_is_not_an_identity_or_a_user() -> None:
    principal = PrivatePrincipal(user_id=USER_ID)

    assert not isinstance(principal, VerifiedIdentity | User)
    assert repr(principal) == f"PrivatePrincipal(user_id={USER_ID!r})"


# --- provisioning use case ----------------------------------------------------------


class _Transaction:
    def __init__(self, session: "_Session") -> None:
        self._session = session

    async def __aenter__(self) -> None:
        self._session.events.append("begin")

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        if exc_type is not None:
            self._session.events.append("rollback")
            return
        if self._session.fail_commit:
            self._session.events.append("commit-failed")
            raise RuntimeError("synthetic commit failure")
        self._session.events.append("commit")


class _Session:
    def __init__(self, *, fail_commit: bool = False) -> None:
        self.fail_commit = fail_commit
        self.events: list[str] = []

    def begin(self) -> _Transaction:
        return _Transaction(self)


class _Users:
    """Doubles of the data-access functions; records calls inside transactions."""

    def __init__(
        self,
        session: _Session,
        existing: User | None,
        *,
        fail_add: bool = False,
        created: bool = True,
        fail_audit: bool = False,
    ) -> None:
        self._session = session
        self._existing = existing
        self._fail_add = fail_add
        self._created = created
        self._fail_audit = fail_audit

    async def find_user(self, session: object, *, issuer: str, subject: str) -> Any:
        assert session is self._session
        self._session.events.append(f"find {issuer} {subject}")
        return self._existing

    async def add_user_if_absent(
        self, session: object, *, issuer: str, subject: str
    ) -> tuple[User, bool]:
        assert session is self._session
        self._session.events.append(f"add {issuer} {subject}")
        if self._fail_add:
            raise RuntimeError("synthetic database failure")
        return User(id=USER_ID, issuer=issuer, subject=subject), self._created

    async def record_security_event(
        self, session: object, event: SecurityEvent
    ) -> None:
        assert session is self._session
        self._session.events.append(
            f"audit {event.event_type} {event.reason_code} "
            f"{event.subject_kind} {event.subject_id}"
        )
        if self._fail_audit:
            raise RuntimeError("synthetic audit failure")


def _install(
    monkeypatch: pytest.MonkeyPatch,
    existing: User | None = None,
    *,
    fail_commit: bool = False,
    fail_add: bool = False,
    created: bool = True,
    fail_audit: bool = False,
) -> tuple[AsyncSession, _Session]:
    session = _Session(fail_commit=fail_commit)
    users = _Users(
        session, existing, fail_add=fail_add, created=created, fail_audit=fail_audit
    )
    monkeypatch.setattr(provisioning_module, "find_user", users.find_user)
    monkeypatch.setattr(
        provisioning_module, "add_user_if_absent", users.add_user_if_absent
    )
    monkeypatch.setattr(
        provisioning_module, "record_security_event", users.record_security_event
    )
    return session, session  # type: ignore[return-value]


@pytest.mark.asyncio
async def test_first_request_provisions_the_user(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session, recorded = _install(monkeypatch)

    principal = await provision_private_principal(session, _identity())

    assert principal == PrivatePrincipal(user_id=USER_ID)
    assert recorded.events == [
        "begin",
        f"find {SYNTHETIC_ISSUER} {SUBJECT}",
        f"add {SYNTHETIC_ISSUER} {SUBJECT}",
        f"audit user.provisioned just_in_time private_user {USER_ID}",
        "commit",
    ]


@pytest.mark.asyncio
async def test_concurrently_created_user_is_not_audited_twice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Another request inserted the user between the lookup and the insert.
    session, recorded = _install(monkeypatch, created=False)

    principal = await provision_private_principal(session, _identity())

    assert principal == PrivatePrincipal(user_id=USER_ID)
    assert not any(event.startswith("audit") for event in recorded.events)


@pytest.mark.asyncio
async def test_failed_audit_record_fails_provisioning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session, recorded = _install(monkeypatch, fail_audit=True)

    with pytest.raises(RuntimeError, match="synthetic audit failure"):
        await provision_private_principal(session, _identity())

    assert recorded.events[-1] == "rollback"
    assert "commit" not in recorded.events


@pytest.mark.asyncio
async def test_existing_user_is_resolved_without_a_write(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    existing = User(id=USER_ID, issuer=SYNTHETIC_ISSUER, subject=SUBJECT)
    session, recorded = _install(monkeypatch, existing)

    principal = await provision_private_principal(session, _identity())

    assert principal == PrivatePrincipal(user_id=USER_ID)
    assert recorded.events == ["begin", f"find {SYNTHETIC_ISSUER} {SUBJECT}", "commit"]


@pytest.mark.asyncio
async def test_failed_commit_returns_no_principal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session, recorded = _install(monkeypatch, fail_commit=True)

    with pytest.raises(RuntimeError, match="synthetic commit failure"):
        await provision_private_principal(session, _identity())

    assert recorded.events[-1] == "commit-failed"


@pytest.mark.asyncio
async def test_database_failure_rolls_back_and_returns_no_principal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session, recorded = _install(monkeypatch, fail_add=True)

    with pytest.raises(RuntimeError, match="synthetic database failure"):
        await provision_private_principal(session, _identity())

    assert recorded.events[-1] == "rollback"
    assert "commit" not in recorded.events


# --- dependency in the application (provisioning replaced) ----------------------------


def _unreachable_database_url() -> SecretStr:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
    return SecretStr(f"postgresql+psycopg://aiel_app:synthetic@127.0.0.1:{port}/aiel")


class _Provisioning:
    """Replaces the use case; records the identities it was called with."""

    def __init__(self) -> None:
        self.identities: list[VerifiedIdentity] = []
        self.sessions: list[object] = []

    async def __call__(
        self, session: AsyncSession, identity: VerifiedIdentity
    ) -> PrivatePrincipal:
        self.identities.append(identity)
        self.sessions.append(session)
        return PrivatePrincipal(user_id=USER_ID)


async def _principal_and_again(
    principal: CurrentPrincipal,
) -> PrivatePrincipal:
    return principal


async def whoami(principal: CurrentPrincipal) -> dict[str, str]:
    return {"user_id": str(principal.user_id)}


async def twice(
    principal: CurrentPrincipal,
    again: Annotated[PrivatePrincipal, Depends(_principal_and_again)],
) -> dict[str, bool]:
    return {"same": principal is again}


@asynccontextmanager
async def _client(
    monkeypatch: pytest.MonkeyPatch, server: KeySetServer
) -> AsyncIterator[tuple[httpx.AsyncClient, _Provisioning]]:
    provisioning = _Provisioning()
    monkeypatch.setattr(
        dependencies_module, "provision_private_principal", provisioning
    )
    settings = Settings(
        environment="test", database_url=_unreachable_database_url(), **AUTH_SETTINGS
    )
    application: FastAPI = create_app(settings, key_set_transport=server.transport())
    application.add_api_route("/test/principal", whoami, methods=["GET"])
    application.add_api_route("/test/principal-twice", twice, methods=["GET"])
    async with application.router.lifespan_context(application):
        transport = httpx.ASGITransport(app=application)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            yield client, provisioning


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_dependency_provisions_from_the_verified_identity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with _client(monkeypatch, KeySetServer(serving(KEY_SET))) as (client, prov):
        response = await client.get(
            "/test/principal", headers=_bearer(sign(valid_claims()))
        )

    assert response.status_code == 200
    assert response.json() == {"user_id": str(USER_ID)}
    ((identity),) = prov.identities
    assert (identity.issuer, identity.subject) == (SYNTHETIC_ISSUER, SUBJECT)
    # A session of its own, from the process's session factory.
    assert isinstance(prov.sessions[0], AsyncSession)


@pytest.mark.asyncio
async def test_dependency_ignores_caller_supplied_identity_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with _client(monkeypatch, KeySetServer(serving(KEY_SET))) as (client, prov):
        response = await client.get(
            "/test/principal",
            params={"user_id": str(uuid.uuid4()), "sub": "auth0|other"},
            headers={
                **_bearer(sign(valid_claims())),
                "X-User-Id": str(uuid.uuid4()),
                "X-Subject": "auth0|other",
            },
        )

    assert response.json() == {"user_id": str(USER_ID)}
    assert [identity.subject for identity in prov.identities] == [SUBJECT]


@pytest.mark.asyncio
async def test_principal_is_resolved_once_per_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with _client(monkeypatch, KeySetServer(serving(KEY_SET))) as (client, prov):
        token = sign(valid_claims())
        first = await client.get("/test/principal-twice", headers=_bearer(token))
        second = await client.get("/test/principal-twice", headers=_bearer(token))

    assert first.json() == second.json() == {"same": True}
    # Once per request, not once per consumer; each request resolves again.
    assert len(prov.identities) == 2


@pytest.mark.parametrize(
    ("headers", "status", "challenge"),
    [
        ({}, 401, "Bearer"),
        (
            {"Authorization": "Basic dXNlcjpwYXNz"},
            401,
            'Bearer error="invalid_request"',
        ),
        (_bearer("not-a-jwt"), 401, 'Bearer error="invalid_token"'),
        (
            _bearer(sign(valid_claims(aud="https://other-api.example"))),
            401,
            'Bearer error="invalid_token"',
        ),
    ],
    ids=["missing", "malformed", "invalid", "wrong-audience"],
)
@pytest.mark.asyncio
async def test_authentication_failures_never_reach_provisioning(
    monkeypatch: pytest.MonkeyPatch,
    headers: dict[str, str],
    status: int,
    challenge: str,
) -> None:
    async with _client(monkeypatch, KeySetServer(serving(KEY_SET))) as (client, prov):
        response = await client.get("/test/principal", headers=headers)

    assert response.status_code == status
    assert response.headers["WWW-Authenticate"] == challenge
    assert prov.identities == []


@pytest.mark.asyncio
async def test_unverifiable_credentials_keep_503_and_never_reach_provisioning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = KeySetServer(lambda request: httpx.Response(503))
    async with _client(monkeypatch, server) as (client, prov):
        response = await client.get(
            "/test/principal", headers=_bearer(sign(valid_claims()))
        )

    assert response.status_code == 503
    assert response.json() == {"detail": "Authentication is temporarily unavailable"}
    assert prov.identities == []


@pytest.mark.asyncio
async def test_health_needs_neither_authentication_nor_provisioning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with _client(monkeypatch, KeySetServer(serving(KEY_SET))) as (client, prov):
        response = await client.get("/health")

    assert response.status_code == 200
    assert prov.identities == []


@pytest.mark.asyncio
async def test_provisioning_logs_no_identity_or_token(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    token = sign(valid_claims())
    async with _client(monkeypatch, KeySetServer(serving(KEY_SET))) as (client, _):
        await client.get("/test/principal", headers=_bearer(token))

    for value in (token, SUBJECT, str(USER_ID)):
        assert value not in caplog.text


def test_principal_dependency_documents_the_bearer_scheme(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    application = create_app(Settings(environment="test"))
    application.add_api_route("/test/principal", whoami, methods=["GET"])

    schema = application.openapi()

    assert schema["paths"]["/test/principal"]["get"]["security"] == [
        {"AccessToken": []}
    ]
    # Only the principal's own representation reaches the endpoint signature.
    assert get_private_principal.__annotations__["return"] is PrivatePrincipal
