"""Token and cost accounting (Block 3.5; ADR-0009 D2-D7).

Pure tests over the shipped catalog prices and synthetic normalized usage. No
provider is contacted and no model is enabled in the real registry.
"""

import dataclasses
import math
from datetime import date
from decimal import Decimal

import pytest

from app.infrastructure.llm import (
    FRAMING_ALLOWANCES,
    MODEL_REGISTRY,
    AccountingFlag,
    AttemptOutcome,
    CostBasis,
    CostCategory,
    ExecutionEvidence,
    GatewayRefusalError,
    LLMRequest,
    Message,
    ModelRegistry,
    OutcomeStatus,
    PriceSet,
    PriceTier,
    ProviderErrorCode,
    RefusalCode,
    StructuredOutput,
    TokenUsage,
    UsageBasis,
    UsageFlag,
    account_attempt,
    cost_micro_usd,
    estimate_attempt,
    estimate_input_tokens,
    exact_cost_micro_usd,
    exact_sum,
    price_usage,
    revalidate_grant,
    round_up_micro_usd,
    worst_case_cost_micro_usd,
)
from tests.support.llm import (
    LUNA,
    NOW,
    SECRET_CONTENT,
    SOL,
    SONNET,
    enabled_registry,
    grant,
    request,
)

HAIKU = "anthropic:claude-haiku-5-5"
TODAY = NOW.date()


def usage(
    input_tokens: int = 0,
    cached: int = 0,
    write: int = 0,
    write_extended: int = 0,
    output: int = 0,
    reasoning: int = 0,
    flags: frozenset[UsageFlag] = frozenset(),
    unknown_fields: tuple[str, ...] = (),
) -> TokenUsage:
    return TokenUsage(
        input_tokens=input_tokens,
        cached_input_tokens=cached,
        cache_write_tokens=write,
        cache_write_extended_tokens=write_extended,
        output_tokens=output,
        reasoning_tokens=reasoning,
        flags=flags,
        unknown_fields=unknown_fields,
    )


def prices(key: str) -> PriceSet:
    return MODEL_REGISTRY.get(key).price_set_on(TODAY)


def outcome(
    token_usage: TokenUsage | None,
    basis: UsageBasis = UsageBasis.PROVIDER_REPORTED,
    *,
    status: OutcomeStatus = OutcomeStatus.COMPLETED,
    execution: ExecutionEvidence = ExecutionEvidence.POSSIBLY_EXECUTED,
    error_code: ProviderErrorCode | None = None,
    text: str = "",
) -> AttemptOutcome:
    return AttemptOutcome(
        status=status,
        execution=execution,
        usage_basis=basis,
        usage=token_usage,
        error_code=error_code,
        text=text,
        provider_request_id="req_test",
        latency_ms=120,
        first_delta_ms=40,
    )


def exact(line_amounts: list[tuple[int, str]]) -> Decimal:
    return sum((Decimal(t) * Decimal(r) for t, r in line_amounts), Decimal(0))


# --- rounding and aggregation ----------------------------------------------


def test_category_amounts_are_summed_before_rounding_once() -> None:
    # Luna standard: input 0.10, cached 0.01, write 0.125, write_12h 0.25,
    # output 0.50 USD per million tokens (= micro-USD per token).
    cost = price_usage(
        prices(LUNA),
        usage(input_tokens=5, cached=10, write=4, write_extended=2, output=1),
    )
    assert cost.exact_micro_usd == Decimal("2.1")
    assert cost.micro_usd == 3
    independently_rounded = sum(math.ceil(line.exact_micro_usd) for line in cost.lines)
    assert independently_rounded == 5


def test_exact_whole_amounts_are_not_rounded_up() -> None:
    cost = price_usage(prices(LUNA), usage(input_tokens=10, output=2))
    assert cost.exact_micro_usd == Decimal(2)
    assert cost.micro_usd == 2


