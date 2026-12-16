"""Model Registry integrity, lookup, pricing and validation rules (Block 3.2).

The shipped catalog is checked against the values recorded in ADR-0009 and
Project Status (Block 3.1, verified 2026-12-15); the validation rules are
exercised with modified copies of real entries. No provider is contacted.
"""

import dataclasses
from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from app.infrastructure.llm import (
    MODEL_REGISTRY,
    REGISTRY_VERSION,
    CapabilityStatus,
    LongContextTier,
    ModelEntry,
    ModelRegistry,
    PriceTier,
    PrincipalKind,
    Provider,
    ReasoningSetting,
    RegistryValidationError,
    ThinkingMode,
    UnknownModelError,
    cost_micro_usd,
)
from app.infrastructure.llm.catalog import (
    CLAUDE_HAIKU_5_5,
    CLAUDE_SONNET_5_5,
    GPT_6_2_SOL,
    GPT_6_LUNA,
)

LUNA = "openai:gpt-6-luna"
SOL = "openai:gpt-6.2-sol"
HAIKU = "anthropic:claude-haiku-5-5"
SONNET = "anthropic:claude-sonnet-5-5"
VERIFIED = date(2026, 12, 15)


def _replace(entry: ModelEntry, **changes: Any) -> ModelEntry:
    """Copy ``entry``, replacing nested fields named ``spec__x`` or ``policy__x``."""
    nested: dict[str, dict[str, Any]] = {}
    top: dict[str, Any] = {}
    for name, value in changes.items():
        if "__" in name:
            part, field = name.split("__", 1)
            nested.setdefault(part, {})[field] = value
        else:
            top[name] = value
    for part, fields in nested.items():
        top[part] = dataclasses.replace(getattr(entry, part), **fields)
    return dataclasses.replace(entry, **top)


def _registry(*entries: ModelEntry) -> ModelRegistry:
    return ModelRegistry("test", entries)


# --- catalog integrity -----------------------------------------------------------


def test_catalog_contains_exactly_the_four_approved_models() -> None:
    assert MODEL_REGISTRY.version == REGISTRY_VERSION
    assert [e.key for e in MODEL_REGISTRY.entries()] == [LUNA, SOL, HAIKU, SONNET]
    assert {
        (e.spec.provider, e.spec.provider_model_id) for e in MODEL_REGISTRY.entries()
    } == {
        (Provider.OPENAI, "gpt-6-luna"),
        (Provider.OPENAI, "gpt-6.2-sol"),
        (Provider.ANTHROPIC, "claude-haiku-5-5"),
        (Provider.ANTHROPIC, "claude-sonnet-5-5"),
    }


# Block 3.6: enabled only after the developer accepted the controlled
# inference verification of 2026-12-16; Sonnet 5.5 is pending its thinking
# verification. Private data stays unapproved for every model.
VERIFIED_INFERENCE = {
    "openai:gpt-6-luna": date(2026, 12, 16),
    "openai:gpt-6.2-sol": date(2026, 12, 16),
    "anthropic:claude-haiku-5-5": date(2026, 12, 16),
    "anthropic:claude-sonnet-5-5": None,
}


@pytest.mark.parametrize("entry", MODEL_REGISTRY.entries(), ids=lambda e: e.key)
def test_execution_follows_accepted_verification_and_private_data_is_off(
    entry: ModelEntry,
) -> None:
    verified = VERIFIED_INFERENCE[entry.key]
    assert entry.policy.inference_verified_on == verified
    assert entry.policy.execution_enabled is (verified is not None)
    assert entry.policy.private_data_approved is False


@pytest.mark.parametrize("entry", MODEL_REGISTRY.entries(), ids=lambda e: e.key)
def test_facts_and_prices_are_dated_and_sourced(entry: ModelEntry) -> None:
    assert entry.spec.verified_on == VERIFIED
    assert entry.data_handling.verified_on == VERIFIED
    assert all(s.startswith("https://") for s in entry.spec.sources)
    (price_set,) = entry.price_sets
    assert price_set.verified_on == price_set.effective_from == VERIFIED
    assert price_set.pricing_version == f"{entry.key}@2026-12-15"
    assert all(s.startswith("https://") for s in price_set.sources)


@pytest.mark.parametrize("entry", MODEL_REGISTRY.entries(), ids=lambda e: e.key)
def test_data_handling_classification(entry: ModelEntry) -> None:
    handling = entry.data_handling
    assert handling.retention_up_to_days == 30
    assert handling.zero_data_retention is False
    assert handling.trains_on_api_data is False
    assert handling.inference_geography == "global"


