"""LLM Gateway: grant revalidation, single use, timeouts, cancellation (Block 3.3).

A scripted fake adapter stands in for the provider; no network is used.
"""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import aclosing
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from pydantic import BaseModel, ConfigDict

from app.infrastructure.llm import (
    MODEL_REGISTRY,
    AttemptFinished,
    AttemptOutcome,
    CapabilityStatus,
    DataClass,
    ExecutionEvidence,
    ExecutionGrant,
    GatewayEvent,
    GatewayRefusalError,
    LLMGateway,
    LLMRequest,
    ModelEntry,
    OutcomeStatus,
    PrincipalKind,
    Provider,
    ProviderAccepted,
    ProviderActivity,
    ProviderErrorCode,
    ReasoningSetting,
    RefusalCode,
    StructuredOutput,
    StructuredOutputError,
    TextDelta,
    TokenUsage,
    UsageBasis,
    UsageObserved,
    estimate_input_tokens,
    revalidate_grant,
    worst_case_cost_micro_usd,
)
from tests.support.llm import (
    LUNA,
    NOW,
    SECRET_CONTENT,
    SOL,
    SONNET,
    clock,
    enabled,
    enabled_registry,
    grant,
    request,
)

USAGE = TokenUsage(
    input_tokens=10,
    cached_input_tokens=0,
    cache_write_tokens=0,
    cache_write_extended_tokens=0,
    output_tokens=5,
    reasoning_tokens=0,
)


def completed(text: str = "hi", **fields: Any) -> AttemptFinished:
    return AttemptFinished(
        AttemptOutcome(
            status=OutcomeStatus.COMPLETED,
            execution=ExecutionEvidence.POSSIBLY_EXECUTED,
            usage_basis=UsageBasis.PROVIDER_REPORTED,
            usage=USAGE,
            text=text,
            **fields,
        )
    )


class FakeAdapter:
    """Yields scripted events; a float entry sleeps that many seconds."""

    def __init__(self, script: list[Any], provider: Provider = Provider.OPENAI) -> None:
        self._script = script
        self._provider = provider
        self.calls = 0
        self.closed = False

    @property
    def provider(self) -> Provider:
        return self._provider

    async def stream(
        self, grant: ExecutionGrant, entry: ModelEntry, request: LLMRequest
    ) -> AsyncIterator[GatewayEvent]:
        self.calls += 1
        try:
            for item in self._script:
                if isinstance(item, float):
                    await asyncio.sleep(item)
                elif isinstance(item, BaseException):
                    raise item
                else:
                    yield item
        finally:
            self.closed = True


def gateway(adapter: FakeAdapter, registry: Any = None, **kwargs: Any) -> LLMGateway:
    return LLMGateway(
        registry or enabled_registry(),
        {adapter.provider: adapter},
        clock=clock,
        **kwargs,
    )


async def collect(stream: AsyncIterator[GatewayEvent]) -> list[GatewayEvent]:
    return [event async for event in stream]


def refusal(gw: LLMGateway, g: ExecutionGrant, req: LLMRequest | None = None) -> str:
    with pytest.raises(GatewayRefusalError) as info:
        gw.stream(g, req or request())
    assert str(info.value) == info.value.code.value
    return info.value.code.value


# --- execution ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_executes_and_passes_events_through_in_order() -> None:
    adapter = FakeAdapter(
        [ProviderAccepted("req_1"), TextDelta("he"), TextDelta("llo"), completed()]
    )
    gw = gateway(adapter)
    events = await collect(gw.stream(grant(gw._registry), request()))
    assert [type(e) for e in events] == [
        ProviderAccepted,
        TextDelta,
        TextDelta,
        AttemptFinished,
    ]
    outcome = events[-1]
    assert isinstance(outcome, AttemptFinished)
    assert outcome.outcome.status is OutcomeStatus.COMPLETED
    assert outcome.outcome.usage == USAGE
    assert outcome.outcome.latency_ms is not None
    assert outcome.outcome.first_delta_ms is not None
    assert adapter.calls == 1
    assert adapter.closed


