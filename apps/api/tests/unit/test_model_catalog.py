"""The model catalog (Task 3.9.2 prerequisite): contents, availability, contract.

The catalog is derived from the Model Registry, the shared eligibility rules and
the gateway's provider configuration; nothing is invented here. The endpoint is
tested through the real application in ``tests/integration/test_model_catalog.py``.
"""

from dataclasses import replace

import pytest

from app.infrastructure.llm import MODEL_REGISTRY
from app.infrastructure.llm.contracts import DATA_CLASS_FOR_PRINCIPAL
from app.infrastructure.llm.eligibility import model_refusal
from app.infrastructure.llm.registry import ModelRegistry, PrincipalKind, Provider
from app.infrastructure.llm.router import ROUTING_POLICY_TABLE
from app.main_api import create_app
from app.modules.conversations.catalog import CatalogModel, ModelCatalog, build_catalog
from tests.support.llm import enabled, enabled_registry

BOTH = {Provider.OPENAI, Provider.ANTHROPIC}


def _catalog(
    registry: ModelRegistry,
    kind: PrincipalKind,
    configured: set[Provider] | frozenset[Provider] = frozenset(BOTH),
) -> ModelCatalog:
    return build_catalog(registry, ROUTING_POLICY_TABLE, kind, configured.__contains__)


def _by_key(catalog: ModelCatalog) -> dict[str, CatalogModel]:
    return {model.key: model for model in catalog.models}


def test_the_shipped_catalog_reports_the_registrys_own_state() -> None:
    """With the real registry: whatever is enabled is reported as the rules say,
    and no private-data approval exists, so the private kind has no available model."""
    for kind in PrincipalKind:
        for model in _catalog(MODEL_REGISTRY, kind).models:
            entry = MODEL_REGISTRY.get(model.key)
            refusal = model_refusal(entry, kind, DATA_CLASS_FOR_PRINCIPAL[kind], None)
            assert model.available == (refusal is None)
    assert not any(
        m.available for m in _catalog(MODEL_REGISTRY, PrincipalKind.PRIVATE).models
    )
    assert not any(e.policy.private_data_approved for e in MODEL_REGISTRY.entries())


def test_only_models_the_principal_kind_may_use_are_listed() -> None:
    for kind in PrincipalKind:
        expected = {
            entry.key
            for entry in MODEL_REGISTRY.entries()
            if entry.policy.max_output_tokens_for(kind) is not None
        }
        assert set(_by_key(_catalog(MODEL_REGISTRY, kind))) == expected
    demo = set(_by_key(_catalog(MODEL_REGISTRY, PrincipalKind.DEMO)))
    private = set(_by_key(_catalog(MODEL_REGISTRY, PrincipalKind.PRIVATE)))
    assert demo < private  # the demo kind has a strict subset


def test_availability_follows_the_registry_and_the_configured_providers() -> None:
    registry = enabled_registry()
    for kind in PrincipalKind:
        catalog = _catalog(registry, kind)
        assert catalog.models
        assert all(m.available and m.unavailable_reason is None for m in catalog.models)

    only_openai = _by_key(_catalog(registry, PrincipalKind.PRIVATE, {Provider.OPENAI}))
    for key, model in only_openai.items():
        if model.provider == "openai":
            assert model.available, key
        else:
            assert not model.available
            assert model.unavailable_reason == "provider_not_configured"


def test_every_verdict_is_the_shared_eligibility_rule() -> None:
    """The catalog never decides on its own: it reports the rule admission applies."""
    entries = [
        enabled(entry, private_data=index % 2 == 0)
        for index, entry in enumerate(MODEL_REGISTRY.entries())
    ]
    registry = ModelRegistry("test-mixed", entries)
    for kind in PrincipalKind:
        for model in _catalog(registry, kind).models:
            refusal = model_refusal(
                registry.get(model.key), kind, DATA_CLASS_FOR_PRINCIPAL[kind], None
            )
            assert model.available == (refusal is None)
            assert model.unavailable_reason == (
                None if refusal is None else refusal.value
            )


