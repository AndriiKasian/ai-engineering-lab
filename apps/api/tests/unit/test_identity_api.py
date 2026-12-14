"""``GET /api/v1/me`` in the real application, without a database (Task 2.3.3).

The provisioning use case is replaced, so these tests cover the route, its
contract and its composition with authentication. The same route on a real
PostgreSQL, as the runtime role, is verified in
``tests/integration/test_identity_api.py``.
"""

import logging
import socket
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from pydantic import SecretStr, ValidationError
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

import app.modules.identity.dependencies as dependencies_module
from app.config import Settings
from app.main_api import create_app
from app.modules.identity import PrivatePrincipal, VerifiedIdentity
from app.modules.identity.api import CurrentUserResponse
from app.openapi_export import build_openapi_document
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
SUBJECT = "auth0|synthetic-user-1"
USER_ID = uuid.UUID("5d2f1a0e-7b3c-4e8a-9f61-2c4d8b7a6e10")
KEY_SET = key_set(public_jwk("key-1"))


def _unreachable_database_url() -> SecretStr:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
    return SecretStr(f"postgresql+psycopg://aiel_app:synthetic@127.0.0.1:{port}/aiel")


class _Provisioning:
    """Replaces the use case; records calls and can fail like the database."""

    def __init__(self, *, fail: bool = False) -> None:
        self.identities: list[VerifiedIdentity] = []
        self._fail = fail

    async def __call__(
        self, session: AsyncSession, identity: VerifiedIdentity
    ) -> PrivatePrincipal:
        assert isinstance(session, AsyncSession)
        self.identities.append(identity)
        if self._fail:
            raise OperationalError("SELECT secret", {}, Exception(SUBJECT))
        return PrivatePrincipal(user_id=USER_ID)


@asynccontextmanager
async def _client(
    monkeypatch: pytest.MonkeyPatch,
    server: KeySetServer | None = None,
    *,
    fail: bool = False,
) -> AsyncIterator[tuple[httpx.AsyncClient, _Provisioning]]:
    provisioning = _Provisioning(fail=fail)
    monkeypatch.setattr(
        dependencies_module, "provision_private_principal", provisioning
    )
    settings = Settings(
        environment="test", database_url=_unreachable_database_url(), **AUTH_SETTINGS
    )
    server = server or KeySetServer(serving(KEY_SET))
    application: FastAPI = create_app(settings, key_set_transport=server.transport())
    async with application.router.lifespan_context(application):
        transport = httpx.ASGITransport(app=application, raise_app_exceptions=False)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            yield client, provisioning


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# --- successful requests -------------------------------------------------------------


@pytest.mark.asyncio
async def test_me_returns_the_principals_user_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with _client(monkeypatch) as (client, provisioning):
        response = await client.get(ME, headers=_bearer(sign(valid_claims())))

    assert response.status_code == 200
    assert response.json() == {"user_id": str(USER_ID)}
    ((identity),) = provisioning.identities
    assert (identity.issuer, identity.subject) == (SYNTHETIC_ISSUER, SUBJECT)


@pytest.mark.asyncio
async def test_me_is_never_stored_by_caches(monkeypatch: pytest.MonkeyPatch) -> None:
    async with _client(monkeypatch) as (client, _):
        response = await client.get(ME, headers=_bearer(sign(valid_claims())))

    assert response.headers["Cache-Control"] == "no-store"


@pytest.mark.asyncio
async def test_me_returns_no_external_identity_or_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = sign(valid_claims(email="synthetic@example.test"))
    async with _client(monkeypatch) as (client, _):
        response = await client.get(ME, headers=_bearer(token))

    assert set(response.json()) == {"user_id"}
    for value in (token, SUBJECT, SYNTHETIC_ISSUER, "synthetic@example.test"):
        assert value not in response.text


@pytest.mark.asyncio
async def test_me_ignores_caller_supplied_identity_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with _client(monkeypatch) as (client, provisioning):
        response = await client.get(
            ME,
            params={"user_id": str(uuid.uuid4()), "sub": "auth0|other"},
            headers={
                **_bearer(sign(valid_claims())),
                "X-User-Id": str(uuid.uuid4()),
                "X-Subject": "auth0|other",
            },
        )

    assert response.json() == {"user_id": str(USER_ID)}
    assert [identity.subject for identity in provisioning.identities] == [SUBJECT]


@pytest.mark.asyncio
async def test_me_resolves_the_principal_once_per_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with _client(monkeypatch) as (client, provisioning):
        token = sign(valid_claims())
        await client.get(ME, headers=_bearer(token))
        await client.get(ME, headers=_bearer(token))

    assert len(provisioning.identities) == 2