@pytest.mark.asyncio
async def test_stream_ending_without_terminal_event_fails_as_interrupted() -> None:
    adapter = FakeAdapter([ProviderAccepted("req_9"), TextDelta("partial")])
    gw = gateway(adapter)
    events = await collect(gw.stream(grant(gw._registry), request()))
    final = events[-1]
    assert isinstance(final, AttemptFinished)
    assert final.outcome.error_code is ProviderErrorCode.STREAM_INTERRUPTED
    assert final.outcome.execution is ExecutionEvidence.POSSIBLY_EXECUTED
    assert final.outcome.usage_basis is UsageBasis.MISSING
    assert final.outcome.provider_request_id == "req_9"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("script", "timeouts", "expected"),
    [
        # No first delta within the first-delta timeout.
        (
            [ProviderAccepted("r"), 0.5],
            {"first_delta_seconds": 0.05},
            "provider_timeout",
        ),
        # Idle between events after the first delta.
        (
            [TextDelta("a"), 0.5, TextDelta("b")],
            {"idle_seconds": 0.05},
            "provider_timeout",
        ),
    ],
)
async def test_first_delta_and_idle_timeouts(
    script: list[GatewayEvent | float], timeouts: dict[str, Any], expected: str
) -> None:
    adapter = FakeAdapter(script)
    gw = gateway(adapter)
    events = await collect(gw.stream(grant(gw._registry, **timeouts), request()))
    final = events[-1]
    assert isinstance(final, AttemptFinished)
    assert final.outcome.error_code == expected
    assert final.outcome.usage_basis is UsageBasis.MISSING
    assert adapter.closed


@pytest.mark.asyncio
async def test_deadline_exceeded_closes_the_provider_stream() -> None:
    adapter = FakeAdapter([TextDelta("a"), 0.01, TextDelta("b"), 0.5, completed()])
    gw = gateway(adapter)
    g = grant(gw._registry, deadline_at=NOW + timedelta(seconds=0.1))
    events = await collect(gw.stream(g, request()))
    final = events[-1]
    assert isinstance(final, AttemptFinished)
    assert final.outcome.error_code is ProviderErrorCode.DEADLINE_EXCEEDED
    assert adapter.closed


@pytest.mark.asyncio
async def test_closing_the_stream_early_closes_the_adapter() -> None:
    adapter = FakeAdapter([TextDelta("a"), TextDelta("b"), completed()])
    gw = gateway(adapter)
    async with aclosing(gw.stream(grant(gw._registry), request())) as stream:
        async for event in stream:
            assert isinstance(event, TextDelta)
            break
    assert adapter.closed


@pytest.mark.asyncio
async def test_cancelling_the_consumer_closes_the_adapter_and_propagates() -> None:
    adapter = FakeAdapter([TextDelta("a"), 10.0, completed()])
    gw = gateway(adapter)
    started = asyncio.Event()

    async def consume() -> None:
        async with aclosing(gw.stream(grant(gw._registry), request())) as stream:
            async for _ in stream:
                started.set()

    task = asyncio.create_task(consume())
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert adapter.closed


# --- structured output ------------------------------------------------------


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answer: str
    confidence: int


@pytest.mark.asyncio
async def test_structured_output_is_validated_with_pydantic() -> None:
    structured = StructuredOutput.from_model(Answer)
    adapter = FakeAdapter([completed('{"answer": "x", "confidence": 3}')])
    gw = gateway(adapter)
    g = grant(gw._registry, structured_output_name="Answer")
    events = await collect(gw.stream(g, request(structured=structured)))
    final = events[-1]
    assert isinstance(final, AttemptFinished)
    assert final.outcome.structured == Answer(answer="x", confidence=3)


@pytest.mark.asyncio
async def test_invalid_structured_output_fails_and_keeps_usage() -> None:
    structured = StructuredOutput.from_model(Answer)
    adapter = FakeAdapter([completed(f'{{"answer": "{SECRET_CONTENT}"}}')])
    gw = gateway(adapter)
    g = grant(gw._registry, structured_output_name="Answer")
    events = await collect(gw.stream(g, request(structured=structured)))
    final = events[-1]
    assert isinstance(final, AttemptFinished)
    assert final.outcome.status is OutcomeStatus.FAILED
    assert final.outcome.error_code is ProviderErrorCode.STRUCTURED_OUTPUT_INVALID
    assert final.outcome.usage == USAGE
    assert final.outcome.structured is None
    assert SECRET_CONTENT not in repr(final.outcome)


@pytest.mark.asyncio
async def test_refusal_is_not_validated_as_structured_output() -> None:
    structured = StructuredOutput.from_model(Answer)
    adapter = FakeAdapter([completed("", refusal="no")])
    gw = gateway(adapter)
    g = grant(gw._registry, structured_output_name="Answer")
    events = await collect(gw.stream(g, request(structured=structured)))
    final = events[-1]
    assert isinstance(final, AttemptFinished)
    assert final.outcome.status is OutcomeStatus.COMPLETED
    assert final.outcome.refusal == "no"


