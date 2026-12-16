"""Demo principal and demo sessions without a database (Block 2.5).

The demo use cases are replaced, so these tests cover token handling, the
credential rules of both demo endpoints, the separation from private
authentication and the OpenAPI contract. The same behavior on a real
PostgreSQL, as the runtime role, is verified in
``tests/integration/test_identity_demo.py``.
"""

import dataclasses
import logging
import secrets
import socket
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

import app.modules.identity.api as api_module
import app.modules.identity.dependencies as dependencies_module
from app.config import Settings
from app.main_api import create_app
from app.modules.identity import DemoPrincipal, PrivatePrincipal, VerifiedIdentity
from app.modules.identity.api import DemoSessionCreatedResponse
from app.modules.identity.demo_sessions import (
    IssuedDemoSession,
    demo_issuance_limits,
    is_well_formed_demo_token,
)
from app.modules.identity.principals import DEMO_SESSION_LIFETIME
from app.modules.identity.quotas import QuotaExceededError, QuotaLimit
from app.openapi_export import build_openapi_document
from tests.support.identity import (
    AUTH_SETTINGS,
    KeySetServer,
    key_set,
    public_jwk,
    serving,
    sign,
    valid_claims,
)

CREATE = "/api/v1/auth/demo-sessions"
CURRENT = "/api/v1/auth/demo-sessions/current"
ME = "/api/v1/me"
SESSION_ID = uuid.UUID("7a3e9b1c-2d4f-4a6b-8c0d-1e2f3a4b5c6d")
EXPIRES_AT = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
TOKEN = secrets.token_urlsafe(32)
KEY_SET = key_set(public_jwk("key-1"))


def _unreachable_database_url() -> SecretStr:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
    return SecretStr(f"postgresql+psycopg://aiel_app:synthetic@127.0.0.1:{port}/aiel")


class _Doubles:
    """Replace the demo and provisioning use cases; record their calls."""

    def __init__(
        self, *, known: bool = True, exceeded: QuotaExceededError | None = None
    ) -> None:
        self.created = 0
        self.limits: list[tuple[QuotaLimit, ...]] = []
        self._exceeded = exceeded
        self.resolved: list[str] = []
        self.provisioned: list[VerifiedIdentity] = []
        self._known = known

    async def create(
        self, session: AsyncSession, issuance_limits: tuple[QuotaLimit, ...]
    ) -> IssuedDemoSession:
        assert isinstance(session, AsyncSession)
        self.limits.append(issuance_limits)
        if self._exceeded is not None:
            raise self._exceeded
        self.created += 1
        return IssuedDemoSession(token=TOKEN, expires_at=EXPIRES_AT)

    async def resolve(self, session: AsyncSession, token: str) -> DemoPrincipal | None:
        assert isinstance(session, AsyncSession)
        self.resolved.append(token)
        if not self._known:
            return None
        return DemoPrincipal(session_id=SESSION_ID, expires_at=EXPIRES_AT)

    async def provision(
        self, session: AsyncSession, identity: VerifiedIdentity
    ) -> PrivatePrincipal:
        self.provisioned.append(identity)
        return PrivatePrincipal(user_id=uuid.uuid4())


@asynccontextmanager
async def _client(
    monkeypatch: pytest.MonkeyPatch,
    *,
    known: bool = True,
    exceeded: QuotaExceededError | None = None,
    per_hour: int = 30,
    per_day: int = 200,
) -> AsyncIterator[tuple[httpx.AsyncClient, _Doubles]]:
    doubles = _Doubles(known=known, exceeded=exceeded)
    monkeypatch.setattr(api_module, "create_demo_session", doubles.create)
    monkeypatch.setattr(dependencies_module, "resolve_demo_principal", doubles.resolve)
    monkeypatch.setattr(
        dependencies_module, "provision_private_principal", doubles.provision
    )
    settings = Settings(
        environment="test",
        database_url=_unreachable_database_url(),
        demo_issuance_limit_per_hour=per_hour,
        demo_issuance_limit_per_day=per_day,
        **AUTH_SETTINGS,
    )
    server = KeySetServer(serving(KEY_SET))
    application: FastAPI = create_app(settings, key_set_transport=server.transport())
    async with application.router.lifespan_context(application):
        transport = httpx.ASGITransport(app=application)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            yield client, doubles


def _demo(token: str = TOKEN) -> dict[str, str]:
    return {"Authorization": f"Demo {token}"}


# --- principal and token ------------------------------------------------------------


def test_demo_principal_is_a_separate_type_without_the_token() -> None:
    principal = DemoPrincipal(session_id=SESSION_ID, expires_at=EXPIRES_AT)

    assert [field.name for field in dataclasses.fields(principal)] == [
        "session_id",
        "expires_at",
    ]
    assert not isinstance(principal, PrivatePrincipal)
    assert not issubclass(DemoPrincipal, PrivatePrincipal)
    assert not issubclass(PrivatePrincipal, DemoPrincipal)
    with pytest.raises(dataclasses.FrozenInstanceError):
        principal.session_id = uuid.uuid4()  # type: ignore[misc]


