"""Controlled inference verification (Block 3.6; ADR-0009 D16, model enablement).

A developer-run command, outside the ``app`` package: no route, composition
root or application module imports it, so it is unavailable through the API.

Default: **dry run**. It prints the fixed plan (models, synthetic requests,
output caps, worst-case reservations) and makes no network or database call.

**Synthetic-only isolation.** Every request is synthetic and runs as a synthetic
demo principal, so its data class is ``demo``: no private data is sent and no
model's ``private_data_approved`` is changed (all stay false). The application's
production policies are untouched. Only this process builds, in memory:

- a verification copy of the registry in which the selected models are
  execution-enabled and allowed for the demo principal kind with their private
  output cap (Sol and Sonnet are private-only in the catalog);
- a verification execution policy whose demo limits equal the private ones
  (output cap, input size, first-delta timeout, run deadline), whose budget
  scopes are all limited to the approved amount, and with retries disabled.

Neither copy is reachable from the application, and no general switch exists:
the shipped catalog and settings are read, never changed.

**Normal lifecycle.** Each request goes through ``ChatExecutor``: a manual
routing decision for the planned model (Block 3.7; never another model),
admission with the decision's replay and the gateway's revalidation, the run
quota, a budget reservation in the development database's ledger, the
database claim, the gateway and adapter, accounting, the usage record and
settlement.

``--execute`` sends requests only when every guard passes: the approved limit
is given, at most ``HARD_CEILING_USD`` and at least the plan's worst case; the
keys and database URL are configured. Limits enforced during the run:

- **requests:** at most ``MAX_PROVIDER_REQUESTS``; each run has exactly one
  attempt (``max_attempts=1``), so retries cannot add provider requests;
- **money:** before each admission the harness stops unless the charges so far
  (overruns included) plus the next request's worst case fit the approved
  limit; the ledger enforces the same limit on reservations plus settled
  charges in every scope.

This is an application-side, conditional limit. A charge can exceed its
reservation (an overrun is still booked in full), and the provider's invoice
is computed by the provider: the limit cannot guarantee the final bill. The
provider-side spend limits remain the outer safety layer.

Evidence goes to ``.local/inference-verification/`` (git-ignored, mode 600)
without prompts, response text (length and SHA-256 only), provider messages or
credentials. A failed check stops that model's remaining requests; a
rate-limit, spend-block or overload code, any refusal or exception, or the
limit stops the run.
"""

import argparse
import asyncio
import dataclasses
import hashlib
import json
import os
import sys
import uuid
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Final

from pydantic import BaseModel, ConfigDict

from app.config import Settings, load_settings
from app.infrastructure.database import create_database
from app.infrastructure.llm import (
    MODEL_REGISTRY,
    AnthropicAdapter,
    LLMGateway,
    LLMRequest,
    ManualSelection,
    Message,
    ModelRegistry,
    OpenAIAdapter,
    Provider,
    ProviderAccepted,
    StructuredOutput,
    TextDelta,
    UsageObserved,
    create_anthropic_client,
    create_openai_client,
    estimate_attempt,
)
from app.modules.conversations import ChatExecutor, ExecutionFinished, ExecutionPolicy
from app.modules.identity import (
    BudgetLimits,
    BudgetScope,
    DemoPrincipal,
    remaining_budget,
)