def test_non_strict_structured_output_model_is_rejected() -> None:
    class Loose(BaseModel):
        answer: str
        note: str = "default"

    with pytest.raises(StructuredOutputError):
        StructuredOutput.from_model(Loose)


# --- revalidation and refusals ------------------------------------------------


def test_shipped_catalog_refuses_private_data_and_unverified_models() -> None:
    # Block 3.6: Luna, Sol and Haiku are enabled, Sonnet is not; no model is
    # approved for private data, so every private grant is refused.
    adapter = FakeAdapter([completed()])
    gw = LLMGateway(MODEL_REGISTRY, {Provider.OPENAI: adapter}, clock=clock)
    expected = {
        "openai:gpt-6-luna": "provider_not_approved_for_data",
        "openai:gpt-6.2-sol": "provider_not_approved_for_data",
        "anthropic:claude-haiku-5-5": "provider_not_approved_for_data",
        "anthropic:claude-sonnet-5-5": "model_not_enabled",
    }
    for entry in MODEL_REGISTRY.entries():
        assert not entry.policy.private_data_approved
        g = grant(MODEL_REGISTRY, entry.key)
        assert refusal(gw, g) == expected[entry.key]
    # Demo grants pass revalidation only for the enabled demo-allowed models.
    demo = grant(MODEL_REGISTRY, LUNA, principal_kind=PrincipalKind.DEMO)
    assert revalidate_grant(demo, request(), MODEL_REGISTRY, NOW).key == LUNA
    sol_demo = grant(MODEL_REGISTRY, SOL, principal_kind=PrincipalKind.DEMO)
    assert refusal(gw, sol_demo) == "model_not_allowed"
    assert adapter.calls == 0


def _with(entry_key: str, **policy: Any) -> Any:
    entry = enabled(MODEL_REGISTRY.get(entry_key))
    return replace(entry, policy=replace(entry.policy, **policy))


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"model_key": "openai:unknown"}, "model_not_allowed"),
        ({"registry_version": "other"}, "grant_mismatch"),
        ({"model_id": "gpt-6.2-sol"}, "grant_mismatch"),
        ({"provider": Provider.ANTHROPIC}, "grant_mismatch"),
        ({"pricing_version": "openai:gpt-6-luna@2020-01-01"}, "grant_mismatch"),
        ({"reasoning": ReasoningSetting(effort="max")}, "grant_mismatch"),
        ({"structured_output_name": "Answer"}, "grant_mismatch"),
        ({"deadline_at": NOW}, "deadline_exceeded"),
        ({"deadline_at": NOW.replace(tzinfo=None)}, "invalid_grant"),
        ({"principal_kind": "private"}, "invalid_grant"),
        ({"principal_kind": "demo"}, "invalid_grant"),
        ({"data_class": "private"}, "invalid_grant"),
        ({"data_class": DataClass.DEMO}, "invalid_grant"),
        ({"provider": "openai"}, "invalid_grant"),
        ({"max_output_tokens": 0}, "invalid_grant"),
        ({"max_output_tokens": True}, "invalid_grant"),
        ({"reserved_micro_usd": -1}, "invalid_grant"),
        ({"estimated_input_tokens": 1.5}, "invalid_grant"),
    ],
)
def test_grant_fields_are_revalidated(change: dict[str, Any], expected: str) -> None:
    adapter = FakeAdapter([completed()])
    gw = gateway(adapter)
    g = replace(grant(gw._registry), **change)
    assert refusal(gw, g) == expected
    assert adapter.calls == 0


def test_demo_principal_cannot_use_a_private_only_model() -> None:
    gw = gateway(FakeAdapter([completed()]))
    g = grant(gw._registry, SOL, principal_kind=PrincipalKind.PRIVATE)
    demo = replace(g, principal_kind=PrincipalKind.DEMO, data_class=DataClass.DEMO)
    assert refusal(gw, demo) == "model_not_allowed"


def test_demo_principal_is_capped_at_the_demo_output_limit() -> None:
    gw = gateway(FakeAdapter([completed()]))
    g = grant(gw._registry, principal_kind=PrincipalKind.DEMO, max_output_tokens=513)
    assert refusal(gw, g) == "output_limit_exceeded"
    ok = grant(gw._registry, principal_kind=PrincipalKind.DEMO, max_output_tokens=512)
    gw.stream(ok, request())


