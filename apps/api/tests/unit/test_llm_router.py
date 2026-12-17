"""Model Router (Block 3.7): selection, refusals, determinism and validation.

Pure unit tests: no database, no provider, no network. The shipped catalog is
used where its current state matters (three enabled models, no private-data
approval); otherwise test registries are built from copies of its entries.
"""

import contextlib
from dataclasses import replace
from decimal import Decimal
from types import MappingProxyType
from typing import Any

import pytest
from pydantic import BaseModel, ConfigDict

from app.infrastructure.llm import (
    MODEL_REGISTRY,
    ROUTING_POLICY_TABLE,
    AutomaticSelection,
    CapabilityStatus,
    DataClass,
    LLMRequest,
    ManualSelection,
    ModelEntry,
    ModelRegistry,
    ModelRouter,
    PriceSet,
    PrincipalKind,
    RoutingDecision,
    RoutingPolicy,
    RoutingPolicyTable,
    RoutingReason,
    RoutingRefusalCode,
    RoutingRefusalError,
    RoutingRequest,
    SelectionMode,
    StructuredOutput,
    check_eligibility,
)
from tests.support.llm import (
    LUNA,
    NOW,
    SOL,
    SONNET,
    TEST_REGISTRY_VERSION,
    enabled,
    enabled_registry,
    request,
)

HAIKU = "anthropic:claude-haiku-5-5"
PRIVATE = PrincipalKind.PRIVATE
DEMO = PrincipalKind.DEMO
CAP = {PRIVATE: 2048, DEMO: 512}


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answer: str


ANSWER = StructuredOutput.from_model(Answer)


def routing(
    selection: ManualSelection | AutomaticSelection,
    kind: PrincipalKind = DEMO,
    *,
    llm_request: LLMRequest | None = None,
    remaining: int | None = None,
    output_cap: int | None = None,
) -> RoutingRequest:
    return RoutingRequest(
        selection=selection,
        request=llm_request or request(),
        principal_kind=kind,
        data_class=DataClass.PRIVATE if kind is PRIVATE else DataClass.DEMO,
        output_cap=output_cap or CAP[kind],
        now=NOW,
        remaining_budget_micro_usd=remaining,
    )


def auto(policy: RoutingPolicy) -> AutomaticSelection:
    return AutomaticSelection(policy)


def refusal(router: ModelRouter, req: RoutingRequest) -> RoutingRefusalError:
    with pytest.raises(RoutingRefusalError) as raised:
        router.route(req)
    return raised.value


def worst_case(registry: ModelRegistry, key: str, req: RoutingRequest) -> int:
    result = check_eligibility(
        registry.get(key),
        req.request,
        req.principal_kind,
        req.data_class,
        req.output_cap,
        req.now.date(),
    )
    return result.estimate.worst_case_micro_usd


def priced(entry: ModelEntry, *, input_rate: str, output_rate: str) -> ModelEntry:
    """A copy of ``entry`` with new standard input and output rates.

    Long-context rates are raised to twice the new rates, so they stay at or
    above the standard tier as the registry requires.
    """
    new_input, new_output = Decimal(input_rate), Decimal(output_rate)

    def reprice(price_set: PriceSet) -> PriceSet:
        long_context = price_set.long_context
        if long_context is not None:
            long_context = replace(
                long_context,
                rates=replace(
                    long_context.rates, input=2 * new_input, output=2 * new_output
                ),
            )
        return replace(
            price_set,
            standard=replace(price_set.standard, input=new_input, output=new_output),
            long_context=long_context,
        )

    return replace(entry, price_sets=tuple(reprice(p) for p in entry.price_sets))


def without(entry: ModelEntry, **policy: Any) -> ModelEntry:
    return replace(entry, policy=replace(entry.policy, **policy))


# --- the shipped catalog -------------------------------------------------------