def test_private_data_approval_only_gates_the_private_kind() -> None:
    entries = [enabled(entry, private_data=False) for entry in MODEL_REGISTRY.entries()]
    registry = ModelRegistry("test-unapproved", entries)

    private = _catalog(registry, PrincipalKind.PRIVATE)
    demo = _catalog(registry, PrincipalKind.DEMO)

    assert {m.unavailable_reason for m in private.models} == {
        "provider_not_approved_for_data"
    }
    assert all(m.available for m in demo.models)


def test_a_disabled_model_among_enabled_ones_is_marked_individually() -> None:
    entries = list(enabled_registry().entries())
    off = entries[0]
    entries[0] = replace(off, policy=replace(off.policy, execution_enabled=False))
    catalog = _catalog(ModelRegistry("test-one-off", entries), PrincipalKind.PRIVATE)

    flags = {m.key: (m.available, m.unavailable_reason) for m in catalog.models}
    assert flags[off.key] == (False, "model_not_enabled")
    assert all(ok for key, (ok, _) in flags.items() if key != off.key)


def test_output_limits_and_context_come_from_the_registry_for_the_kind() -> None:
    registry = enabled_registry()
    for kind in PrincipalKind:
        for model in _catalog(registry, kind).models:
            entry = registry.get(model.key)
            cap = entry.policy.max_output_tokens_for(kind)
            assert cap is not None
            assert model.max_output_tokens == min(cap, entry.spec.max_output_tokens)
            assert model.context_window_tokens == entry.spec.context_window_tokens
            assert model.name == entry.spec.provider_model_id
            assert model.key == f"{model.provider}:{model.name}"


def test_policies_are_those_the_kind_may_select() -> None:
    assert set(_catalog(MODEL_REGISTRY, PrincipalKind.PRIVATE).policies) == {
        "rule.cost_first",
        "rule.balanced",
        "budget.aware",
    }
    assert set(_catalog(MODEL_REGISTRY, PrincipalKind.DEMO).policies) == {
        "rule.cost_first",
        "budget.aware",
    }


def test_the_response_carries_no_internal_or_sensitive_metadata() -> None:
    dumped = _catalog(enabled_registry(), PrincipalKind.PRIVATE).model_dump_json()
    text = dumped.lower()
    for forbidden in (
        "price",
        "micro_usd",
        "usd",
        "pricing",
        "source",
        "http",
        "key_set",
        "api_key",
        "secret",
        "registry_version",
        "inference_verified",
        "private_data_approved",
        "execution_enabled",
        "data_handling",
    ):
        assert forbidden not in text.replace('"key"', ""), forbidden
    assert set(CatalogModel.model_fields) == {
        "key",
        "provider",
        "name",
        "available",
        "unavailable_reason",
        "max_output_tokens",
        "context_window_tokens",
    }
    assert set(ModelCatalog.model_fields) == {"models", "policies"}


def test_the_endpoint_is_published_with_its_contract() -> None:
    document = create_app().openapi()
    operation = document["paths"]["/api/v1/models"]["get"]

    assert set(document["paths"]["/api/v1/models"]) == {"get"}
    assert operation["responses"]["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ModelCatalog"
    }
    assert "401" in operation["responses"]
    schemas = document["components"]["schemas"]
    assert schemas["ModelCatalog"]["additionalProperties"] is False
    assert schemas["CatalogModel"]["additionalProperties"] is False
    assert set(schemas["CatalogModel"]["properties"]) == set(CatalogModel.model_fields)


@pytest.mark.parametrize("kind", list(PrincipalKind))
def test_the_catalog_is_deterministic(kind: PrincipalKind) -> None:
    registry = enabled_registry()

    assert _catalog(registry, kind) == _catalog(registry, kind)