# --- failures -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("headers", "detail", "challenge"),
    [
        ({}, "Not authenticated", "Bearer"),
        (
            {"Authorization": "Basic dXNlcjpwYXNz"},
            "Invalid access token",
            'Bearer error="invalid_request"',
        ),
        (_bearer("not-a-jwt"), "Invalid access token", 'Bearer error="invalid_token"'),
        (
            _bearer(sign(valid_claims(exp=int(time.time()) - 3600))),
            "Invalid access token",
            'Bearer error="invalid_token"',
        ),
        (
            _bearer(sign(valid_claims(aud="https://other-api.example"))),
            "Invalid access token",
            'Bearer error="invalid_token"',
        ),
        (
            _bearer(sign(valid_claims(), key="untrusted-key", key_id="key-1")),
            "Invalid access token",
            'Bearer error="invalid_token"',
        ),
    ],
    ids=[
        "missing",
        "malformed",
        "invalid",
        "expired",
        "wrong-audience",
        "bad-signature",
    ],
)
@pytest.mark.asyncio
async def test_me_keeps_the_authentication_responses(
    monkeypatch: pytest.MonkeyPatch,
    headers: dict[str, str],
    detail: str,
    challenge: str,
) -> None:
    async with _client(monkeypatch) as (client, provisioning):
        response = await client.get(ME, headers=headers)

    assert response.status_code == 401
    assert response.json() == {"detail": detail}
    assert response.headers["WWW-Authenticate"] == challenge
    assert provisioning.identities == []


@pytest.mark.asyncio
async def test_me_keeps_503_when_keys_are_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = KeySetServer(lambda request: httpx.Response(503))
    async with _client(monkeypatch, server) as (client, provisioning):
        response = await client.get(ME, headers=_bearer(sign(valid_claims())))

    assert response.status_code == 503
    assert response.json() == {"detail": "Authentication is temporarily unavailable"}
    assert provisioning.identities == []


@pytest.mark.asyncio
async def test_me_answers_a_provisioning_failure_with_a_sanitized_500(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    token = sign(valid_claims())
    async with _client(monkeypatch, fail=True) as (client, provisioning):
        response = await client.get(ME, headers=_bearer(token))

    assert response.status_code == 500
    assert response.text == "Internal Server Error"
    assert "user_id" not in response.text
    assert len(provisioning.identities) == 1
    for value in (token, SUBJECT, "SELECT secret"):
        assert value not in response.text
        assert value not in caplog.text


@pytest.mark.asyncio
async def test_health_stays_public(monkeypatch: pytest.MonkeyPatch) -> None:
    async with _client(monkeypatch) as (client, provisioning):
        response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert provisioning.identities == []


# --- response model and contract ------------------------------------------------------


def test_response_model_holds_only_the_user_id() -> None:
    assert list(CurrentUserResponse.model_fields) == ["user_id"]
    with pytest.raises(ValidationError):
        CurrentUserResponse.model_validate(
            {"user_id": str(USER_ID), "subject": SUBJECT}
        )
    with pytest.raises(ValidationError):
        CurrentUserResponse.model_validate({"user_id": "not-a-uuid"})


def _route(application: FastAPI, path: str) -> APIRoute:
    pending: list[Any] = list(application.routes)
    while pending:
        route = pending.pop()
        if isinstance(route, APIRoute) and route.path == path:
            return route
        if (included := getattr(route, "original_router", None)) is not None:
            pending.extend(included.routes)
    raise AssertionError(f"no route {path}")


def test_me_route_is_get_only() -> None:
    route = _route(create_app(Settings(environment="test")), ME)

    assert route.methods == {"GET"}
    assert route.response_model is CurrentUserResponse


def test_openapi_documents_me_as_bearer_protected() -> None:
    document = build_openapi_document()
    operation = document["paths"][ME]["get"]

    assert set(document["paths"][ME]) == {"get"}
    assert operation["security"] == [{"AccessToken": []}]
    assert document["components"]["securitySchemes"] == {
        "AccessToken": {"scheme": "bearer", "type": "http"},
        "DemoSession": {"scheme": "Demo", "type": "http"},
    }
    assert set(operation["responses"]) == {"200", "401", "500", "503"}
    ok = operation["responses"]["200"]
    assert ok["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/CurrentUserResponse"
    }
    assert ok["headers"]["Cache-Control"]["schema"]["const"] == "no-store"
    assert "WWW-Authenticate" in operation["responses"]["401"]["headers"]
    schema = document["components"]["schemas"]["CurrentUserResponse"]
    assert schema["required"] == ["user_id"]
    assert set(schema["properties"]) == {"user_id"}
    assert schema["properties"]["user_id"]["format"] == "uuid"
    assert schema["additionalProperties"] is False


def test_openapi_keeps_health_public_and_security_per_route() -> None:
    document = build_openapi_document()

    assert "security" not in document
    assert "security" not in document["paths"]["/health"]["get"]