@pytest.mark.parametrize(
    ("key", "context", "max_input", "max_output"),
    [
        (LUNA, 1_050_000, 922_000, 128_000),
        (SOL, 1_050_000, 922_000, 128_000),
        (HAIKU, 1_000_000, 1_000_000, 128_000),
        (SONNET, 1_000_000, 1_000_000, 128_000),
    ],
)
def test_provider_limits(
    key: str, context: int, max_input: int, max_output: int
) -> None:
    spec = MODEL_REGISTRY.get(key).spec
    assert (
        spec.context_window_tokens,
        spec.max_input_tokens,
        spec.max_output_tokens,
    ) == (
        context,
        max_input,
        max_output,
    )


@pytest.mark.parametrize(
    ("key", "private_cap", "demo_cap"),
    [
        (LUNA, 2_048, 512),
        (SOL, 2_048, None),
        (HAIKU, 2_048, 512),
        (SONNET, 4_096, None),
    ],
)
def test_principal_kinds_and_output_caps(
    key: str, private_cap: int, demo_cap: int | None
) -> None:
    policy = MODEL_REGISTRY.get(key).policy
    assert policy.max_output_tokens_for(PrincipalKind.PRIVATE) == private_cap
    assert policy.max_output_tokens_for(PrincipalKind.DEMO) == demo_cap
    expected = {PrincipalKind.PRIVATE} | ({PrincipalKind.DEMO} if demo_cap else set())
    assert policy.principal_kinds == expected


def test_demo_allowlist_is_luna_and_haiku_only() -> None:
    demo = [
        e.key
        for e in MODEL_REGISTRY.entries()
        if PrincipalKind.DEMO in e.policy.principal_kinds
    ]
    assert demo == [LUNA, HAIKU]


@pytest.mark.parametrize("entry", MODEL_REGISTRY.entries(), ids=lambda e: e.key)
def test_documented_capabilities(entry: ModelEntry) -> None:
    capabilities = entry.spec.capabilities
    assert capabilities.streaming is CapabilityStatus.SUPPORTED
    assert capabilities.structured_output is CapabilityStatus.SUPPORTED
    assert capabilities.tool_calling is CapabilityStatus.SUPPORTED


@pytest.mark.parametrize(
    ("key", "can_disable", "default_effort", "setting"),
    [
        (LUNA, CapabilityStatus.SUPPORTED, "medium", ReasoningSetting(effort="none")),
        (SOL, CapabilityStatus.UNSUPPORTED, None, ReasoningSetting(effort="low")),
        (
            HAIKU,
            CapabilityStatus.SUPPORTED,
            "medium",
            ReasoningSetting(effort=None, thinking=ThinkingMode.DISABLED),
        ),
        (
            SONNET,
            CapabilityStatus.UNSUPPORTED,
            "high",
            ReasoningSetting(effort=None, thinking=ThinkingMode.ADAPTIVE),
        ),
    ],
)
def test_reasoning_facts_and_settings(
    key: str,
    can_disable: CapabilityStatus,
    default_effort: str | None,
    setting: ReasoningSetting,
) -> None:
    entry = MODEL_REGISTRY.get(key)
    assert entry.spec.reasoning.can_disable is can_disable
    assert entry.spec.reasoning.default_effort == default_effort
    assert entry.policy.reasoning == setting


def test_sol_rejects_effort_none_and_haiku_rejects_disabled_at_high_efforts() -> None:
    assert "none" not in MODEL_REGISTRY.get(SOL).spec.reasoning.supported_efforts
    haiku = MODEL_REGISTRY.get(HAIKU).spec.reasoning
    assert haiku.disable_rejected_at_efforts == ("xhigh", "max")


def test_entries_are_immutable() -> None:
    entry = MODEL_REGISTRY.get(LUNA)
    with pytest.raises(dataclasses.FrozenInstanceError):
        entry.policy.execution_enabled = True  # type: ignore[misc]


# --- lookup ----------------------------------------------------------------------


@pytest.mark.parametrize("key", [LUNA, SOL, HAIKU, SONNET])
def test_get_returns_the_entry_for_its_key(key: str) -> None:
    assert MODEL_REGISTRY.get(key).key == key


@pytest.mark.parametrize(
    "key",
    [
        "",
        "gpt-6-luna",  # provider model ID without the provider prefix
        "OPENAI:gpt-6-luna",  # keys are case-sensitive
        "openai:gpt-6-luna ",
        "anthropic:gpt-6-luna",
        "anthropic:claude-opus-5-5",  # not in the approved catalog
        "openai:<script>",
    ],
)
def test_unknown_key_raises_without_echoing_it(key: str) -> None:
    with pytest.raises(UnknownModelError) as caught:
        MODEL_REGISTRY.get(key)
    assert caught.value.key == key
    assert str(caught.value) == "unknown model key"
    assert isinstance(caught.value, LookupError)