def test_private_data_requires_provider_approval() -> None:
    registry = enabled_registry(**{LUNA: _with(LUNA, private_data_approved=False)})
    gw = gateway(FakeAdapter([completed()]), registry)
    assert refusal(gw, grant(registry)) == "provider_not_approved_for_data"
    # Demo content does not need private-data approval.
    gw.stream(grant(registry, principal_kind=PrincipalKind.DEMO), request())


@pytest.mark.parametrize(
    "status", [CapabilityStatus.UNVERIFIED, CapabilityStatus.UNSUPPORTED]
)
def test_missing_or_unverified_capabilities_are_refused(
    status: CapabilityStatus,
) -> None:
    entry = enabled(MODEL_REGISTRY.get(LUNA))
    caps = entry.spec.capabilities
    no_stream = replace(
        entry, spec=replace(entry.spec, capabilities=replace(caps, streaming=status))
    )
    no_structured = replace(
        entry,
        spec=replace(entry.spec, capabilities=replace(caps, structured_output=status)),
    )
    gw = gateway(FakeAdapter([completed()]), enabled_registry(**{LUNA: no_stream}))
    assert refusal(gw, grant(gw._registry)) == "capability_missing"
    gw = gateway(FakeAdapter([completed()]), enabled_registry(**{LUNA: no_structured}))
    structured = StructuredOutput.from_model(Answer)
    g = grant(gw._registry, structured_output_name="Answer")
    assert refusal(gw, g, request(structured=structured)) == "capability_missing"
    gw.stream(grant(gw._registry), request())  # plain text still allowed


def test_output_above_application_cap_is_refused() -> None:
    gw = gateway(FakeAdapter([completed()]))
    assert refusal(gw, grant(gw._registry, max_output_tokens=2_049)) == (
        "output_limit_exceeded"
    )
    # Revalidation passes; only the Anthropic adapter (Block 3.4) is missing.
    sonnet = grant(gw._registry, SONNET, max_output_tokens=4_096)
    assert refusal(gw, sonnet) == "provider_not_configured"


def test_estimate_must_cover_the_serialized_request() -> None:
    gw = gateway(FakeAdapter([completed()]))
    req = request()
    small = grant(gw._registry, estimated_input_tokens=req.serialized_size_bytes() - 1)
    assert refusal(gw, small, req) == "estimate_below_request"


@pytest.mark.parametrize("key", [LUNA, SONNET])
def test_estimate_must_include_the_framing_allowances(key: str) -> None:
    # Block 3.5: the bytes alone are not enough; the grant's estimate must be at
    # least the full admission estimate, framing included.
    gw = gateway(FakeAdapter([completed()]))
    req = request()
    provider = gw._registry.get(key).spec.provider
    full = estimate_input_tokens(req, provider)
    assert full > req.serialized_size_bytes()
    bytes_only = grant(
        gw._registry, key, estimated_input_tokens=req.serialized_size_bytes()
    )
    assert refusal(gw, bytes_only, req) == "estimate_below_request"
    exact = grant(gw._registry, key, estimated_input_tokens=full)
    assert revalidate_grant(exact, req, gw._registry, NOW).key == key


def test_context_check_uses_ninety_percent_of_the_window() -> None:
    gw = gateway(FakeAdapter([completed()]))
    window = MODEL_REGISTRY.get(SONNET).spec.context_window_tokens
    limit = window * 9 // 10
    over = grant(
        gw._registry, SONNET, estimated_input_tokens=limit - 511, max_output_tokens=512
    )
    assert refusal(gw, over) == "context_exceeded"
    at = grant(
        gw._registry, SONNET, estimated_input_tokens=limit - 512, max_output_tokens=512
    )
    assert refusal(gw, at) == "provider_not_configured"
    # The provider's input limit applies too (OpenAI: 922,000 < 90% of 1.05M).
    above_input = grant(
        gw._registry, estimated_input_tokens=922_001, max_output_tokens=1
    )
    assert refusal(gw, above_input) == "context_exceeded"


def test_reservation_must_cover_the_worst_case() -> None:
    gw = gateway(FakeAdapter([completed()]))
    g = grant(gw._registry)
    assert refusal(gw, replace(g, reserved_micro_usd=g.reserved_micro_usd - 1)) == (
        "reservation_insufficient"
    )


