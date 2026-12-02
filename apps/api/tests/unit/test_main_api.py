"""Bootstrap tests for the API composition root."""

import httpx
import pytest
from fastapi import FastAPI

from app.main_api import API_TITLE, create_app


def test_create_app_returns_independent_instances() -> None:
    first = create_app()
    second = create_app()

    assert isinstance(first, FastAPI)
    assert first is not second


def test_openapi_document_has_valid_structure() -> None:
    schema = create_app().openapi()

    assert schema["openapi"].startswith("3.")
    assert schema["info"]["title"] == API_TITLE
    assert isinstance(schema["info"]["version"], str)
    assert schema["info"]["version"]
    assert isinstance(schema["paths"], dict)


@pytest.mark.asyncio
async def test_unknown_route_returns_404() -> None:
    transport = httpx.ASGITransport(app=create_app())
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as client:
        response = await client.get("/not-a-route")

    assert response.status_code == 404