# --- pricing ---------------------------------------------------------------------

D = Decimal


@pytest.mark.parametrize(
    ("key", "standard", "long_context"),
    [
        (
            LUNA,
            (D("0.10"), D("0.01"), D("0.125"), D("0.25"), D("0.50")),
            (272_000, (D("0.20"), D("0.02"), D("0.25"), D("0.50"), D("0.75"))),
        ),
        (
            SOL,
            (D("2.00"), D("0.10"), D("2.50"), D("5.00"), D("10.00")),
            (272_000, (D("4.00"), D("0.20"), D("5.00"), D("10.00"), D("15.00"))),
        ),
        (
            HAIKU,
            (D("0.10"), D("0.01"), D("0.125"), D("0.20"), D("0.50")),
            (100_000, (D("0.50"), D("0.05"), D("0.625"), D("1"), D("2.50"))),
        ),
        (SONNET, (D("2"), D("0.10"), D("2.50"), D("4"), D("10")), None),
    ],
)
def test_prices_match_the_verified_tables(
    key: str,
    standard: tuple[Decimal, ...],
    long_context: tuple[int, tuple[Decimal, ...]] | None,
) -> None:
    def rates(tier: PriceTier) -> tuple[Decimal, ...]:
        return (
            tier.input,
            tier.cached_input,
            tier.cache_write,
            tier.cache_write_extended,
            tier.output,
        )

    (price_set,) = MODEL_REGISTRY.get(key).price_sets
    assert rates(price_set.standard) == standard
    assert all(type(r) is Decimal for r in rates(price_set.standard))
    if long_context is None:
        assert price_set.long_context is None
    else:
        assert price_set.long_context is not None
        assert price_set.long_context.threshold_tokens == long_context[0]
        assert rates(price_set.long_context.rates) == long_context[1]


@pytest.mark.parametrize(
    ("key", "at_threshold", "above_threshold"),
    [(LUNA, 272_000, 272_001), (SOL, 272_000, 272_001), (HAIKU, 100_000, 100_001)],
)
def test_long_context_tier_applies_only_above_the_threshold(
    key: str, at_threshold: int, above_threshold: int
) -> None:
    price_set = MODEL_REGISTRY.get(key).price_sets[0]
    assert price_set.long_context is not None
    assert price_set.tier_for(0) is price_set.standard
    assert price_set.tier_for(at_threshold) is price_set.standard
    assert price_set.tier_for(above_threshold) is price_set.long_context.rates


def test_sonnet_has_a_single_tier() -> None:
    price_set = MODEL_REGISTRY.get(SONNET).price_sets[0]
    assert price_set.tier_for(999_999) is price_set.standard


def test_tier_for_rejects_negative_prompt_sizes() -> None:
    with pytest.raises(ValueError, match="negative"):
        MODEL_REGISTRY.get(LUNA).price_sets[0].tier_for(-1)


def test_price_set_on_selects_by_effective_date() -> None:
    entry = MODEL_REGISTRY.get(LUNA)
    assert entry.price_set_on(VERIFIED) is entry.price_sets[0]
    assert entry.price_set_on(date(2027, 6, 1)) is entry.price_sets[0]
    with pytest.raises(LookupError):
        entry.price_set_on(date(2026, 12, 14))


def test_price_set_on_prefers_the_latest_effective_set() -> None:
    first = GPT_6_LUNA.price_sets[0]
    second = dataclasses.replace(
        first,
        pricing_version="openai:gpt-6-luna@2027-01-01",
        effective_from=date(2027, 1, 1),
    )
    entry = _registry(dataclasses.replace(GPT_6_LUNA, price_sets=(first, second))).get(
        LUNA
    )
    assert entry.price_set_on(date(2026, 12, 31)) is first
    assert entry.price_set_on(date(2027, 1, 1)) is second


@pytest.mark.parametrize(
    ("tokens", "rate", "micro_usd"),
    [
        (0, D("10"), 0),
        (1_000_000, D("0.10"), 100_000),  # 1M tokens at USD 0.10/MTok = USD 0.10
        (1, D("0.125"), 1),  # 0.125 micro-USD rounds up
        (3, D("0.125"), 1),  # 0.375 rounds up
        (8, D("0.125"), 1),  # exactly 1
        (9, D("0.125"), 2),
        (2_048, D("10"), 20_480),
        (922_000, D("15.00"), 13_830_000),
        (7, D("0.000001"), 1),
        (10**15, D("0.01"), 10**13),
    ],
)
def test_cost_micro_usd_is_exact_and_rounds_up(
    tokens: int, rate: Decimal, micro_usd: int
) -> None:
    assert cost_micro_usd(tokens, rate) == micro_usd