HARD_CEILING_USD: Final = Decimal("0.50")
MAX_PROVIDER_REQUESTS: Final = 20
EVIDENCE_DIR: Final = (
    Path(__file__).resolve().parents[3] / ".local" / "inference-verification"
)
STOP_ALL_CODES: Final = frozenset(
    {"provider_rate_limited", "provider_spend_blocked", "provider_overloaded"}
)
MODELS: Final = (
    "openai:gpt-6-luna",
    "openai:gpt-6.2-sol",
    "anthropic:claude-haiku-5-5",
    "anthropic:claude-sonnet-5-5",
)
INSTRUCTIONS: Final = (
    "You are a verification assistant for an automated test. "
    "Follow the instruction exactly and do not add anything else."
)
# OpenAI's minimum cacheable prompt for GPT-5.6 and later is 1,024 visible
# input tokens (prompt-caching guide, read 2026-12-16). The probe is about
# 12 KiB of synthetic text, so the reported input must reach
# ``CACHE_PROBE_MIN_TOKENS`` (twice the minimum) for the probe to count.
CACHE_PROBE_MIN_TOKENS: Final = 2_048
CACHE_PROBE_TEXT: Final = " ".join(
    f"Synthetic verification sentence number {n} about colours, rivers and maps."
    for n in range(1, 161)
)
# Needs several steps (inclusion-exclusion), so a reasoning model is likely to
# reason; whether it did is read from the reported reasoning or thinking
# tokens, never from the answer. Expected answer: 208.
REASONING_PROMPT: Final = (
    "How many positive integers less than 1000 are divisible by 7 or by 11, "
    "but not by both? Reply with only the number."
)


# The targeted Sonnet 5.5 thinking probe (R5; Block 3.6 review). Adaptive
# thinking decides per request whether to think, and no effort level guarantees
# a thinking block, so the task needs several dependent steps and the
# instructions follow Anthropic's documented encouragement ("Think carefully
# before responding"). Evidence is the streamed thinking-block metadata and
# the reported thinking tokens, never the answer. Expected answer: 234
# (16 steps x 15 primes = 240, minus digit sum 6).
THINKING_PROBE_INSTRUCTIONS: Final = (
    "You are a verification assistant for an automated test. This task involves "
    "multistep reasoning. Think carefully before responding."
)
THINKING_PROBE_PROMPT: Final = (
    "Start at 7. Repeatedly apply: if the number is even, halve it; otherwise "
    "multiply it by 3 and add 1. Count the steps needed to reach 1. Multiply "
    "that count by the number of primes below 50, then subtract the sum of the "
    "digits of the product. Reply with only the final number."
)
THINKING_PROBE_MODEL: Final = "anthropic:claude-sonnet-5-5"


class VerificationResult(BaseModel):
    """The structured output requested by R2 (strict schema)."""

    model_config = ConfigDict(extra="forbid")
    answer: str
    count: int


@dataclasses.dataclass(frozen=True, slots=True)
class PlannedRequest:
    request_id: str
    purpose: str
    request: LLMRequest
    expect_structured: bool = False
    reasoning_probe: bool = False
    cache_probe: bool = False


def planned_requests(provider: Provider) -> tuple[PlannedRequest, ...]:
    structured = StructuredOutput.from_model(VerificationResult, "verification_result")
    common = (
        PlannedRequest(
            "R1",
            "streaming, text, stop reason, usage, timing, service terms",
            LLMRequest(
                INSTRUCTIONS, (Message("user", "Reply with exactly the word: ready"),)
            ),
        ),
        PlannedRequest(
            "R2",
            "structured output validated with the Pydantic model",
            LLMRequest(
                INSTRUCTIONS,
                (Message("user", "Return answer set to ok and count set to 3."),),
                structured,
            ),
            expect_structured=True,
        ),
        PlannedRequest(
            "R3",
            "reasoning or thinking tokens within the output cap and timeouts",
            LLMRequest(INSTRUCTIONS, (Message("user", REASONING_PROMPT),)),
            reasoning_probe=True,
        ),
    )
    if provider is not Provider.OPENAI:
        # Anthropic caches only on request (cache_control is never sent): every
        # response is checked for zero cache usage instead of a dedicated probe.
        return common
    probe = LLMRequest(
        INSTRUCTIONS, (Message("user", f"{CACHE_PROBE_TEXT}\nReply with: done"),)
    )
    return (
        *common,
        PlannedRequest(
            "R4a",
            "cache probe 1/2: eligible prompt, explicit mode, no cache write",
            probe,
            cache_probe=True,
        ),
        PlannedRequest(
            "R4b",
            "cache probe 2/2: identical prompt within 30 minutes, no cached read",
            probe,
            cache_probe=True,
        ),
    )