def test_issued_tokens_have_256_bits_and_a_fixed_shape() -> None:
    assert is_well_formed_demo_token(TOKEN)
    assert len(TOKEN) == 43
    assert DEMO_SESSION_LIFETIME.total_seconds() == 2 * 60 * 60


@pytest.mark.parametrize(
    "token",
    [
        "",
        "short",
        TOKEN[:-1],
        TOKEN + "x",
        TOKEN[:-1] + "=",
        TOKEN[:-1] + " ",
        "ä" * 43,
    ],
    ids=["empty", "short", "42", "44", "padding", "space", "non-ascii"],
)
def test_malformed_tokens_are_recognized_without_a_lookup(token: str) -> None:
    assert not is_well_formed_demo_token(token)


def test_token_carriers_never_render_the_token() -> None:
    issued = IssuedDemoSession(token=TOKEN, expires_at=EXPIRES_AT)
    response = DemoSessionCreatedResponse(token=TOKEN, expires_at=EXPIRES_AT)

    assert TOKEN not in repr(issued)
    assert TOKEN not in repr(response)


# --- session creation ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_creation_returns_the_token_once_with_no_store(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with _client(monkeypatch) as (client, doubles):
        response = await client.post(CREATE)

    assert response.status_code == 201
    assert response.json() == {
        "token": TOKEN,
        "expires_at": "2026-12-14T12:00:00Z",
    }
    assert response.headers["Cache-Control"] == "no-store"
    assert doubles.created == 1


@pytest.mark.parametrize(
    "authorization",
    ["Demo " + TOKEN, "Bearer not-a-jwt", "Basic dXNlcjpwYXNz", "", "garbage"],
    ids=["demo", "bearer", "basic", "empty", "garbage"],
)
@pytest.mark.asyncio
async def test_creation_rejects_any_credentials(
    monkeypatch: pytest.MonkeyPatch, authorization: str
) -> None:
    async with _client(monkeypatch) as (client, doubles):
        response = await client.post(CREATE, headers={"Authorization": authorization})

    assert response.status_code == 400
    assert response.json() == {
        "detail": "Demo sessions are created without credentials"
    }
    assert doubles.created == 0


@pytest.mark.asyncio
async def test_creation_rejects_a_valid_private_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A signed-in user does not start a demo session with the same request.
    async with _client(monkeypatch) as (client, doubles):
        response = await client.post(
            CREATE, headers={"Authorization": f"Bearer {sign(valid_claims())}"}
        )

    assert response.status_code == 400
    assert doubles.created == 0
    assert doubles.provisioned == []


# --- current demo session -----------------------------------------------------------