def test_cost_micro_usd_rounds_one_category_once_and_is_not_a_request_cost() -> None:
    # Documents the scope: each call rounds its own exact product up once. Two
    # categories of 1 token at 0.125 cost 0.25 micro-USD exactly (1 rounded up),
    # but the sum of per-category results is 2. Request aggregation rounds the
    # exact sum once (Block 3.5), never the sum of rounded parts.
    rate = D("0.125")
    per_category = cost_micro_usd(1, rate) + cost_micro_usd(1, rate)
    exact_request = D(1) * rate + D(1) * rate
    assert per_category == 2
    assert exact_request == D("0.250")
    assert cost_micro_usd(1, D("0.25")) == 1  # the same amount rounded once


def test_cost_micro_usd_is_never_below_the_exact_cost_by_any_amount() -> None:
    for tokens in (1, 7, 999, 272_001, 922_000):
        for rate in (D("0.01"), D("0.125"), D("0.625"), D("2.50"), D("15.00")):
            exact = D(tokens) * rate
            result = cost_micro_usd(tokens, rate)
            assert exact <= result < exact + 1


def test_cost_micro_usd_avoids_binary_floating_point_error() -> None:
    # 0.1 + 0.2 style errors would make 3 tokens at 0.1 exceed 0.3 micro-USD.
    assert cost_micro_usd(3, D("0.1")) == 1
    assert cost_micro_usd(10, D("0.1")) == 1
    assert cost_micro_usd(30, D("0.1")) == 3


@pytest.mark.parametrize(
    ("tokens", "rate"),
    [
        (-1, D("1")),
        (True, D("1")),
        (1.0, D("1")),
        (1, 0.1),
        (1, D("-0.01")),
        (1, D("NaN")),
        (1, D("Infinity")),
        (1, D("0.0000001")),
    ],
)
def test_cost_micro_usd_rejects_invalid_input(tokens: Any, rate: Any) -> None:
    with pytest.raises(ValueError):  # noqa: PT011 - both error types are ValueErrors
        cost_micro_usd(tokens, rate)


# --- validation rules ------------------------------------------------------------


def test_shipped_entries_validate_individually() -> None:
    for entry in (GPT_6_LUNA, GPT_6_2_SOL, CLAUDE_HAIKU_5_5, CLAUDE_SONNET_5_5):
        assert _registry(entry).get(entry.key) is entry


def test_enabling_execution_requires_a_recorded_inference_verification() -> None:
    with pytest.raises(RegistryValidationError, match="inference verification"):
        _registry(_replace(CLAUDE_SONNET_5_5, policy__execution_enabled=True))
    with pytest.raises(RegistryValidationError, match="inference verification"):
        _registry(_replace(GPT_6_LUNA, policy__inference_verified_on=None))
    enabled = _replace(
        CLAUDE_SONNET_5_5,
        policy__execution_enabled=True,
        policy__inference_verified_on=VERIFIED,
    )
    key = CLAUDE_SONNET_5_5.key
    assert _registry(enabled).get(key).policy.execution_enabled is True


def test_registry_rejects_empty_and_duplicate_catalogs() -> None:
    with pytest.raises(RegistryValidationError, match="at least one model"):
        ModelRegistry("v", ())
    with pytest.raises(RegistryValidationError, match="version"):
        ModelRegistry("", (GPT_6_LUNA,))
    with pytest.raises(RegistryValidationError, match="duplicate model key"):
        _registry(GPT_6_LUNA, GPT_6_LUNA)


def _bad_tier(**changes: Any) -> PriceTier:
    return dataclasses.replace(GPT_6_LUNA.price_sets[0].standard, **changes)