def test_attempt_is_executed_at_most_once_per_process() -> None:
    adapter = FakeAdapter([completed()])
    gw = gateway(adapter)
    g = grant(gw._registry)
    gw.stream(g, request())
    assert refusal(gw, g) == "grant_already_used"


def test_provider_without_adapter_is_refused() -> None:
    gw = gateway(FakeAdapter([completed()]))
    assert refusal(gw, grant(gw._registry, SONNET, max_output_tokens=10)) == (
        "provider_not_configured"
    )


def test_adapter_must_match_its_provider() -> None:
    with pytest.raises(ValueError, match="wrong provider"):
        LLMGateway(
            enabled_registry(),
            {Provider.ANTHROPIC: FakeAdapter([], Provider.OPENAI)},
        )


def test_refusal_codes_are_safe_values() -> None:
    assert {code.value for code in RefusalCode} >= {
        "model_not_allowed",
        "capability_missing",
        "context_exceeded",
        "provider_not_approved_for_data",
    }


# --- registry hardening -------------------------------------------------------


@pytest.mark.parametrize("kind", ["private", "demo", None, 1])
def test_output_cap_lookup_rejects_untrusted_principal_values(kind: Any) -> None:
    policy = MODEL_REGISTRY.get(LUNA).policy
    with pytest.raises(TypeError):
        policy.max_output_tokens_for(kind)


def test_registry_lookup_table_is_read_only() -> None:
    with pytest.raises(TypeError):
        MODEL_REGISTRY._by_key["x"] = MODEL_REGISTRY.get(LUNA)  # type: ignore[index]


def test_worst_case_cost_rounds_the_exact_sum_up_once() -> None:
    price_set = MODEL_REGISTRY.get(LUNA).price_set_on(NOW.date())
    # 1 x 0.10 + 1 x 0.50 = 0.60 micro-USD -> 1 (two rounded parts would be 2).
    assert worst_case_cost_micro_usd(price_set, 1, 1) == 1
    # 1,000 x 0.10 + 512 x 0.50 = 356 exactly.
    assert worst_case_cost_micro_usd(price_set, 1_000, 512) == 356
    # Long-context tier above 272,000 input tokens: 0.20 and 0.75.
    assert worst_case_cost_micro_usd(price_set, 272_001, 10) == int(
        (Decimal(272_001) * Decimal("0.20") + 10 * Decimal("0.75")).to_integral_value(
            rounding="ROUND_CEILING"
        )
    )
    with pytest.raises(ValueError, match="non-negative"):
        worst_case_cost_micro_usd(price_set, -1, 1)


@pytest.mark.parametrize(
    ("key", "threshold"),
    [(LUNA, 272_000), ("anthropic:claude-haiku-5-5", 100_000)],
)
def test_reservation_check_uses_the_long_context_tier_above_the_threshold(
    key: str, threshold: int
) -> None:
    gw = gateway(FakeAdapter([completed()]))
    price_set = MODEL_REGISTRY.get(key).price_set_on(NOW.date())
    assert price_set.long_context is not None
    assert price_set.long_context.threshold_tokens == threshold
    standard = price_set.standard
    above = threshold + 1
    standard_worst = int(
        (above * standard.input + 512 * standard.output).to_integral_value(
            rounding="ROUND_CEILING"
        )
    )
    long_worst = worst_case_cost_micro_usd(price_set, above, 512)
    assert long_worst > standard_worst
    # A reservation sized at standard rates is refused above the threshold.
    under = grant(gw._registry, key, estimated_input_tokens=above)
    assert under.reserved_micro_usd == long_worst
    assert refusal(gw, replace(under, reserved_micro_usd=standard_worst)) == (
        "reservation_insufficient"
    )
    # At the threshold the standard tier applies ("more than" the threshold).
    assert worst_case_cost_micro_usd(price_set, threshold, 512) == int(
        (threshold * standard.input + 512 * standard.output).to_integral_value(
            rounding="ROUND_CEILING"
        )
    )
    # With the long-tier amount, revalidation passes (Haiku: no adapter yet).
    expected = "provider_not_configured" if key != LUNA else None
    if expected:
        assert refusal(gw, under) == expected
    else:
        gw.stream(under, request())


# --- Block 3.4 review findings ----------------------------------------------------


