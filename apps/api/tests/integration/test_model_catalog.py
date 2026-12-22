"""``GET /api/v1/models`` through the real application (Task 3.9.2 prerequisite).

The catalog is read from the Model Registry and the configured providers with real
authentication (demo session and private bearer token); scripted adapters only
mark providers as configured, and no request leaves the process.
"""

from typing import Any

import pytest
from alembic.config import Config
from pydantic import SecretStr

from app.infrastructure.llm import Provider
from tests.integration.test_chat_runs import Script, _demo_headers, _serve
from tests.support.identity import sign, valid_claims

MODELS = "/api/v1/models"
MODEL_FIELDS = {
    "key",
    "provider",
    "name",
    "available",
    "unavailable_reason",
    "max_output_tokens",
    "context_window_tokens",
}


def _bearer(subject: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {sign(valid_claims(sub=subject))}"}


@pytest.mark.asyncio
async def test_the_catalog_needs_authentication(
    migrated: Config, app_url: SecretStr
) -> None:
    async with _serve(app_url) as app:
        for headers in ({}, {"Authorization": "Demo not-a-session"}):
            response = await app.client.get(MODELS, headers=headers)
            assert response.status_code == 401


@pytest.mark.asyncio
async def test_a_demo_caller_sees_its_models_with_their_availability(
    migrated: Config, app_url: SecretStr
) -> None:
    async with _serve(app_url) as app:  # only the OpenAI adapter is configured
        response = await app.client.get(MODELS, headers=await _demo_headers(app))

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body: dict[str, Any] = response.json()
    assert set(body) == {"models", "policies"}
    assert set(body["policies"]) == {"rule.cost_first", "budget.aware"}
    models = {m["key"]: m for m in body["models"]}
    assert models
    for model in models.values():
        assert set(model) == MODEL_FIELDS
        assert model["max_output_tokens"] > 0
    openai = [m for m in models.values() if m["provider"] == "openai"]
    other = [m for m in models.values() if m["provider"] != "openai"]
    assert openai
    assert all(m["available"] and m["unavailable_reason"] is None for m in openai)
    assert other
    assert all(
        not m["available"] and m["unavailable_reason"] == "provider_not_configured"
        for m in other
    )


@pytest.mark.asyncio
async def test_the_kinds_see_different_catalogs(
    migrated: Config, app_url: SecretStr
) -> None:
    adapters = {
        Provider.OPENAI: Script(Provider.OPENAI),
        Provider.ANTHROPIC: Script(Provider.ANTHROPIC),
    }
    async with _serve(app_url, adapters=adapters) as app:
        demo = (await app.client.get(MODELS, headers=await _demo_headers(app))).json()
        private = (
            await app.client.get(MODELS, headers=_bearer("auth0|catalog"))
        ).json()

    demo_keys = {m["key"] for m in demo["models"]}
    private_keys = {m["key"] for m in private["models"]}
    assert demo_keys < private_keys  # the demo kind may use a strict subset
    assert set(private["policies"]) == {
        "rule.cost_first",
        "rule.balanced",
        "budget.aware",
    }
    assert set(demo["policies"]) == {"rule.cost_first", "budget.aware"}
    assert all(m["available"] for m in demo["models"] + private["models"])
    by_key = {m["key"]: m for m in private["models"]}
    # The caller's own output cap, never another kind's.
    for model in demo["models"]:
        assert model["max_output_tokens"] <= by_key[model["key"]]["max_output_tokens"]


@pytest.mark.asyncio
async def test_with_no_provider_configured_nothing_is_available_and_nothing_leaks(
    migrated: Config, app_url: SecretStr
) -> None:
    async with _serve(app_url, adapters={}) as app:
        response = await app.client.get(MODELS, headers=await _demo_headers(app))

    body = response.json()
    assert body["models"]
    assert not any(m["available"] for m in body["models"])
    assert {m["unavailable_reason"] for m in body["models"]} == {
        "provider_not_configured"
    }
    text = response.text.lower()
    for forbidden in ("price", "usd", "secret", "api_key", "version", "http"):
        assert forbidden not in text.replace('"key"', ""), forbidden