def thinking_probe() -> tuple[PlannedRequest, ...]:
    return (
        PlannedRequest(
            "R5",
            "Sonnet adaptive thinking: blocks, tokens, max_tokens and timeouts",
            LLMRequest(
                THINKING_PROBE_INSTRUCTIONS, (Message("user", THINKING_PROBE_PROMPT),)
            ),
            reasoning_probe=True,
        ),
    )


def requests_for(provider: Provider, probe: bool) -> tuple[PlannedRequest, ...]:
    return thinking_probe() if probe else planned_requests(provider)


def verification_registry(models: Sequence[str]) -> ModelRegistry:
    """In-memory copy: the selection is enabled and allowed for the demo kind.

    The demo output cap of a selected model becomes its private cap; private
    data approval is never changed.
    """
    today = datetime.now(UTC).date()
    entries = []
    for entry in MODEL_REGISTRY.entries():
        if entry.key in models:
            entry = dataclasses.replace(
                entry,
                policy=dataclasses.replace(
                    entry.policy,
                    execution_enabled=True,
                    inference_verified_on=today,
                    demo_max_output_tokens=entry.policy.private_max_output_tokens,
                ),
            )
        entries.append(entry)
    return ModelRegistry(f"{MODEL_REGISTRY.version}+verification", entries)


def verification_policy(
    settings: Settings,
    limit_micro_usd: int,
    *,
    prior_project_micro_usd: int = 0,
    prior_demo_micro_usd: int = 0,
) -> ExecutionPolicy:
    """Demo limits equal to the private ones; budgets allow the approved amount.

    The approved limit is **additional** to what the shared daily windows
    already hold (reserved plus settled, overruns included): the
    ``project_global`` and ``demo_global`` limits are that prior amount plus
    the approval, so earlier charges on the same UTC day neither consume the
    approval nor are exceeded by it. The fresh demo session's window starts
    empty.
    """
    policy = ExecutionPolicy.from_settings(settings)
    return dataclasses.replace(
        policy,
        demo=policy.private,
        budgets=BudgetLimits(
            project_global=prior_project_micro_usd + limit_micro_usd,
            private_user=limit_micro_usd,
            demo_global=prior_demo_micro_usd + limit_micro_usd,
            demo_session=limit_micro_usd,
        ),
    )


async def prior_daily_usage(database: Any, limit_micro_usd: int) -> tuple[int, int]:
    """Reserved plus settled today in ``project_global`` and ``demo_global``."""
    probe = DemoPrincipal(
        session_id=uuid.uuid4(), expires_at=datetime.now(UTC) + timedelta(hours=2)
    )
    limits = BudgetLimits(
        project_global=limit_micro_usd,
        private_user=limit_micro_usd,
        demo_global=limit_micro_usd,
        demo_session=limit_micro_usd,
    )
    async with database.session_factory() as session:
        remaining = await remaining_budget(session, probe, limits)
    return (
        limit_micro_usd - remaining[BudgetScope.PROJECT_GLOBAL],
        limit_micro_usd - remaining[BudgetScope.DEMO_GLOBAL],
    )


@dataclasses.dataclass(frozen=True, slots=True)
class PlanRow:
    model_key: str
    request_id: str
    estimated_input_tokens: int
    max_output_tokens: int
    worst_case_micro_usd: int


def plan(
    models: Sequence[str], settings: Settings, day: date, *, probe: bool = False
) -> list[PlanRow]:
    registry = verification_registry(models)
    policy = verification_policy(settings, 1)
    rows = []
    for key in models:
        entry = registry.get(key)
        registry_cap = entry.policy.demo_max_output_tokens or 0
        cap = min(
            policy.demo.max_output_tokens, registry_cap, entry.spec.max_output_tokens
        )
        for planned in requests_for(entry.spec.provider, probe):
            estimate = estimate_attempt(entry, planned.request, cap, day)
            rows.append(
                PlanRow(
                    key,
                    planned.request_id,
                    estimate.estimated_input_tokens,
                    cap,
                    estimate.worst_case_micro_usd,
                )
            )
    if len(rows) > MAX_PROVIDER_REQUESTS:
        raise GuardError("the plan exceeds the provider request limit")
    return rows


class GuardError(Exception):
    """A precondition of ``--execute`` is not met; nothing was sent."""