@pytest.mark.asyncio
async def test_current_session_needs_the_demo_credential(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with _client(monkeypatch) as (client, doubles):
        response = await client.get(CURRENT, headers=_demo())

    assert response.status_code == 200
    assert response.json() == {"expires_at": "2026-12-14T12:00:00Z"}
    assert response.headers["Cache-Control"] == "no-store"
    assert doubles.resolved == [TOKEN]


@pytest.mark.parametrize(
    ("headers", "challenge"),
    [
        ({}, "Demo"),
        ({"Authorization": "Demo"}, 'Demo error="invalid_request"'),
        ({"Authorization": "Demo short"}, 'Demo error="invalid_request"'),
        ({"Authorization": f"Demo  {TOKEN}"}, 'Demo error="invalid_request"'),
        ({"Authorization": f"Bearer {TOKEN}"}, 'Demo error="invalid_request"'),
    ],
    ids=["missing", "no-token", "malformed", "double-space", "bearer-scheme"],
)
@pytest.mark.asyncio
async def test_current_session_rejects_bad_credentials_without_a_lookup(
    monkeypatch: pytest.MonkeyPatch, headers: dict[str, str], challenge: str
) -> None:
    async with _client(monkeypatch) as (client, doubles):
        response = await client.get(CURRENT, headers=headers)

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == challenge
    assert doubles.resolved == []


@pytest.mark.asyncio
async def test_current_session_rejects_a_valid_private_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # No fallback: a verified Auth0 token is not a demo credential.
    async with _client(monkeypatch) as (client, doubles):
        response = await client.get(
            CURRENT, headers={"Authorization": f"Bearer {sign(valid_claims())}"}
        )

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == 'Demo error="invalid_request"'
    assert doubles.resolved == []
    assert doubles.provisioned == []


@pytest.mark.asyncio
async def test_current_session_rejects_two_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with _client(monkeypatch) as (client, doubles):
        response = await client.get(
            CURRENT,
            headers=[
                ("Authorization", f"Demo {TOKEN}"),
                ("Authorization", f"Bearer {sign(valid_claims())}"),
            ],
        )

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == 'Demo error="invalid_request"'
    assert doubles.resolved == []


@pytest.mark.asyncio
async def test_unknown_or_expired_sessions_are_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with _client(monkeypatch, known=False) as (client, doubles):
        response = await client.get(CURRENT, headers=_demo())

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid demo session"}
    assert response.headers["WWW-Authenticate"] == 'Demo error="invalid_token"'
    assert doubles.resolved == [TOKEN]


@pytest.mark.asyncio
async def test_demo_credentials_elsewhere_are_ignored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with _client(monkeypatch) as (client, doubles):
        response = await client.get(
            CURRENT,
            params={"token": TOKEN},
            headers={"Cookie": f"demo_session={TOKEN}"},
        )

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Demo"
    assert doubles.resolved == []


# --- private endpoints stay private ---------------------------------------------------


@pytest.mark.asyncio
async def test_private_endpoint_rejects_a_demo_credential_without_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with _client(monkeypatch) as (client, doubles):
        response = await client.get(ME, headers=_demo())

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == 'Bearer error="invalid_request"'
    assert doubles.resolved == []
    assert doubles.provisioned == []


@pytest.mark.asyncio
async def test_failed_private_authentication_never_becomes_demo_access(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with _client(monkeypatch) as (client, doubles):
        missing = await client.get(ME)
        invalid = await client.get(ME, headers={"Authorization": "Bearer not-a-jwt"})

    assert missing.status_code == invalid.status_code == 401
    assert doubles.resolved == []
    assert doubles.created == 0


@pytest.mark.asyncio
async def test_tokens_are_never_logged(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    async with _client(monkeypatch, known=False) as (client, _):
        await client.post(CREATE)
        await client.get(CURRENT, headers=_demo())
        await client.post(CREATE, headers=_demo())

    assert TOKEN not in caplog.text


# --- contract -------------------------------------------------------------------------


def test_openapi_separates_the_demo_and_bearer_schemes() -> None:
    document = build_openapi_document()
    paths = document["paths"]

    assert document["components"]["securitySchemes"]["DemoSession"] == {
        "type": "http",
        "scheme": "Demo",
    }
    assert "security" not in paths[CREATE]["post"]
    assert paths[CURRENT]["get"]["security"] == [{"DemoSession": []}]
    assert paths[ME]["get"]["security"] == [{"AccessToken": []}]
    assert set(paths[CREATE]) == {"post"}
    assert set(paths[CURRENT]) == {"get"}
    assert set(paths[CREATE]["post"]["responses"]) == {"201", "400", "429", "500"}
    limited = paths[CREATE]["post"]["responses"]["429"]["headers"]
    assert limited["Retry-After"]["schema"] == {"type": "integer", "minimum": 1}
    assert limited["Cache-Control"]["schema"]["const"] == "no-store"
    assert set(paths[CURRENT]["get"]["responses"]) == {"200", "401", "500"}
    created = document["components"]["schemas"]["DemoSessionCreatedResponse"]
    assert set(created["properties"]) == {"token", "expires_at"}
    assert "example" not in str(created).lower()


# --- issuance limits (Block 2.6) ------------------------------------------------------


def test_issuance_limits_are_hourly_and_daily() -> None:
    hourly, daily = demo_issuance_limits(per_hour=30, per_day=200)

    assert (hourly.action, hourly.limit, hourly.window) == (
        "issue_demo_session",
        30,
        timedelta(hours=1),
    )
    assert (daily.action, daily.limit, daily.window) == (
        "issue_demo_session",
        200,
        timedelta(days=1),
    )


@pytest.mark.asyncio
async def test_creation_uses_the_configured_issuance_limits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with _client(monkeypatch, per_hour=7, per_day=9) as (client, doubles):
        response = await client.post(CREATE)

    assert response.status_code == 201
    assert doubles.limits == [demo_issuance_limits(per_hour=7, per_day=9)]


@pytest.mark.asyncio
async def test_exceeded_issuance_limit_answers_429_with_retry_after(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    exceeded = _exceeded(retry_after=1234)
    async with _client(monkeypatch, exceeded=exceeded) as (client, doubles):
        response = await client.post(CREATE)

    assert response.status_code == 429
    assert response.headers["Retry-After"] == "1234"
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json() == {
        "detail": "Too many demo sessions have been started. Try again later."
    }
    assert "token" not in response.text
    assert doubles.created == 0


def _exceeded(retry_after: int) -> QuotaExceededError:
    from app.infrastructure.telemetry import SubjectKind
    from app.modules.identity.infrastructure.quota_counters import CounterKey
    from app.modules.identity.quotas import _Requester

    counter = CounterKey(
        scope="demo_issuance",
        subject=uuid.UUID(int=0),
        action="issue_demo_session",
        window_seconds=3600,
        window_start=EXPIRES_AT,
    )
    return QuotaExceededError(
        counter, _Requester(SubjectKind.ANONYMOUS, None), retry_after
    )