def test_shipped_catalog_refuses_every_private_request() -> None:
    router = ModelRouter(MODEL_REGISTRY)
    manual = refusal(router, routing(ManualSelection(SOL), PRIVATE))
    assert manual.code is RoutingRefusalCode.PROVIDER_NOT_APPROVED_FOR_DATA
    for policy in RoutingPolicy:
        remaining = 10**9 if policy is RoutingPolicy.BUDGET_AWARE else None
        refused = refusal(router, routing(auto(policy), PRIVATE, remaining=remaining))
        assert refused.code is RoutingRefusalCode.NO_ELIGIBLE_MODEL
        assert refused.exclusions == (
            ("model_not_enabled", 1),
            ("provider_not_approved_for_data", 3),
        )


def test_demo_cost_first_breaks_the_luna_haiku_tie_by_catalog_order() -> None:
    router = ModelRouter(MODEL_REGISTRY)
    req = routing(auto(RoutingPolicy.COST_FIRST))
    # The tie is real for this request: identical worst-case estimates.
    assert worst_case(MODEL_REGISTRY, LUNA, req) == worst_case(
        MODEL_REGISTRY, HAIKU, req
    )
    decision = router.route(req)
    assert decision.model_key == LUNA  # listed first in the catalog
    assert decision.reason is RoutingReason.CHEAPEST_ELIGIBLE
    assert (decision.candidate_count, decision.eligible_count) == (4, 2)


def test_shipped_catalog_demo_budget_aware_prefers_haiku_when_it_fits() -> None:
    router = ModelRouter(MODEL_REGISTRY)
    decision = router.route(routing(auto(RoutingPolicy.BUDGET_AWARE), remaining=10**6))
    assert decision.model_key == HAIKU
    assert decision.reason is RoutingReason.BUDGET_FIT_PREFERRED
    # The snapshot is recorded so admission can replay the decision exactly.
    assert decision.budget_snapshot_micro_usd == 10**6
    assert (
        router.route(routing(ManualSelection(HAIKU))).budget_snapshot_micro_usd is None
    )


def test_demo_principals_may_not_use_rule_balanced() -> None:
    refused = refusal(
        ModelRouter(MODEL_REGISTRY), routing(auto(RoutingPolicy.BALANCED))
    )
    assert refused.code is RoutingRefusalCode.POLICY_NOT_ALLOWED
    assert refused.exclusions == ()


def test_disabled_and_private_only_models_are_never_selected_for_demo() -> None:
    router = ModelRouter(MODEL_REGISTRY)
    assert refusal(router, routing(ManualSelection(SONNET))).code is (
        RoutingRefusalCode.MODEL_NOT_ENABLED
    )
    assert refusal(router, routing(ManualSelection(SOL))).code is (
        RoutingRefusalCode.MODEL_NOT_ALLOWED
    )
    for policy in (RoutingPolicy.COST_FIRST, RoutingPolicy.BUDGET_AWARE):
        remaining = 10**9 if policy is RoutingPolicy.BUDGET_AWARE else None
        decision = router.route(routing(auto(policy), remaining=remaining))
        assert decision.model_key in {LUNA, HAIKU}


# --- manual selection -----------------------------------------------------------


def test_manual_selection_is_never_substituted() -> None:
    # Haiku is made much cheaper, yet a manual Luna request stays Luna.
    registry = enabled_registry(
        **{
            HAIKU: priced(
                enabled(MODEL_REGISTRY.get(HAIKU)),
                input_rate="0.01",
                output_rate="0.01",
            )
        }
    )
    decision = ModelRouter(registry).route(routing(ManualSelection(LUNA)))
    assert decision.model_key == LUNA
    assert decision.mode is SelectionMode.MANUAL
    assert decision.requested_model_key == LUNA
    assert decision.policy is None
    assert decision.reason is RoutingReason.MANUAL_SELECTION
    assert (decision.candidate_count, decision.eligible_count) == (1, 1)