def check_guards(approved_usd: Decimal | None, total_micro_usd: int) -> int:
    """Return the approved limit in micro-USD, or raise ``GuardError``."""
    if approved_usd is None:
        raise GuardError("--approved-limit-usd is required with --execute")
    if not Decimal(0) < approved_usd <= HARD_CEILING_USD:
        raise GuardError(f"the approved limit must be in (0, {HARD_CEILING_USD}] USD")
    limit = int(approved_usd * 1_000_000)
    if total_micro_usd > limit:
        raise GuardError("the plan's worst case exceeds the approved limit")
    return limit


def expects_reasoning(key: str) -> bool:
    """Whether the registry setting asks for reasoning or thinking."""
    setting = MODEL_REGISTRY.get(key).policy.reasoning
    if setting.thinking is not None:
        return setting.thinking.value != "disabled"
    return setting.effort not in (None, "none")


def evaluate(
    key: str,
    planned: PlannedRequest,
    events: list[Any],
    finished: ExecutionFinished,
    first_delta_limit_ms: int,
) -> dict[str, bool]:
    outcome, cost = finished.outcome, finished.cost
    usage = cost.usage
    kinds = [type(e).__name__ for e in events]
    reasoning = usage.reasoning_tokens if usage is not None else -1
    checks = {
        "completed": outcome.status.value == "completed",
        "stop_end_turn": outcome.stop_reason is not None
        and outcome.stop_reason.value == "end_turn",
        "single_attempt": finished.attempts == 1,
        "provider_reported_usage": cost.usage_basis.value == "provider_reported",
        "cost_provider_reported": cost.cost_basis.value == "provider_reported",
        "no_usage_flags": not cost.usage_flags,
        "no_accounting_flags": not cost.flags,
        "accepted_first": bool(kinds) and kinds[0] == ProviderAccepted.__name__,
        "text_streamed": TextDelta.__name__ in kinds,
        "first_delta_in_time": outcome.first_delta_ms is not None
        and outcome.first_delta_ms < first_delta_limit_ms,
        "calculated_within_reservation": cost.calculated_micro_usd is not None
        and cost.calculated_micro_usd <= cost.reserved_micro_usd,
        "output_within_cap": usage is not None
        and usage.reasoning_tokens <= usage.output_tokens <= cost.max_output_tokens,
        "input_within_estimate": usage is not None
        and usage.total_input_tokens <= cost.estimated_input_tokens,
        "no_cache_usage": usage is not None
        and usage.cached_input_tokens
        + usage.cache_write_tokens
        + usage.cache_write_extended_tokens
        == 0,
    }
    if not expects_reasoning(key):
        # Reasoning off (Luna effort none) or thinking disabled (Haiku).
        checks["no_reasoning_tokens"] = reasoning == 0
    elif planned.reasoning_probe:
        # Reasoning counts as observed only from reported tokens and, where the
        # adapter can see them (Anthropic), streamed thinking blocks.
        checks["reasoning_tokens_reported"] = reasoning > 0
        observed = outcome.reasoning
        if observed is not None:
            checks["thinking_blocks_streamed"] = (
                observed.blocks + observed.redacted_blocks > 0
            )
            checks["thinking_count_reported"] = observed.tokens_reported
    if planned.cache_probe:
        checks["cache_probe_eligible"] = (
            usage is not None and usage.total_input_tokens >= CACHE_PROBE_MIN_TOKENS
        )
    if planned.expect_structured:
        structured = outcome.structured
        checks["structured_valid"] = (
            isinstance(structured, VerificationResult)
            and structured.answer == "ok"
            and structured.count == 3
        )
    return checks


