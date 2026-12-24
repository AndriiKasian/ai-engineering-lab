"""Authentication at the HTTP edge and its wiring in the API composition root.

The application is the real one (``create_app``) with its lifespan running; only
the identity provider's key set is replaced by a synthetic ``MockTransport``. A
test-only route uses the authentication dependency, since Block 2.2 adds no
authenticated endpoint.
"""

import logging
import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from pydantic import SecretStr

import app.modules.identity as identity_module
from app.config import Settings
from app.main_api import create_app
from app.modules.identity import (
    VERIFIER_STATE_ATTRIBUTE,
    CurrentIdentity,
    IdentityConfigurationError,
)
from app.modules.identity.access_tokens import AccessTokenVerifier
from app.modules.identity.dependencies import get_access_token_verifier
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

MARKER = "Synthetic-Secret-7f3a9c"
KEY_SET = key_set(public_jwk("key-1"))

# Every API path (Tasks 1.2.3, 2.3.3, Block 2.5 and Task 3.8.1).
API_PATHS = {
    "/health",
    "/api/v1/me",
    "/api/v1/auth/demo-sessions",
    "/api/v1/auth/demo-sessions/current",
    "/api/v1/collections",
    "/api/v1/collections/{collection_id}",
    "/api/v1/conversations",
    "/api/v1/conversations/{conversation_id}",
    "/api/v1/conversations/{conversation_id}/runs",
    "/api/v1/chat/runs/{run_id}",
    "/api/v1/chat/runs/{run_id}/cancel",
    "/api/v1/models",
}


def _database_url() -> str:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
    return f"postgresql+psycopg://aiel_app:{MARKER}@127.0.0.1:{port}/aiel"


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "environment": "test",
        "database_url": SecretStr(_database_url()),
        **AUTH_SETTINGS,
    }
    values.update(overrides)
    return Settings(**values)


async def whoami(identity: CurrentIdentity) -> dict[str, str]:
    return {
        "issuer": identity.issuer,
        "subject": identity.subject,
        "client_id": identity.client_id,
    }


def _application(server: KeySetServer, **overrides: Any) -> FastAPI:
    application = create_app(
        _settings(**overrides), key_set_transport=server.transport()
    )
    application.add_api_route("/test/whoami", whoami, methods=["GET"])
    return application