@pytest.mark.parametrize(
    ("key", "kind", "expected"),
    [
        ("openai:unknown", DEMO, RoutingRefusalCode.MODEL_NOT_ALLOWED),
        (SOL, DEMO, RoutingRefusalCode.MODEL_NOT_ALLOWED),
        (SONNET, PRIVATE, RoutingRefusalCode.MODEL_NOT_ENABLED),
    ],
)
def test_manual_refusals_name_the_specific_rule(
    key: str, kind: PrincipalKind, expected: RoutingRefusalCode
) -> None:
    registry = enabled_registry(**{SONNET: MODEL_REGISTRY.get(SONNET)})
    assert refusal(ModelRouter(registry), routing(ManualSelection(key), kind)).code is (
        expected
    )


def test_manual_selection_requires_the_requested_capability() -> None:
    haiku = enabled(MODEL_REGISTRY.get(HAIKU))
    unverified = replace(
        haiku,
        spec=replace(
            haiku.spec,
            capabilities=replace(
                haiku.spec.capabilities, structured_output=CapabilityStatus.UNVERIFIED
            ),
        ),
    )
    router = ModelRouter(enabled_registry(**{HAIKU: unverified}))
    structured = routing(ManualSelection(HAIKU), llm_request=request(structured=ANSWER))
    assert refusal(router, structured).code is RoutingRefusalCode.CAPABILITY_MISSING
    assert router.route(routing(ManualSelection(HAIKU))).model_key == HAIKU


def test_context_limit_excludes_a_model() -> None:
    luna = enabled(MODEL_REGISTRY.get(LUNA))
    small = replace(
        luna,
        spec=replace(
            luna.spec,
            context_window_tokens=4_000,
            max_input_tokens=2_000,
            max_output_tokens=2_048,
        ),
        price_sets=tuple(replace(p, long_context=None) for p in luna.price_sets),
    )
    router = ModelRouter(enabled_registry(**{LUNA: small}))
    long_text = request("x" * 3_000)  # about 3,500 estimated input tokens
    assert refusal(
        router, routing(ManualSelection(LUNA), llm_request=long_text)
    ).code is (RoutingRefusalCode.CONTEXT_EXCEEDED)
    assert router.route(routing(ManualSelection(LUNA))).model_key == LUNA
    decision = router.route(
        routing(auto(RoutingPolicy.COST_FIRST), llm_request=long_text)
    )
    assert decision.model_key == HAIKU
    assert decision.eligible_count == 1


# --- automatic selection: private principals -------------------------------------


def test_balanced_prefers_the_configured_private_model() -> None:
    decision = ModelRouter(enabled_registry()).route(
        routing(auto(RoutingPolicy.BALANCED), PRIVATE)
    )
    assert decision.model_key == SOL
    assert decision.reason is RoutingReason.PREFERRED_ELIGIBLE
    assert decision.mode is SelectionMode.AUTOMATIC
    assert decision.policy is RoutingPolicy.BALANCED
    assert decision.requested_model_key is None


def test_balanced_uses_the_cheapest_model_when_the_preference_is_ineligible() -> None:
    registry = enabled_registry(
        **{SOL: without(enabled(MODEL_REGISTRY.get(SOL)), execution_enabled=False)}
    )
    decision = ModelRouter(registry).route(
        routing(auto(RoutingPolicy.BALANCED), PRIVATE)
    )
    assert decision.model_key == LUNA  # Luna and Haiku tie; Luna is listed first
    assert decision.reason is RoutingReason.PREFERRED_INELIGIBLE_CHEAPEST