def evidence(
    key: str,
    planned: PlannedRequest,
    events: list[Any],
    finished: ExecutionFinished,
    checks: dict[str, bool],
) -> dict[str, Any]:
    outcome, cost = finished.outcome, finished.cost
    usage = cost.usage
    return {
        "model_key": key,
        "request_id": planned.request_id,
        "purpose": planned.purpose,
        "attempt_id": str(finished.attempt_id),
        "attempts": finished.attempts,
        "pricing_version": cost.pricing_version,
        "provider_request_id": cost.provider_request_id,
        "event_types": [type(e).__name__ for e in events],
        "text_deltas": sum(isinstance(e, TextDelta) for e in events),
        "usage_updates": sum(isinstance(e, UsageObserved) for e in events),
        "status": outcome.status.value,
        "stop_reason": outcome.stop_reason.value if outcome.stop_reason else None,
        "error_code": outcome.error_code.value if outcome.error_code else None,
        "text_length": len(outcome.text),
        "text_sha256": hashlib.sha256(outcome.text.encode()).hexdigest(),
        "reasoning_answer_correct": (
            outcome.text.strip() == ("234" if planned.request_id == "R5" else "208")
            if planned.reasoning_probe
            else None
        ),
        "usage_basis": cost.usage_basis.value,
        "usage": None
        if usage is None
        else {
            "input": usage.input_tokens,
            "cached_input": usage.cached_input_tokens,
            "cache_write": usage.cache_write_tokens,
            "cache_write_extended": usage.cache_write_extended_tokens,
            "output": usage.output_tokens,
            "reasoning": usage.reasoning_tokens,
            "total_input": usage.total_input_tokens,
        },
        "usage_flags": sorted(f.value for f in cost.usage_flags),
        "unknown_usage_fields": list(usage.unknown_fields) if usage else [],
        "estimated_input_tokens": cost.estimated_input_tokens,
        "max_output_tokens": cost.max_output_tokens,
        "reserved_micro_usd": cost.reserved_micro_usd,
        "calculated_micro_usd": cost.calculated_micro_usd,
        "charge_micro_usd": cost.charge_micro_usd,
        "cost_basis": cost.cost_basis.value,
        "accounting_flags": sorted(f.value for f in cost.flags),
        "latency_ms": outcome.latency_ms,
        "first_delta_ms": outcome.first_delta_ms,
        "reasoning_observation": None
        if outcome.reasoning is None
        else {
            "thinking_blocks": outcome.reasoning.blocks,
            "redacted_thinking_blocks": outcome.reasoning.redacted_blocks,
            "signatures": outcome.reasoning.signatures,
            "thinking_tokens_reported": outcome.reasoning.tokens_reported,
        },
        "checks": checks,
        "passed": all(checks.values()),
    }