@pytest.mark.parametrize("key", [LUNA, SOL, HAIKU, SONNET])
def test_rounded_cost_is_the_ceiling_of_the_exact_sum(key: str) -> None:
    price_set = prices(key)
    for n in (0, 1, 3, 7, 999, 12_345, 99_999):
        cost = price_usage(price_set, usage(input_tokens=n, output=n // 3 + 1))
        assert cost.micro_usd == math.ceil(cost.exact_micro_usd)
        assert 0 <= cost.micro_usd - cost.exact_micro_usd < 1
        rounded_lines = sum(
            cost_micro_usd(line.tokens, line.usd_per_million_tokens)
            for line in cost.lines
        )
        assert cost.micro_usd <= rounded_lines


def test_smallest_rate_increment_is_exact() -> None:
    tier = PriceTier(
        input=Decimal("0.000001"),
        cached_input=Decimal("0.000001"),
        cache_write=Decimal("0.000001"),
        cache_write_extended=Decimal("0.000001"),
        output=Decimal("999.999999"),
    )
    price_set = dataclasses.replace(prices(SONNET), standard=tier)
    cost = price_usage(price_set, usage(input_tokens=1, output=10_000_000))
    assert cost.exact_micro_usd == Decimal("9999999990.000001")
    assert cost.micro_usd == 9_999_999_991


def test_negative_token_counts_are_rejected() -> None:
    with pytest.raises(ValueError, match="negative"):
        price_usage(prices(LUNA), usage(input_tokens=-1))
    with pytest.raises(ValueError, match="non-negative"):
        price_usage(prices(LUNA), usage(input_tokens=1, output=-1))


# --- tiers -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("key", "token_usage", "long_context"),
    [
        # OpenAI: the whole request above 272,000 input tokens.
        (LUNA, usage(input_tokens=272_000, output=10), False),
        (LUNA, usage(input_tokens=272_001, output=10), True),
        (SOL, usage(input_tokens=272_000), False),
        (SOL, usage(input_tokens=271_000, cached=1_001), True),
        # Haiku: the sum of uncached input, cache reads and cache writes.
        (HAIKU, usage(input_tokens=100_000), False),
        (HAIKU, usage(input_tokens=100_001), True),
        (HAIKU, usage(input_tokens=50_000, cached=30_000, write=20_000), False),
        (
            HAIKU,
            usage(
                input_tokens=50_000, cached=30_000, write=10_000, write_extended=10_001
            ),
            True,
        ),
        # Sonnet has a single tier.
        (SONNET, usage(input_tokens=900_000), False),
    ],
)
def test_long_context_tier_boundaries(
    key: str, token_usage: TokenUsage, long_context: bool
) -> None:
    price_set = prices(key)
    cost = price_usage(price_set, token_usage)
    assert cost.long_context is long_context
    rates = (
        price_set.long_context.rates
        if long_context and price_set.long_context
        else price_set.standard
    )
    by_category = {line.category: line for line in cost.lines}
    assert by_category[CostCategory.INPUT].usd_per_million_tokens == rates.input
    assert by_category[CostCategory.OUTPUT].usd_per_million_tokens == rates.output


def test_long_context_rates_apply_to_every_category() -> None:
    # Luna long-context: input 0.20, output 0.75.
    cost = price_usage(prices(LUNA), usage(input_tokens=272_001, output=1_000))
    assert cost.exact_micro_usd == exact([(272_001, "0.20"), (1_000, "0.75")])
    assert cost.micro_usd == 55_151


# --- categories, cache anomalies and reasoning -----------------------------


def test_each_category_is_priced_separately_at_its_documented_rate() -> None:
    # Without a cache anomaly flag each category keeps its documented rate.
    cost = price_usage(
        prices(SONNET),
        usage(
            input_tokens=1_000,
            cached=2_000,
            write=3_000,
            write_extended=4_000,
            output=500,
        ),
    )
    assert [
        (line.category, line.tokens, line.usd_per_million_tokens) for line in cost.lines
    ] == [
        (CostCategory.INPUT, 1_000, Decimal("2")),
        (CostCategory.CACHED_INPUT, 2_000, Decimal("0.10")),
        (CostCategory.CACHE_WRITE, 3_000, Decimal("2.50")),
        (CostCategory.CACHE_WRITE_EXTENDED, 4_000, Decimal("4")),
        (CostCategory.OUTPUT, 500, Decimal("10")),
    ]
    assert not any(line.conservative_rate for line in cost.lines)
    assert cost.exact_micro_usd == exact(
        [(1_000, "2"), (2_000, "0.10"), (3_000, "2.50"), (4_000, "4"), (500, "10")]
    )


def test_cache_usage_while_disabled_is_priced_at_the_highest_input_rate() -> None:
    flags = frozenset(
        {UsageFlag.CACHE_READ_WHILE_DISABLED, UsageFlag.CACHE_WRITE_WHILE_DISABLED}
    )
    cost = price_usage(
        prices(LUNA),
        usage(
            input_tokens=100, cached=1_000, write=200, write_extended=300, flags=flags
        ),
    )
    lines = {line.category: line for line in cost.lines}
    highest = prices(LUNA).standard.max_input_rate
    assert highest == Decimal("0.25")
    assert lines[CostCategory.CACHED_INPUT].usd_per_million_tokens == highest
    assert lines[CostCategory.CACHED_INPUT].conservative_rate
    assert lines[CostCategory.CACHE_WRITE].usd_per_million_tokens == highest
    assert lines[CostCategory.CACHE_WRITE].conservative_rate
    # Already the highest rate: unchanged and not marked.
    assert lines[CostCategory.CACHE_WRITE_EXTENDED].usd_per_million_tokens == highest
    assert not lines[CostCategory.CACHE_WRITE_EXTENDED].conservative_rate
    assert lines[CostCategory.INPUT].usd_per_million_tokens == Decimal("0.10")
    assert cost.exact_micro_usd == exact([(100, "0.10"), (1_500, "0.25")])


def test_reasoning_tokens_are_not_priced_twice() -> None:
    plain = price_usage(prices(SOL), usage(input_tokens=1_000, output=500))
    reasoning = price_usage(
        prices(SOL), usage(input_tokens=1_000, output=500, reasoning=400)
    )
    assert reasoning == plain
    assert [line.category for line in plain.lines].count(CostCategory.OUTPUT) == 1
    assert {
        line.tokens for line in plain.lines if line.category is CostCategory.OUTPUT
    } == {500}


# --- attempt records -------------------------------------------------------


def test_final_usage_gives_a_provider_reported_charge() -> None:
    registry = enabled_registry()
    g = grant(registry, SOL, estimated_input_tokens=2_000, max_output_tokens=1_000)
    reported = usage(input_tokens=1_500, output=800, reasoning=300)
    record = account_attempt(registry, g, outcome(reported))
    expected = cost_micro_usd(1_500, Decimal(2)) + cost_micro_usd(800, Decimal(10))
    assert record.cost_basis is CostBasis.PROVIDER_REPORTED
    assert record.calculated_micro_usd == record.charge_micro_usd == expected
    assert record.charge_micro_usd < record.reserved_micro_usd
    assert record.flags == frozenset()
    assert record.pricing_version == g.pricing_version
    assert record.usage_cost is not None
    assert record.usage_cost.pricing_version == g.pricing_version
    assert (record.attempt_id, record.reservation_id) == (
        g.attempt_id,
        g.reservation_id,
    )
    assert record.registry_version == g.registry_version
    assert record.provider_request_id == "req_test"
    assert (record.latency_ms, record.first_delta_ms) == (120, 40)


def test_partial_usage_is_recorded_but_never_lowers_the_charge() -> None:
    registry = enabled_registry()
    g = grant(registry, SOL, estimated_input_tokens=2_000, max_output_tokens=1_000)
    observed = usage(input_tokens=1_500, output=10)
    record = account_attempt(
        registry,
        g,
        outcome(
            observed,
            UsageBasis.PARTIAL,
            status=OutcomeStatus.FAILED,
            error_code=ProviderErrorCode.STREAM_INTERRUPTED,
        ),
    )
    assert record.cost_basis is CostBasis.ESTIMATED_UNCONFIRMED
    assert record.usage_basis is UsageBasis.PARTIAL
    assert record.usage == observed
    assert record.usage_cost is not None
    assert record.usage_cost.micro_usd < g.reserved_micro_usd
    assert record.charge_micro_usd == g.reserved_micro_usd
    # Partial usage is never presented as a calculated (final) cost.
    assert record.calculated_micro_usd is None


def test_partial_usage_above_the_reservation_is_charged_and_flagged() -> None:
    registry = enabled_registry()
    g = grant(registry, SOL, estimated_input_tokens=2_000, max_output_tokens=1_000)
    observed = usage(input_tokens=50_000, output=10)
    record = account_attempt(registry, g, outcome(observed, UsageBasis.PARTIAL))
    assert record.usage_cost is not None
    assert record.charge_micro_usd == record.usage_cost.micro_usd > g.reserved_micro_usd
    assert record.cost_basis is CostBasis.ESTIMATED_UNCONFIRMED
    assert record.flags == {
        AccountingFlag.ESTIMATE_EXCEEDED,
        AccountingFlag.COST_EXCEEDED_RESERVATION,
    }


@pytest.mark.parametrize(
    ("basis", "execution"),
    [
        (UsageBasis.MISSING, ExecutionEvidence.POSSIBLY_EXECUTED),
        # A contract violation (final basis without usage) is not trusted.
        (UsageBasis.PROVIDER_REPORTED, ExecutionEvidence.POSSIBLY_EXECUTED),
        (UsageBasis.PROVIDER_REPORTED, ExecutionEvidence.NOT_SENT),
    ],
)
def test_missing_usage_is_charged_at_the_reservation_never_zero(
    basis: UsageBasis, execution: ExecutionEvidence
) -> None:
    registry = enabled_registry()
    g = grant(registry, HAIKU)
    record = account_attempt(
        registry,
        g,
        outcome(None, basis, status=OutcomeStatus.FAILED, execution=execution),
    )
    assert record.cost_basis is CostBasis.ESTIMATED_UNCONFIRMED
    assert record.charge_micro_usd == g.reserved_micro_usd > 0
    assert record.usage is None
    assert record.usage_cost is None
    assert record.calculated_micro_usd is None
    assert record.flags == frozenset()


def test_only_established_non_execution_has_a_zero_charge() -> None:
    registry = enabled_registry()
    g = grant(registry, LUNA)
    record = account_attempt(
        registry,
        g,
        outcome(
            None,
            UsageBasis.MISSING,
            status=OutcomeStatus.FAILED,
            execution=ExecutionEvidence.NOT_SENT,
            error_code=ProviderErrorCode.CONNECTION_FAILED,
        ),
    )
    assert record.cost_basis is CostBasis.NOT_EXECUTED
    assert record.charge_micro_usd == 0
    assert record.calculated_micro_usd is None
    assert record.error_code is ProviderErrorCode.CONNECTION_FAILED

    # Not-sent evidence with observed usage is contradictory: estimated.
    contradictory = account_attempt(
        registry,
        g,
        outcome(
            usage(input_tokens=10),
            UsageBasis.PARTIAL,
            execution=ExecutionEvidence.NOT_SENT,
        ),
    )
    assert contradictory.cost_basis is CostBasis.ESTIMATED_UNCONFIRMED
    assert contradictory.charge_micro_usd == g.reserved_micro_usd
    assert contradictory.flags == {AccountingFlag.CONTRADICTORY_EVIDENCE}


@pytest.mark.parametrize("basis", [UsageBasis.PROVIDER_REPORTED, UsageBasis.PARTIAL])
def test_not_sent_with_usage_is_neither_confirmed_nor_released(
    basis: UsageBasis,
) -> None:
    # Contradictory evidence: transport says nothing was sent, yet usage exists.
    # Neither a confirmed provider-reported charge nor a zero (releasable) one.
    registry = enabled_registry()
    g = grant(registry, SOL, estimated_input_tokens=2_000, max_output_tokens=1_000)
    record = account_attempt(
        registry,
        g,
        outcome(
            usage(input_tokens=1_000, output=10),
            basis,
            execution=ExecutionEvidence.NOT_SENT,
        ),
    )
    assert record.cost_basis is CostBasis.ESTIMATED_UNCONFIRMED
    assert record.charge_micro_usd == g.reserved_micro_usd > 0
    assert AccountingFlag.CONTRADICTORY_EVIDENCE in record.flags


@pytest.mark.parametrize(
    "flag",
    [
        UsageFlag.INCONSISTENT_TOTALS,
        UsageFlag.UNKNOWN_FIELDS,
        UsageFlag.UNEXPECTED_SERVICE_TERMS,
    ],
)
def test_uncertain_final_usage_is_settled_as_estimated(flag: UsageFlag) -> None:
    registry = enabled_registry()
    g = grant(registry, SONNET, estimated_input_tokens=5_000, max_output_tokens=1_000)
    flagged = usage(
        input_tokens=1_000,
        output=100,
        flags=frozenset({flag}),
        unknown_fields=("server_tool_use",) if flag is UsageFlag.UNKNOWN_FIELDS else (),
    )
    record = account_attempt(registry, g, outcome(flagged))
    assert record.cost_basis is CostBasis.ESTIMATED_UNCONFIRMED
    assert record.flags == {AccountingFlag.PRICING_UNCERTAIN}
    assert record.charge_micro_usd == g.reserved_micro_usd
    # The reported cost is still calculated and every usage flag is kept.
    assert record.calculated_micro_usd == cost_micro_usd(1_000, Decimal(2)) + 1_000
    assert record.usage_flags == {flag}
    assert record.usage is not None
    assert record.usage.unknown_fields == flagged.unknown_fields


def test_uncertain_usage_above_the_reservation_charges_the_higher_amount() -> None:
    registry = enabled_registry()
    g = grant(registry, SONNET, estimated_input_tokens=1_000, max_output_tokens=100)
    flagged = usage(
        input_tokens=900, output=5_000, flags=frozenset({UsageFlag.INCONSISTENT_TOTALS})
    )
    record = account_attempt(registry, g, outcome(flagged))
    assert record.cost_basis is CostBasis.ESTIMATED_UNCONFIRMED
    assert record.charge_micro_usd == record.calculated_micro_usd
    assert record.charge_micro_usd is not None
    assert record.charge_micro_usd > g.reserved_micro_usd
    assert AccountingFlag.COST_EXCEEDED_RESERVATION in record.flags


def test_conservatively_priced_cache_anomalies_stay_provider_reported() -> None:
    registry = enabled_registry()
    g = grant(registry, LUNA)
    flags = frozenset(
        {UsageFlag.CACHE_WRITE_WHILE_DISABLED, UsageFlag.CACHE_WRITE_UNATTRIBUTED}
    )
    record = account_attempt(
        registry, g, outcome(usage(input_tokens=100, write_extended=50, flags=flags))
    )
    assert record.cost_basis is CostBasis.PROVIDER_REPORTED
    assert record.usage_flags == flags
    assert record.charge_micro_usd == math.ceil(exact([(100, "0.10"), (50, "0.25")]))


def test_cost_above_the_reservation_is_charged_in_full_and_flagged() -> None:
    registry = enabled_registry()
    g = grant(registry, SOL, estimated_input_tokens=1_000, max_output_tokens=100)
    record = account_attempt(
        registry, g, outcome(usage(input_tokens=5_000, output=100))
    )
    assert record.cost_basis is CostBasis.PROVIDER_REPORTED
    assert record.charge_micro_usd == 5_000 * 2 + 100 * 10
    assert record.charge_micro_usd > g.reserved_micro_usd
    assert record.flags == {
        AccountingFlag.ESTIMATE_EXCEEDED,
        AccountingFlag.COST_EXCEEDED_RESERVATION,
    }


def test_estimate_exceeded_compares_the_total_input() -> None:
    registry = enabled_registry()
    g = grant(registry, HAIKU, estimated_input_tokens=1_000, max_output_tokens=512)
    at_estimate = usage(input_tokens=400, cached=300, write=300, output=10)
    above = usage(input_tokens=400, cached=300, write=301, output=10)
    assert (
        AccountingFlag.ESTIMATE_EXCEEDED
        not in account_attempt(registry, g, outcome(at_estimate)).flags
    )
    assert (
        AccountingFlag.ESTIMATE_EXCEEDED
        in account_attempt(registry, g, outcome(above)).flags
    )


def test_cost_uses_the_grants_pricing_version() -> None:
    entry = enabled_registry().get(SOL)
    current = entry.price_sets[0]
    doubled = PriceTier(
        input=current.standard.input * 2,
        cached_input=current.standard.cached_input * 2,
        cache_write=current.standard.cache_write * 2,
        cache_write_extended=current.standard.cache_write_extended * 2,
        output=current.standard.output * 2,
    )
    later = dataclasses.replace(
        current,
        pricing_version="openai:gpt-6.2-sol@2027-01-01",
        effective_from=date(2027, 1, 1),
        standard=doubled,
        long_context=None,
    )
    registry = ModelRegistry(
        "test-two-price-sets",
        [
            dataclasses.replace(entry, price_sets=(current, later))
            if e.key == SOL
            else e
            for e in enabled_registry().entries()
        ],
    )
    g = grant(registry, SOL)
    assert g.pricing_version == current.pricing_version
    record = account_attempt(registry, g, outcome(usage(input_tokens=1_000, output=10)))
    assert record.pricing_version == current.pricing_version
    assert record.charge_micro_usd == 1_000 * 2 + 10 * 10

    later_grant = dataclasses.replace(g, pricing_version=later.pricing_version)
    later_record = account_attempt(
        registry, later_grant, outcome(usage(input_tokens=1_000, output=10))
    )
    assert later_record.charge_micro_usd == 2 * record.charge_micro_usd

    with pytest.raises(LookupError, match="unknown pricing version"):
        account_attempt(
            registry,
            dataclasses.replace(g, pricing_version="unknown"),
            outcome(usage(input_tokens=1)),
        )


def test_records_carry_no_content() -> None:
    registry = enabled_registry()
    g = grant(registry, LUNA)
    record = account_attempt(
        registry, g, outcome(usage(input_tokens=10, output=10), text=SECRET_CONTENT)
    )
    assert SECRET_CONTENT not in repr(record)
    names = {f.name for f in dataclasses.fields(record)}
    assert not names & {"text", "refusal", "structured", "content", "instructions"}


# --- estimation ------------------------------------------------------------


@pytest.mark.parametrize("key", [LUNA, SONNET])
def test_input_estimate_adds_framing_to_the_byte_length(key: str) -> None:
    provider = MODEL_REGISTRY.get(key).spec.provider
    allowance = FRAMING_ALLOWANCES[provider]
    req = LLMRequest(
        instructions="Système: réponds brièvement.",
        messages=(
            Message("user", "Привет"),
            Message("assistant", "你好"),
            Message("user", "🙂 ok"),
        ),
    )
    size = req.serialized_size_bytes()
    assert size > len(req.instructions) + sum(len(m.content) for m in req.messages)
    assert estimate_input_tokens(req, provider) == (
        size + allowance.per_request_tokens + 4 * allowance.per_message_tokens
    )


def test_input_estimate_counts_the_structured_output_schema() -> None:
    from pydantic import BaseModel, ConfigDict

    class Answer(BaseModel):
        model_config = ConfigDict(extra="forbid")
        summary: str

    plain = request()
    structured = request(structured=StructuredOutput.from_model(Answer))
    provider = MODEL_REGISTRY.get(LUNA).spec.provider
    assert (
        estimate_input_tokens(structured, provider)
        - estimate_input_tokens(plain, provider)
        == structured.serialized_size_bytes() - plain.serialized_size_bytes()
        > 0
    )


def test_framing_allowances_cover_every_provider_and_are_read_only() -> None:
    providers = {entry.spec.provider for entry in MODEL_REGISTRY.entries()}
    assert providers <= set(FRAMING_ALLOWANCES)
    for allowance in FRAMING_ALLOWANCES.values():
        assert allowance.per_request_tokens > 0
        assert allowance.per_message_tokens > 0
    with pytest.raises(TypeError):
        FRAMING_ALLOWANCES[next(iter(providers))] = FRAMING_ALLOWANCES[  # type: ignore[index]
            next(iter(providers))
        ]


@pytest.mark.parametrize("key", [LUNA, SOL, HAIKU, SONNET])
def test_worst_case_estimate_matches_the_gateway_bound(key: str) -> None:
    registry = enabled_registry()
    entry = registry.get(key)
    req = request()
    max_output = 512
    estimate = estimate_attempt(entry, req, max_output, TODAY)
    price_set = entry.price_set_on(TODAY)
    assert estimate.pricing_version == price_set.pricing_version
    assert estimate.estimated_input_tokens == estimate_input_tokens(
        req, entry.spec.provider
    )
    assert estimate.worst_case_micro_usd == worst_case_cost_micro_usd(
        price_set, estimate.estimated_input_tokens, max_output
    )
    # A grant built from the estimate passes revalidation; one micro-USD less
    # is refused.
    g = grant(
        registry,
        key,
        estimated_input_tokens=estimate.estimated_input_tokens,
        max_output_tokens=max_output,
        reserved_micro_usd=estimate.worst_case_micro_usd,
    )
    assert revalidate_grant(g, req, registry, NOW).key == key
    short = dataclasses.replace(g, reserved_micro_usd=estimate.worst_case_micro_usd - 1)
    with pytest.raises(GatewayRefusalError) as refused:
        revalidate_grant(short, req, registry, NOW)
    assert refused.value.code is RefusalCode.RESERVATION_INSUFFICIENT


def test_worst_case_bounds_the_cost_of_any_usage_within_the_estimate() -> None:
    # Uncached usage at or below the estimate and output cap never costs more
    # than the worst case, including just across the long-context threshold.
    price_set = prices(LUNA)
    for estimated in (1_000, 272_000, 272_001):
        worst = worst_case_cost_micro_usd(price_set, estimated, 2_048)
        for used in (0, estimated // 2, estimated):
            cost = price_usage(price_set, usage(input_tokens=used, output=2_048))
            assert cost.micro_usd <= worst


def test_real_registry_never_approves_private_data() -> None:
    for entry in MODEL_REGISTRY.entries():
        assert entry.policy.private_data_approved is False
    assert not MODEL_REGISTRY.get(SONNET).policy.execution_enabled


# --- registry helpers ------------------------------------------------------


def test_money_helpers_reject_invalid_amounts() -> None:
    assert round_up_micro_usd(Decimal("0.000001")) == 1
    assert round_up_micro_usd(Decimal(0)) == 0
    for bad in (Decimal(-1), Decimal("NaN"), Decimal("Infinity")):
        with pytest.raises(ValueError, match="non-negative"):
            round_up_micro_usd(bad)
    assert exact_sum([]) == 0
    assert exact_cost_micro_usd(3, Decimal("0.125")) == Decimal("0.375")


def test_price_set_version_lookup_and_highest_input_rate() -> None:
    entry = MODEL_REGISTRY.get(HAIKU)
    price_set = entry.price_sets[0]
    assert entry.price_set_version(price_set.pricing_version) is price_set
    with pytest.raises(LookupError):
        entry.price_set_version("anthropic:claude-haiku-5-5@1999-01-01")
    assert price_set.standard.max_input_rate == Decimal("0.20")
    assert price_set.long_context is not None
    assert price_set.long_context.rates.max_input_rate == Decimal("1")