def test_cost_first_ranks_by_the_request_specific_worst_case() -> None:
    # Luna: cheap input, expensive output. Haiku: the reverse. Which one is
    # cheaper depends on the request, not on a list price.
    registry = enabled_registry(
        **{
            LUNA: priced(
                enabled(MODEL_REGISTRY.get(LUNA)), input_rate="0.10", output_rate="5.00"
            ),
            HAIKU: priced(
                enabled(MODEL_REGISTRY.get(HAIKU)),
                input_rate="2.00",
                output_rate="0.50",
            ),
        }
    )
    router = ModelRouter(registry)
    short = routing(auto(RoutingPolicy.COST_FIRST), output_cap=512)
    long_input = routing(
        auto(RoutingPolicy.COST_FIRST),
        llm_request=request("x" * 200_000),
        output_cap=16,
    )
    assert router.route(short).model_key == HAIKU
    assert router.route(long_input).model_key == LUNA
    for req in (short, long_input):
        decision = router.route(req)
        assert decision.estimated_worst_case_micro_usd == worst_case(
            registry, decision.model_key, req
        )


# --- budget.aware -----------------------------------------------------------------


def test_budget_aware_takes_the_preference_if_it_fits_else_the_cheapest_fit() -> None:
    registry = enabled_registry()
    router = ModelRouter(registry)
    probe = routing(auto(RoutingPolicy.BUDGET_AWARE), PRIVATE, remaining=0)
    sol, luna = worst_case(registry, SOL, probe), worst_case(registry, LUNA, probe)
    assert luna < sol

    def route(remaining: int) -> RoutingDecision:
        return router.route(
            routing(auto(RoutingPolicy.BUDGET_AWARE), PRIVATE, remaining=remaining)
        )

    assert route(sol).model_key == SOL
    assert route(sol).reason is RoutingReason.BUDGET_FIT_PREFERRED
    assert route(sol - 1).model_key == LUNA
    assert route(sol - 1).reason is RoutingReason.BUDGET_FIT_CHEAPEST
    assert route(luna).model_key == LUNA


@pytest.mark.parametrize("remaining", [0, -5_000])
def test_budget_aware_refuses_when_nothing_fits_the_snapshot(remaining: int) -> None:
    refused = refusal(
        ModelRouter(MODEL_REGISTRY),
        routing(auto(RoutingPolicy.BUDGET_AWARE), remaining=remaining),
    )
    assert refused.code is RoutingRefusalCode.BUDGET_INSUFFICIENT
    assert refused.exclusions == (("model_not_allowed", 1), ("model_not_enabled", 1))


# --- determinism and recorded metadata -----------------------------------------------


def test_routing_is_deterministic_and_records_versions() -> None:
    router = ModelRouter(MODEL_REGISTRY)
    req = routing(auto(RoutingPolicy.COST_FIRST))
    first, second = router.route(req), router.route(req)
    assert first == second
    assert first.registry_version == MODEL_REGISTRY.version
    assert first.policy_version == ROUTING_POLICY_TABLE.version


def test_catalog_order_is_the_tie_breaker() -> None:
    entries = [enabled(e) for e in MODEL_REGISTRY.entries()]
    reordered = sorted(entries, key=lambda e: e.key != HAIKU)  # Haiku first
    router = ModelRouter(ModelRegistry(TEST_REGISTRY_VERSION, reordered))
    decision = router.route(routing(auto(RoutingPolicy.COST_FIRST)))
    assert decision.model_key == HAIKU


def test_refusal_codes_and_reasons_are_safe_values() -> None:
    for enum_type in (RoutingRefusalCode, RoutingReason, RoutingPolicy, SelectionMode):
        for member in enum_type:
            assert member.value.replace(".", "_").replace("_", "").isalpha()
            assert member.value == member.value.lower()


# --- untrusted input fails closed ---------------------------------------------------