def _with_price_set(entry: ModelEntry, **changes: Any) -> ModelEntry:
    return dataclasses.replace(
        entry, price_sets=(dataclasses.replace(entry.price_sets[0], **changes),)
    )


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        (dataclasses.replace(GPT_6_LUNA, key="openai:luna"), "key must be"),
        (_replace(GPT_6_LUNA, spec__provider=Provider.ANTHROPIC), "key must be"),
        (_replace(GPT_6_LUNA, spec__max_input_tokens=0), "max input"),
        (_replace(GPT_6_LUNA, spec__max_input_tokens=1_050_001), "max input"),
        (_replace(GPT_6_LUNA, spec__max_output_tokens=1_050_001), "max output"),
        (_replace(GPT_6_LUNA, spec__sources=()), "source"),
        (dataclasses.replace(GPT_6_LUNA, price_sets=()), "price set is required"),
        (_with_price_set(GPT_6_LUNA, sources=()), "no source"),
        (_with_price_set(GPT_6_LUNA, standard=_bad_tier(input=0.1)), "Decimal"),
        (
            _with_price_set(GPT_6_LUNA, standard=_bad_tier(output=D("-1"))),
            "non-negative",
        ),
        (_with_price_set(GPT_6_LUNA, standard=_bad_tier(output=D("NaN"))), "finite"),
        (
            _with_price_set(GPT_6_LUNA, standard=_bad_tier(input=D("0.1234567"))),
            "decimal places",
        ),
        (
            _with_price_set(
                GPT_6_LUNA,
                long_context=LongContextTier(272_000, _bad_tier(output=D("0.40"))),
            ),
            "long-context output is below standard",
        ),
        (
            _with_price_set(
                GPT_6_LUNA,
                long_context=LongContextTier(1_050_000, _bad_tier()),
            ),
            "threshold",
        ),
        (
            dataclasses.replace(
                GPT_6_LUNA,
                price_sets=(GPT_6_LUNA.price_sets[0], GPT_6_LUNA.price_sets[0]),
            ),
            "duplicate pricing versions",
        ),
        (
            dataclasses.replace(
                GPT_6_LUNA,
                price_sets=(
                    GPT_6_LUNA.price_sets[0],
                    dataclasses.replace(
                        GPT_6_LUNA.price_sets[0],
                        pricing_version="other",
                        effective_from=date(2026, 1, 1),
                    ),
                ),
            ),
            "strictly increasing",
        ),
        (_replace(GPT_6_LUNA, policy__private_max_output_tokens=0), "output cap"),
        (_replace(GPT_6_LUNA, policy__demo_max_output_tokens=128_001), "output cap"),
        (
            _replace(
                GPT_6_LUNA,
                policy__private_max_output_tokens=None,
                policy__demo_max_output_tokens=None,
            ),
            "principal kind",
        ),
        (
            _replace(GPT_6_2_SOL, policy__reasoning=ReasoningSetting(effort="none")),
            "unsupported effort",
        ),
        (
            _replace(
                GPT_6_LUNA,
                policy__reasoning=ReasoningSetting(
                    effort="none", thinking=ThinkingMode.DISABLED
                ),
            ),
            "no thinking mode",
        ),
        (
            _replace(CLAUDE_HAIKU_5_5, policy__reasoning=ReasoningSetting(effort=None)),
            "explicit thinking mode",
        ),
        (
            _replace(
                CLAUDE_SONNET_5_5,
                policy__reasoning=ReasoningSetting(
                    effort=None, thinking=ThinkingMode.DISABLED
                ),
            ),
            "cannot be disabled for this model",
        ),
        (
            _replace(
                CLAUDE_HAIKU_5_5,
                policy__reasoning=ReasoningSetting(
                    effort="xhigh", thinking=ThinkingMode.DISABLED
                ),
            ),
            "cannot be disabled at this effort",
        ),
    ],
)
def test_invalid_entries_are_rejected(entry: ModelEntry, message: str) -> None:
    with pytest.raises(RegistryValidationError, match=message):
        _registry(entry)


@pytest.mark.parametrize(
    ("reasoning_changes", "message"),
    [
        ({"supported_efforts": ("low", "low")}, "duplicate effort"),
        ({"default_effort": "extreme"}, "default effort"),
        ({"disable_rejected_at_efforts": ("ultra",)}, "disable-rejected"),
        ({"can_disable": CapabilityStatus.UNSUPPORTED}, "can_disable disagree"),
    ],
)
def test_invalid_reasoning_facts_are_rejected(
    reasoning_changes: dict[str, Any], message: str
) -> None:
    reasoning = dataclasses.replace(GPT_6_LUNA.spec.reasoning, **reasoning_changes)
    with pytest.raises(RegistryValidationError, match=message):
        _registry(_replace(GPT_6_LUNA, spec__reasoning=reasoning))


def test_reasoning_control_must_match_the_provider() -> None:
    reasoning = dataclasses.replace(
        GPT_6_LUNA.spec.reasoning, control=CLAUDE_HAIKU_5_5.spec.reasoning.control
    )
    with pytest.raises(RegistryValidationError, match="does not match the provider"):
        _registry(_replace(GPT_6_LUNA, spec__reasoning=reasoning))