async def execute(
    models: Sequence[str], limit_micro_usd: int, *, probe: bool = False
) -> Path:
    settings = load_settings()
    if settings.database_url is None:
        raise GuardError("AIEL_DATABASE_URL is required")
    providers = {MODEL_REGISTRY.get(k).spec.provider for k in models}
    if Provider.OPENAI in providers and settings.openai_api_key is None:
        raise GuardError("AIEL_OPENAI_API_KEY is required")
    if Provider.ANTHROPIC in providers and settings.anthropic_api_key is None:
        raise GuardError("AIEL_ANTHROPIC_API_KEY is required")
    registry = verification_registry(models)
    database = create_database(settings.database_url)
    prior_project, prior_demo = await prior_daily_usage(database, limit_micro_usd)
    policy = verification_policy(
        settings,
        limit_micro_usd,
        prior_project_micro_usd=prior_project,
        prior_demo_micro_usd=prior_demo,
    )
    connect = float(settings.llm_connect_timeout_seconds)
    adapters: dict[Provider, Any] = {}
    clients: list[Any] = []
    if Provider.OPENAI in providers and settings.openai_api_key is not None:
        openai_client = create_openai_client(
            settings.openai_api_key, connect_timeout_seconds=connect
        )
        clients.append(openai_client)
        adapters[Provider.OPENAI] = OpenAIAdapter(openai_client)
    if Provider.ANTHROPIC in providers and settings.anthropic_api_key is not None:
        anthropic_client = create_anthropic_client(
            settings.anthropic_api_key, connect_timeout_seconds=connect
        )
        clients.append(anthropic_client)
        adapters[Provider.ANTHROPIC] = AnthropicAdapter(anthropic_client)
    executor = ChatExecutor(
        database.session_factory,
        LLMGateway(registry, adapters),
        registry,
        policy,
        max_attempts=1,  # retries disabled: one provider request per run
    )
    results: list[dict[str, Any]] = []
    stopped: str | None = None
    spent = 0
    provider_requests = 0
    today = datetime.now(UTC).date()
    try:
        for key in models:
            if stopped:
                break
            entry = registry.get(key)
            principal = DemoPrincipal(
                session_id=uuid.uuid4(),
                expires_at=datetime.now(UTC) + timedelta(hours=2),
            )
            cap = min(
                policy.demo.max_output_tokens,
                entry.policy.demo_max_output_tokens or 0,
                entry.spec.max_output_tokens,
            )
            for planned in requests_for(entry.spec.provider, probe):
                worst = estimate_attempt(
                    entry, planned.request, cap, today
                ).worst_case_micro_usd
                if spent + worst > limit_micro_usd:
                    stopped = "the next worst case would exceed the approved limit"
                    break
                if provider_requests >= MAX_PROVIDER_REQUESTS:
                    stopped = "provider request limit reached"
                    break
                decision = await executor.route(
                    principal, ManualSelection(key), planned.request
                )
                attempt = await executor.admit(
                    principal, decision, planned.request, run_id=uuid.uuid4()
                )
                provider_requests += 1
                events = [
                    e
                    async for e in executor.execute(principal, attempt, planned.request)
                ]
                finished = events[-1]
                if not isinstance(finished, ExecutionFinished):
                    raise GuardError("execution ended without a result")
                spent += finished.cost.charge_micro_usd
                checks = evaluate(
                    key,
                    planned,
                    events[:-1],
                    finished,
                    policy.demo.first_delta_seconds * 1000,
                )
                record = evidence(key, planned, events[:-1], finished, checks)
                results.append(record)
                code = record["error_code"]
                if code in STOP_ALL_CODES:
                    stopped = f"stop code {code}"
                    break
                if not record["passed"]:
                    break  # stop this model; continue with the next one
    except Exception as error:
        stopped = f"stopped by {type(error).__name__}"
    finally:
        for client in clients:
            await client.close()
        await database.dispose()
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    path = EVIDENCE_DIR / f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}.json"
    payload = {
        "registry_version": MODEL_REGISTRY.version,
        "approved_limit_micro_usd": limit_micro_usd,
        "prior_daily_project_global_micro_usd": prior_project,
        "prior_daily_demo_global_micro_usd": prior_demo,
        "charged_micro_usd": spent,
        "provider_requests": provider_requests,
        "stopped": stopped,
        "results": results,
    }
    path.write_text(json.dumps(payload, indent=2) + "\n")
    os.chmod(path, 0o600)
    return path


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--models", nargs="+", choices=MODELS, default=list(MODELS))
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--approved-limit-usd", type=Decimal)
    parser.add_argument(
        "--sonnet-thinking-probe",
        action="store_true",
        help="run only the single R5 thinking probe on Sonnet 5.5",
    )
    args = parser.parse_args(argv)
    probe = args.sonnet_thinking_probe
    models = (
        [THINKING_PROBE_MODEL] if probe else [k for k in MODELS if k in args.models]
    )
    try:
        rows = plan(models, Settings(), datetime.now(UTC).date(), probe=probe)
    except GuardError as refused:
        print(f"refused: {refused}", file=sys.stderr)
        return 2
    total = sum(row.worst_case_micro_usd for row in rows)
    for row in rows:
        print(
            f"{row.model_key:30} {row.request_id:4} demo-synthetic "
            f"input<={row.estimated_input_tokens:5} output<={row.max_output_tokens:5} "
            f"worst={row.worst_case_micro_usd:7} micro-USD"
        )
    print(
        f"provider_requests<={len(rows)} (max {MAX_PROVIDER_REQUESTS}, retries off) "
        f"worst_case_total={total} micro-USD"
    )
    if not args.execute:
        print("dry run: nothing was sent")
        return 0
    try:
        limit = check_guards(args.approved_limit_usd, total)
        path = asyncio.run(execute(models, limit, probe=probe))
    except GuardError as refused:
        print(f"refused: {refused}", file=sys.stderr)
        return 2
    print(f"evidence: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
