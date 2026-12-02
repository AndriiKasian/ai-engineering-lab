"""Tests for the ``GET /health`` availability endpoint."""

from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute

from app.api import create_health_router
from app.config import Settings
from app.main_api import create_app

# Keyword arguments, not ``Settings`` instances: building settings at collection
# time would run before the isolation fixture in ``conftest.py``.
VALID_SETTINGS: list[Any] = [
    pytest.param({}, id="defaults-production"),
    pytest.param(
        {
            "app_name": "Other API",
            "app_version": "2.3.4-rc.1+build.5",
            "environment": "development",
            "debug": True,
            "api_docs_enabled": True,
        },
        id="development-debug-docs",
    ),
    pytest.param({"environment": "test"}, id="test-no-docs"),
    pytest.param({"environment": "test", "api_docs_enabled": True}, id="test-docs"),
]


async def _request(application: FastAPI, method: str, path: str) -> httpx.Response:
    transport = httpx.ASGITransport(app=application)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as client:
        return await client.request(method, path)


def _health_routes(application: FastAPI) -> list[APIRoute]:
    """Collect the ``/health`` routes of an application, included routers too.

    FastAPI 0.165 keeps an included router behind a wrapper that references the
    original router (``original_router``) instead of copying its routes.
    """
    found: list[APIRoute] = []
    pending: list[Any] = list(application.routes)
    while pending:
        route = pending.pop()
        if isinstance(route, APIRoute):
            if route.path == "/health":
                found.append(route)
        elif (included := getattr(route, "original_router", None)) is not None:
            pending.extend(included.routes)
    return found


def _health_response_schema(application: FastAPI) -> dict[str, Any]:
    document = application.openapi()
    schema: dict[str, Any] = document["paths"]["/health"]["get"]["responses"]["200"][
        "content"
    ]["application/json"]["schema"]
    if "$ref" in schema:
        name = schema["$ref"].removeprefix("#/components/schemas/")
        schema = document["components"]["schemas"][name]
    return schema


# --- response -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_health_returns_ok() -> None:
    response = await _request(create_app(), "GET", "/health")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.json() == {"status": "ok"}


@pytest.mark.asyncio
@pytest.mark.parametrize("settings_kwargs", VALID_SETTINGS)
async def test_health_response_is_identical_for_all_valid_settings(
    settings_kwargs: dict[str, Any],
) -> None:
    settings = Settings(**settings_kwargs)
    response = await _request(create_app(settings), "GET", "/health")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.content == b'{"status":"ok"}'
    for value in (settings.app_name, settings.app_version, settings.environment):
        assert value not in response.text


@pytest.mark.asyncio
async def test_health_uses_settings_from_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AIEL_ENVIRONMENT", "development")
    monkeypatch.setenv("AIEL_API_DOCS_ENABLED", "true")

    response = await _request(create_app(), "GET", "/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
async def test_other_methods_are_not_allowed(method: str) -> None:
    response = await _request(create_app(), method, "/health")

    assert response.status_code == 405


@pytest.mark.asyncio
async def test_health_is_not_under_api_v1() -> None:
    response = await _request(create_app(), "GET", "/api/v1/health")

    assert response.status_code == 404


# --- OpenAPI contract ---------------------------------------------------------


@pytest.mark.parametrize("docs", [True, False])
def test_openapi_includes_health_regardless_of_docs(docs: bool) -> None:
    application = create_app(Settings(environment="development", api_docs_enabled=docs))

    path_item = application.openapi()["paths"]["/health"]

    assert set(path_item) == {"get"}
    assert "security" not in path_item["get"]
    assert set(path_item["get"]["responses"]) == {"200"}


@pytest.mark.parametrize("docs", [True, False])
def test_openapi_health_response_schema(docs: bool) -> None:
    application = create_app(Settings(environment="development", api_docs_enabled=docs))

    schema = _health_response_schema(application)

    assert schema["type"] == "object"
    assert set(schema["properties"]) == {"status"}
    assert schema["required"] == ["status"]
    status = schema["properties"]["status"]
    allowed = [status["const"]] if "const" in status else status["enum"]
    assert allowed == ["ok"]


@pytest.mark.asyncio
async def test_served_openapi_document_includes_health() -> None:
    application = create_app(Settings(environment="development", api_docs_enabled=True))

    response = await _request(application, "GET", "/openapi.json")

    assert response.status_code == 200
    assert "/health" in response.json()["paths"]


@pytest.mark.asyncio
async def test_health_served_when_docs_disabled() -> None:
    application = create_app(Settings(environment="development"))

    assert (await _request(application, "GET", "/openapi.json")).status_code == 404
    assert (await _request(application, "GET", "/health")).status_code == 200


# --- application independence -------------------------------------------------


def test_each_application_has_exactly_one_health_route() -> None:
    applications = [create_app() for _ in range(3)]

    for application in applications:
        routes = _health_routes(application)
        assert len(routes) == 1
        assert routes[0].methods == {"GET"}
        assert len(application.openapi()["paths"]["/health"]) == 1
    routes = [_health_routes(application)[0] for application in applications]
    assert len({id(route) for route in routes}) == len(routes)


def test_health_router_is_new_for_every_call() -> None:
    first = create_health_router()
    second = create_health_router()

    assert first is not second
    assert len(first.routes) == len(second.routes) == 1


@pytest.mark.asyncio
async def test_applications_serve_health_independently() -> None:
    first = create_app(Settings(app_name="First API"))
    second = create_app(Settings(environment="development", api_docs_enabled=True))

    for application in (first, second):
        response = await _request(application, "GET", "/health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}
