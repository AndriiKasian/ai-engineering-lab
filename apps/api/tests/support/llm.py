"""Test helpers for the LLM gateway and adapters (Block 3.3).

Builds an *enabled* test registry from copies of the catalog entries. The real
``MODEL_REGISTRY`` is never modified and keeps every model disabled.
"""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import uuid4

from app.infrastructure.llm import (
    MODEL_REGISTRY,
    AttemptTimeouts,
    DataClass,
    ExecutionGrant,
    LLMRequest,
    Message,
    ModelEntry,
    ModelRegistry,
    PrincipalKind,
    StructuredOutput,
    worst_case_cost_micro_usd,
)

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
TEST_REGISTRY_VERSION = "test-enabled"
LUNA = "openai:gpt-6-luna"
SOL = "openai:gpt-6.2-sol"
SONNET = "anthropic:claude-sonnet-5-5"
SECRET_CONTENT = "SENSITIVE-USER-CONTENT-7f3a"  # noqa: S105 - synthetic marker


def enabled(entry: ModelEntry, *, private_data: bool = True) -> ModelEntry:
    return replace(
        entry,
        policy=replace(
            entry.policy,
            execution_enabled=True,
            private_data_approved=private_data,
            inference_verified_on=date(2026, 12, 15),
        ),
    )


def enabled_registry(**overrides: ModelEntry) -> ModelRegistry:
    entries = [enabled(e) for e in MODEL_REGISTRY.entries()]
    entries = [overrides.get(e.key, e) for e in entries]
    return ModelRegistry(TEST_REGISTRY_VERSION, entries)


def request(
    text: str = f"hello {SECRET_CONTENT}",
    structured: StructuredOutput | None = None,
) -> LLMRequest:
    return LLMRequest(
        instructions="You are a test assistant.",
        messages=(Message("user", text),),
        structured_output=structured,
    )


def grant(
    registry: ModelRegistry,
    key: str = LUNA,
    *,
    principal_kind: PrincipalKind = PrincipalKind.PRIVATE,
    estimated_input_tokens: int = 1_000,
    max_output_tokens: int = 512,
    structured_output_name: str | None = None,
    reserved_micro_usd: int | None = None,
    deadline_at: datetime | None = None,
    first_delta_seconds: float = 60.0,
    idle_seconds: float = 30.0,
    **fields: Any,
) -> ExecutionGrant:
    entry = registry.get(key)
    price_set = entry.price_set_on(NOW.date())
    worst = worst_case_cost_micro_usd(
        price_set, estimated_input_tokens, max_output_tokens
    )
    data_class = (
        DataClass.PRIVATE if principal_kind is PrincipalKind.PRIVATE else DataClass.DEMO
    )
    values: dict[str, Any] = {
        "attempt_id": uuid4(),
        "claimed_at": NOW,
        "reservation_id": uuid4(),
        "reserved_micro_usd": worst
        if reserved_micro_usd is None
        else reserved_micro_usd,
        "model_key": key,
        "provider": entry.spec.provider,
        "model_id": entry.spec.provider_model_id,
        "registry_version": registry.version,
        "pricing_version": price_set.pricing_version,
        "max_output_tokens": max_output_tokens,
        "estimated_input_tokens": estimated_input_tokens,
        "reasoning": entry.policy.reasoning,
        "structured_output_name": structured_output_name,
        "timeouts": AttemptTimeouts(first_delta_seconds, idle_seconds),
        "deadline_at": deadline_at or NOW + timedelta(seconds=120),
        "principal_kind": principal_kind,
        "data_class": data_class,
    }
    values.update(fields)
    return ExecutionGrant(**values)


def clock() -> datetime:
    return NOW