@pytest.mark.parametrize(
    "change",
    [
        {"principal_kind": "demo"},
        {"data_class": "demo"},
        {"data_class": DataClass.PRIVATE},  # does not match a demo principal
        {"now": NOW.replace(tzinfo=None)},
        {"selection": "rule.cost_first"},
        {"selection": AutomaticSelection("rule.cost_first")},  # type: ignore[arg-type]
        {"selection": ManualSelection(1)},  # type: ignore[arg-type]
        {"request": "hello"},
    ],
)
def test_routing_request_rejects_untrusted_values(change: dict[str, Any]) -> None:
    values: dict[str, Any] = {
        "selection": auto(RoutingPolicy.COST_FIRST),
        "request": request(),
        "principal_kind": DEMO,
        "data_class": DataClass.DEMO,
        "output_cap": 512,
        "now": NOW,
    }
    values.update(change)
    with pytest.raises(TypeError):
        RoutingRequest(**values)


def test_budget_snapshot_is_only_for_budget_aware() -> None:
    with pytest.raises(ValueError, match=r"only budget\.aware"):
        routing(ManualSelection(LUNA), remaining=1_000)
    with pytest.raises(ValueError, match=r"only budget\.aware"):
        routing(auto(RoutingPolicy.COST_FIRST), remaining=1_000)
    for snapshot in (None, True, "1000"):
        with pytest.raises(TypeError):
            routing(auto(RoutingPolicy.BUDGET_AWARE), remaining=snapshot)  # type: ignore[arg-type]


@pytest.mark.parametrize("cap", [0, -1, True])
def test_output_cap_must_be_a_positive_integer(cap: int) -> None:
    with pytest.raises(ValueError, match="output_cap"):
        ModelRouter(MODEL_REGISTRY).route(
            replace(routing(ManualSelection(LUNA)), output_cap=cap)
        )


def test_router_rejects_a_policy_table_that_does_not_match_the_registry() -> None:
    unknown = replace(
        ROUTING_POLICY_TABLE,
        preferred=MappingProxyType({PRIVATE: "openai:unknown", DEMO: HAIKU}),
    )
    with pytest.raises(ValueError, match="outside the registry"):
        ModelRouter(MODEL_REGISTRY, unknown)
    missing_kind = RoutingPolicyTable(
        version="t",
        allowed=MappingProxyType({PRIVATE: frozenset(RoutingPolicy)}),
        preferred=MappingProxyType({PRIVATE: SOL}),
    )
    with pytest.raises(ValueError, match="allowed policies"):
        ModelRouter(MODEL_REGISTRY, missing_kind)
    no_preference = RoutingPolicyTable(
        version="t",
        allowed=MappingProxyType(
            {PRIVATE: frozenset(RoutingPolicy), DEMO: frozenset()}
        ),
        preferred=MappingProxyType({}),
    )
    with pytest.raises(ValueError, match="preferred model"):
        ModelRouter(MODEL_REGISTRY, no_preference)


def test_shipped_policy_table_matches_the_approved_policy() -> None:
    assert ROUTING_POLICY_TABLE.allowed[PRIVATE] == frozenset(RoutingPolicy)
    assert ROUTING_POLICY_TABLE.allowed[DEMO] == frozenset(
        {RoutingPolicy.COST_FIRST, RoutingPolicy.BUDGET_AWARE}
    )
    assert dict(ROUTING_POLICY_TABLE.preferred) == {PRIVATE: SOL, DEMO: HAIKU}
    with pytest.raises(TypeError):
        ROUTING_POLICY_TABLE.preferred[DEMO] = LUNA  # type: ignore[index]


def test_routing_never_changes_the_catalog_state() -> None:
    before = [(e.key, e.policy) for e in MODEL_REGISTRY.entries()]
    router = ModelRouter(MODEL_REGISTRY)
    for kind in PrincipalKind:
        for policy in RoutingPolicy:
            remaining = 10**9 if policy is RoutingPolicy.BUDGET_AWARE else None
            with contextlib.suppress(RoutingRefusalError):
                router.route(routing(auto(policy), kind, remaining=remaining))
    assert [(e.key, e.policy) for e in MODEL_REGISTRY.entries()] == before