@asynccontextmanager
async def _client(application: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    async with application.router.lifespan_context(application):
        transport = httpx.ASGITransport(app=application)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            yield client


async def _get(
    server: KeySetServer, headers: list[tuple[str, str]] | None = None
) -> httpx.Response:
    async with _client(_application(server)) as client:
        return await client.get("/test/whoami", headers=headers)


# --- successful authentication ----------------------------------------------------


@pytest.mark.parametrize("scheme", ["Bearer", "bearer", "BEARER"])
@pytest.mark.asyncio
async def test_valid_access_token_authenticates_the_request(scheme: str) -> None:
    server = KeySetServer(serving(KEY_SET))
    token = sign(valid_claims())

    response = await _get(server, [("Authorization", f"{scheme} {token}")])

    assert response.status_code == 200
    assert response.json() == {
        "issuer": SYNTHETIC_ISSUER,
        "subject": "auth0|synthetic-user-1",
        "client_id": SYNTHETIC_CLIENT_ID,
    }


# --- authentication failures ---------------------------------------------------------


@pytest.mark.asyncio
async def test_missing_credentials() -> None:
    server = KeySetServer(serving(KEY_SET))

    response = await _get(server)

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert response.json() == {"detail": "Not authenticated"}
    assert server.requests == []


@pytest.mark.parametrize(
    "headers",
    [
        [("Authorization", "Basic dXNlcjpwYXNz")],
        [("Authorization", "Bearer")],
        [("Authorization", "Bearer ")],
        [("Authorization", "Bearer  token")],
        [("Authorization", "Bearer a b")],
        [("Authorization", "Token abc")],
        [("Authorization", "Bearer a"), ("Authorization", "Bearer b")],
    ],
    ids=[
        "basic",
        "scheme-only",
        "empty-token",
        "double-space",
        "two-tokens",
        "other-scheme",
        "two-headers",
    ],
)
@pytest.mark.asyncio
async def test_malformed_credentials(headers: list[tuple[str, str]]) -> None:
    server = KeySetServer(serving(KEY_SET))

    response = await _get(server, headers)

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == 'Bearer error="invalid_request"'
    assert response.json() == {"detail": "Invalid access token"}
    assert server.requests == []


@pytest.mark.parametrize(
    "token",
    [
        sign(valid_claims(), headers={"typ": "JWT"}),
        sign(valid_claims(aud="https://other-api.example")),
        sign(valid_claims(client_id="OtherSpaClient")),
        sign(valid_claims(exp=1, iat=0)),
        sign(valid_claims(), key="untrusted-key"),
        sign(valid_claims(), algorithm="HS256"),
        "not-a-jwt",
    ],
    ids=[
        "id-token-type",
        "wrong-audience",
        "unauthorized-client",
        "expired",
        "unknown-key",
        "algorithm-confusion",
        "malformed",
    ],
)
@pytest.mark.asyncio
async def test_invalid_tokens_get_a_generic_401(token: str) -> None:
    server = KeySetServer(serving(KEY_SET))

    response = await _get(server, [("Authorization", f"Bearer {token}")])

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == 'Bearer error="invalid_token"'
    assert response.json() == {"detail": "Invalid access token"}


@pytest.mark.parametrize(
    "responder",
    [
        lambda request: httpx.Response(503),
        lambda request: httpx.Response(200, content=b"{}"),
    ],
    ids=["provider-error", "malformed-key-set"],
)
@pytest.mark.asyncio
async def test_unavailable_signing_keys_get_503(responder: Any) -> None:
    server = KeySetServer(responder)

    response = await _get(server, [("Authorization", f"Bearer {sign(valid_claims())}")])

    assert response.status_code == 503
    assert response.json() == {"detail": "Authentication is temporarily unavailable"}
    assert "WWW-Authenticate" not in response.headers


@pytest.mark.asyncio
async def test_responses_and_logs_never_contain_token_material(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    subject = "auth0|Synthetic-Subject-5e1d"
    key_id = "Synthetic-Kid-9a2b"
    tokens = [
        sign(valid_claims(sub=subject), key="untrusted", key_id=key_id),
        sign(valid_claims(sub=subject, aud="https://other.example")),
        sign(valid_claims(sub=subject)),
    ]
    responses: list[httpx.Response] = []
    for server in (
        KeySetServer(serving(KEY_SET)),
        KeySetServer(lambda request: httpx.Response(500)),
    ):
        async with _client(_application(server)) as client:
            for token in tokens:
                responses.append(
                    await client.get(
                        "/test/whoami", headers={"Authorization": f"Bearer {token}"}
                    )
                )

    assert {response.status_code for response in responses} == {200, 401, 503}
    rejected_bodies = "".join(
        response.text for response in responses if response.status_code != 200
    )
    for secret in (*tokens, *(token.split(".")[1] for token in tokens)):
        assert secret not in caplog.text
        assert secret not in rejected_bodies
    for value in (subject, key_id, "Authorization", "Bearer "):
        assert value not in caplog.text
    assert "unknown_signing_key" in caplog.text
    assert "invalid_audience" in caplog.text
    assert "signing_keys_unavailable" in caplog.text


# --- /health, startup and lifespan ---------------------------------------------------


@pytest.mark.asyncio
async def test_health_is_public_and_independent_of_the_identity_provider() -> None:
    server = KeySetServer(lambda request: httpx.Response(503))

    async with _client(_application(server)) as client:
        response = await client.get("/health")
        with_token = await client.get(
            "/health", headers={"Authorization": "Bearer not-a-jwt"}
        )

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert with_token.status_code == 200
    assert server.requests == []


@pytest.mark.asyncio
async def test_startup_fetches_no_keys() -> None:
    server = KeySetServer(serving(KEY_SET))
    application = _application(server)

    async with application.router.lifespan_context(application):
        verifier = getattr(application.state, VERIFIER_STATE_ATTRIBUTE)
        assert isinstance(verifier, AccessTokenVerifier)

    assert server.requests == []
    assert not hasattr(application.state, VERIFIER_STATE_ATTRIBUTE)


@pytest.mark.parametrize("missing", ["auth_issuer", "auth_audience", "auth_client_id"])
@pytest.mark.asyncio
async def test_startup_requires_the_authentication_settings(missing: str) -> None:
    server = KeySetServer(serving(KEY_SET))
    application = _application(server, **{missing: None})

    with pytest.raises(IdentityConfigurationError) as raised:
        async with application.router.lifespan_context(application):
            pass

    message = str(raised.value)
    assert "AIEL_AUTH_ISSUER" in message
    assert "AIEL_AUTH_AUDIENCE" in message
    assert "AIEL_AUTH_CLIENT_ID" in message
    assert MARKER not in message


def test_building_the_application_needs_no_authentication_settings() -> None:
    application = create_app(Settings(environment="test"))

    assert application.openapi()["paths"].keys() == API_PATHS


@pytest.mark.asyncio
async def test_application_instances_have_independent_verifiers() -> None:
    server = KeySetServer(serving(KEY_SET))
    first, second = _application(server), _application(server)

    async with (
        first.router.lifespan_context(first),
        second.router.lifespan_context(second),
    ):
        assert getattr(first.state, VERIFIER_STATE_ATTRIBUTE) is not getattr(
            second.state, VERIFIER_STATE_ATTRIBUTE
        )


def test_dependency_requires_the_running_lifespan() -> None:
    application = create_app(_settings())

    class _Request:
        app = application

    with pytest.raises(RuntimeError, match="lifespan is not running"):
        get_access_token_verifier(_Request())  # type: ignore[arg-type]


def test_public_interface_is_limited_to_its_consumers() -> None:
    assert set(identity_module.__all__) == {
        "CurrentIdentity",
        "VerifiedIdentity",
        "get_verified_identity",
        "CurrentPrincipal",
        "PrivatePrincipal",
        "get_private_principal",
        "CurrentChatPrincipal",
        "CurrentDemoPrincipal",
        "DemoPrincipal",
        "get_demo_principal",
        "IdentityConfigurationError",
        "VERIFIER_STATE_ATTRIBUTE",
        "create_access_token_verifier",
        "create_key_set_http_client",
        "create_identity_router",
        # Quota contract (Block 2.6).
        "PrivateQuotaPolicy",
        "DemoQuotaPolicy",
        "QuotaLimit",
        "QuotaExceededError",
        "consume_private_quota",
        "consume_demo_quota",
        "record_quota_rejection",
        # Session-anchored demo limits and the budget ledger (Block 3.6).
        "SessionLifetimeLimit",
        "BudgetLimits",
        "BudgetScope",
        "BudgetExceededError",
        "SettlementBasis",
        "SettlementResult",
        "reserve_budget",
        "settle_reservation",
        "release_reservation",
        "recover_reservation",
        "remaining_budget",
        "record_budget_rejection",
    }


@pytest.mark.asyncio
async def test_bearer_scheme_is_documented_for_authenticated_routes() -> None:
    application = _application(KeySetServer(serving(KEY_SET)))

    schema = application.openapi()

    assert schema["components"]["securitySchemes"]["AccessToken"] == {
        "type": "http",
        "scheme": "bearer",
    }
    assert schema["paths"]["/test/whoami"]["get"]["security"] == [{"AccessToken": []}]