@pytest.mark.asyncio
async def test_deadline_is_fixed_when_the_stream_is_created() -> None:
    adapter = FakeAdapter([completed()])
    gw = gateway(adapter)
    g = grant(gw._registry, deadline_at=NOW + timedelta(seconds=0.05))
    stream = gw.stream(g, request())
    await asyncio.sleep(0.1)  # the consumer starts reading late
    events = await collect(stream)
    final = events[-1]
    assert isinstance(final, AttemptFinished)
    assert final.outcome.error_code is ProviderErrorCode.DEADLINE_EXCEEDED
    # The adapter never started, so nothing was sent.
    assert final.outcome.execution is ExecutionEvidence.NOT_SENT
    assert adapter.calls == 0


@pytest.mark.asyncio
async def test_delayed_consumption_does_not_extend_the_deadline() -> None:
    adapter = FakeAdapter([TextDelta("a"), 0.2, completed()])
    gw = gateway(adapter)
    g = grant(gw._registry, deadline_at=NOW + timedelta(seconds=0.2))
    stream = gw.stream(g, request())
    await asyncio.sleep(0.1)
    events = await collect(stream)
    final = events[-1]
    assert isinstance(final, AttemptFinished)
    assert final.outcome.error_code is ProviderErrorCode.DEADLINE_EXCEEDED
    assert final.outcome.execution is ExecutionEvidence.POSSIBLY_EXECUTED


def test_executed_attempts_are_pruned_after_their_deadline() -> None:
    now = [NOW]
    registry = enabled_registry()
    adapter = FakeAdapter([completed()])
    gw = LLMGateway(registry, {Provider.OPENAI: adapter}, clock=lambda: now[0])
    first = grant(registry, deadline_at=NOW + timedelta(seconds=10))
    gw.stream(first, request())
    assert refusal(gw, first) == "grant_already_used"
    now[0] = NOW + timedelta(seconds=11)
    later = grant(registry, deadline_at=now[0] + timedelta(seconds=10))
    gw.stream(later, request())
    assert set(gw._executed) == {later.attempt_id}
    # The expired grant stays refused, by its deadline.
    assert refusal(gw, first) == "deadline_exceeded"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [
        RuntimeError(SECRET_CONTENT),
        KeyError(SECRET_CONTENT),
        TimeoutError(SECRET_CONTENT),
    ],
)
async def test_exceptions_escaping_an_adapter_become_a_safe_failure(
    error: Exception, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    adapter = FakeAdapter(
        [ProviderAccepted("req_x"), UsageObserved(USAGE), TextDelta("a"), error]
    )
    gw = gateway(adapter)
    events = await collect(gw.stream(grant(gw._registry), request()))
    final = events[-1]
    assert isinstance(final, AttemptFinished)
    assert final.outcome.status is OutcomeStatus.FAILED
    assert final.outcome.error_code is ProviderErrorCode.PROVIDER_ERROR
    assert final.outcome.execution is ExecutionEvidence.POSSIBLY_EXECUTED
    assert final.outcome.provider_request_id == "req_x"
    # Usage observed before the failure is kept as partial, never as final.
    assert final.outcome.usage_basis is UsageBasis.PARTIAL
    assert final.outcome.usage == USAGE
    assert type(error).__name__ in caplog.text
    assert SECRET_CONTENT not in caplog.text
    assert adapter.closed


@pytest.mark.asyncio
async def test_provider_activity_resets_the_idle_timer_and_is_not_passed_on() -> None:
    activity: list[Any] = []
    for _ in range(6):
        activity += [0.03, ProviderActivity()]
    adapter = FakeAdapter([TextDelta("a"), *activity, TextDelta("b"), completed()])
    gw = gateway(adapter)
    g = grant(gw._registry, idle_seconds=0.1)
    events = await collect(gw.stream(g, request()))
    assert not any(isinstance(e, ProviderActivity) for e in events)
    final = events[-1]
    assert isinstance(final, AttemptFinished)
    assert final.outcome.status is OutcomeStatus.COMPLETED


@pytest.mark.asyncio
async def test_timeout_keeps_partial_usage() -> None:
    adapter = FakeAdapter([UsageObserved(USAGE), TextDelta("a"), 0.5])
    gw = gateway(adapter)
    events = await collect(gw.stream(grant(gw._registry, idle_seconds=0.05), request()))
    assert UsageObserved(USAGE) in events
    final = events[-1]
    assert isinstance(final, AttemptFinished)
    assert final.outcome.error_code is ProviderErrorCode.TIMEOUT
    assert final.outcome.usage_basis is UsageBasis.PARTIAL
