"""Token and cost accounting for one provider attempt (Block 3.5; ADR-0009 D2-D7).

Provider-independent: everything works on the normalized ``TokenUsage`` and the
registry's dated price sets. Three amounts stay apart (D2-D5):

- the **worst-case estimate** (``estimate_attempt``), which a Block 3.6
  reservation holds before the call;
- the **calculated cost** (``price_usage``), from token counts the provider
  reported;
- the **charge** of an ``AttemptCostRecord``: the amount the D7 rules settle,
  which equals the calculated cost only when final usage was reported and
  priced without uncertainty.

Money: every category's exact ``Decimal`` amount is summed exactly and the sum
is rounded up **once** per attempt, to a whole micro-USD. Reasoning or thinking
tokens are inside ``output_tokens`` for both providers and are never priced a
second time.

Nothing here reserves, settles, retries, routes or persists; this module makes
no provider call and imports nothing from ``app.modules``.
"""

import enum
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Final
from uuid import UUID

from app.infrastructure.llm.contracts import (
    AttemptOutcome,
    ExecutionEvidence,
    ExecutionGrant,
    LLMRequest,
    OutcomeStatus,
    ProviderErrorCode,
    TokenUsage,
    UsageBasis,
    UsageFlag,
)
from app.infrastructure.llm.registry import (
    FRAMING_ALLOWANCES,
    ModelEntry,
    ModelRegistry,
    PriceSet,
    Provider,
    exact_cost_micro_usd,
    exact_sum,
    round_up_micro_usd,
    worst_case_cost_micro_usd,
)

# --- input estimation ------------------------------------------------------


def estimate_input_tokens(request: LLMRequest, provider: Provider) -> int:
    """Conservative input-token estimate of a request (ADR-0009 D5).

    The UTF-8 byte length of everything the model reads, plus the provider's
    framing allowances: one per message (the instructions count as one, even
    when empty) and one per request. A heuristic, not a guaranteed upper bound;
    reported input above it is flagged ``estimate_exceeded``.
    """
    allowance = FRAMING_ALLOWANCES[provider]
    messages = len(request.messages) + 1
    return (
        request.serialized_size_bytes()
        + allowance.per_request_tokens
        + messages * allowance.per_message_tokens
    )


@dataclass(frozen=True, slots=True)
class AttemptEstimate:
    """The worst-case cost of one attempt, before the call (D2, D5).

    ``worst_case_micro_usd`` prices ``estimated_input_tokens`` at the uncached
    input rate and ``max_output_tokens`` at the output rate of the tier the
    estimate selects, rounded up once. It is exactly the bound the gateway
    checks against a grant's reservation.
    """

    model_key: str
    pricing_version: str
    estimated_input_tokens: int
    max_output_tokens: int
    worst_case_micro_usd: int


def estimate_attempt(
    entry: ModelEntry, request: LLMRequest, max_output_tokens: int, day: date
) -> AttemptEstimate:
    """Worst-case estimate for ``request`` on ``entry``, priced as of ``day``.

    ``max_output_tokens`` is the output limit the caller will grant; choosing it
    (application cap, provider maximum) and refusing a request belong to
    admission (Block 3.6), as does the context check the gateway repeats.
    """
    price_set = entry.price_set_on(day)
    estimated = estimate_input_tokens(request, entry.spec.provider)
    return AttemptEstimate(
        model_key=entry.key,
        pricing_version=price_set.pricing_version,
        estimated_input_tokens=estimated,
        max_output_tokens=max_output_tokens,
        worst_case_micro_usd=worst_case_cost_micro_usd(
            price_set, estimated, max_output_tokens
        ),
    )


# --- pricing reported usage ------------------------------------------------


class CostCategory(enum.StrEnum):
    """Priced categories; they match ``TokenUsage`` and ``PriceTier``."""

    INPUT = "input"
    CACHED_INPUT = "cached_input"
    CACHE_WRITE = "cache_write"
    CACHE_WRITE_EXTENDED = "cache_write_extended"
    OUTPUT = "output"


@dataclass(frozen=True, slots=True)
class CostLine:
    """One category: its tokens, the rate applied and the exact amount.

    ``conservative_rate`` is true when the tier's most expensive input rate was
    applied instead of the category's documented rate (cache usage reported
    while application caching is disabled; ADR-0009 D2).
    """

    category: CostCategory
    tokens: int
    usd_per_million_tokens: Decimal
    exact_micro_usd: Decimal
    conservative_rate: bool = False


@dataclass(frozen=True, slots=True)
class UsageCost:
    """The calculated cost of a ``TokenUsage`` under one price set."""

    pricing_version: str
    long_context: bool
    lines: tuple[CostLine, ...]
    exact_micro_usd: Decimal
    micro_usd: int


def price_usage(price_set: PriceSet, usage: TokenUsage) -> UsageCost:
    """Price reported usage: exact category amounts, summed, rounded up once.

    - **Tier:** chosen from the total input (all four input categories). For
      OpenAI that is the reported ``input_tokens`` (cached reads and writes are
      subsets of it); for Anthropic the sum of its three input fields.
    - **Categories:** uncached input, cached input, short-lived and extended
      cache writes, and output, each at its own rate. Reasoning is inside
      ``output_tokens``; ``reasoning_tokens`` is never priced.
    - **Cache usage while caching is disabled** (flagged by the adapters) is
      priced at the tier's most expensive input rate, never dropped.
    """
    rates = price_set.tier_for(usage.total_input_tokens)
    long_context = rates is not price_set.standard
    read_anomalous = UsageFlag.CACHE_READ_WHILE_DISABLED in usage.flags
    write_anomalous = UsageFlag.CACHE_WRITE_WHILE_DISABLED in usage.flags
    categories = (
        (CostCategory.INPUT, usage.input_tokens, rates.input, False),
        (
            CostCategory.CACHED_INPUT,
            usage.cached_input_tokens,
            rates.cached_input,
            read_anomalous,
        ),
        (
            CostCategory.CACHE_WRITE,
            usage.cache_write_tokens,
            rates.cache_write,
            write_anomalous,
        ),
        (
            CostCategory.CACHE_WRITE_EXTENDED,
            usage.cache_write_extended_tokens,
            rates.cache_write_extended,
            write_anomalous,
        ),
        (CostCategory.OUTPUT, usage.output_tokens, rates.output, False),
    )
    lines = []
    for category, tokens, documented_rate, anomalous in categories:
        conservative = anomalous and rates.max_input_rate > documented_rate
        rate = rates.max_input_rate if conservative else documented_rate
        lines.append(
            CostLine(
                category=category,
                tokens=tokens,
                usd_per_million_tokens=rate,
                exact_micro_usd=exact_cost_micro_usd(tokens, rate),
                conservative_rate=conservative,
            )
        )
    exact = exact_sum(line.exact_micro_usd for line in lines)
    return UsageCost(
        pricing_version=price_set.pricing_version,
        long_context=long_context,
        lines=tuple(lines),
        exact_micro_usd=exact,
        micro_usd=round_up_micro_usd(exact),
    )


# --- attempt cost record ---------------------------------------------------


class CostBasis(enum.StrEnum):
    """Where an attempt's charge comes from (ADR-0009 D7).

    ``PROVIDER_REPORTED``: the calculated cost of final, unflagged-for-pricing
    usage. ``ESTIMATED_UNCONFIRMED``: usage is partial, missing or cannot be
    priced with confidence, so the charge is the reserved amount, or the
    observed cost if that is higher; it is never lowered by partial usage.
    ``NOT_EXECUTED``: transport evidence that no request bytes were sent (D8);
    the only basis with a zero charge.
    """

    PROVIDER_REPORTED = "provider_reported"
    ESTIMATED_UNCONFIRMED = "estimated_unconfirmed"
    NOT_EXECUTED = "not_executed"


class AccountingFlag(enum.StrEnum):
    """Findings of cost accounting; the usage flags are kept separately."""

    # Reported (or observed) total input exceeds the grant's estimate (D5).
    ESTIMATE_EXCEEDED = "estimate_exceeded"
    # The charge exceeds the reservation; it is charged in full (D7).
    COST_EXCEEDED_RESERVATION = "cost_exceeded_reservation"
    # Final usage carries a flag that makes the calculated cost unreliable.
    PRICING_UNCERTAIN = "pricing_uncertain"
    # ``not_sent`` evidence together with usage: neither is trusted, so the
    # attempt is neither confirmed at its calculated cost nor not executed.
    CONTRADICTORY_EVIDENCE = "contradictory_evidence"


# Usage flags whose presence means the calculated cost may understate the
# provider's charge: counts that do not add up, fields that are not priced
# because their meaning is unknown, or service terms other than the standard
# terms the registry prices. Cache anomalies are not listed: they are priced
# conservatively instead.
PRICING_UNCERTAIN_FLAGS: Final = frozenset(
    {
        UsageFlag.INCONSISTENT_TOTALS,
        UsageFlag.UNKNOWN_FIELDS,
        UsageFlag.UNEXPECTED_SERVICE_TERMS,
    }
)


@dataclass(frozen=True, slots=True)
class AttemptCostRecord:
    """Token and cost accounting of one attempt; no prompt or response content.

    Carries the attribution (model, registry and pricing versions), the
    estimate and reservation the attempt was granted, the usage with its basis
    and flags, the calculated cost of whatever usage was seen, and the charge
    with its basis. Persisting it, settling the reservation and recording the
    routing decision belong to Blocks 3.6-3.8.
    """

    attempt_id: UUID
    reservation_id: UUID
    model_key: str
    provider: Provider
    model_id: str
    registry_version: str
    pricing_version: str
    estimated_input_tokens: int
    max_output_tokens: int
    reserved_micro_usd: int
    status: OutcomeStatus
    execution: ExecutionEvidence
    error_code: ProviderErrorCode | None
    usage_basis: UsageBasis
    usage: TokenUsage | None
    usage_cost: UsageCost | None
    cost_basis: CostBasis
    charge_micro_usd: int
    flags: frozenset[AccountingFlag]
    provider_request_id: str | None
    latency_ms: int | None
    first_delta_ms: int | None

    @property
    def usage_flags(self) -> frozenset[UsageFlag]:
        return self.usage.flags if self.usage is not None else frozenset()

    @property
    def calculated_micro_usd(self) -> int | None:
        """Cost calculated from final provider-reported usage, else None."""
        if self.usage_basis is UsageBasis.PROVIDER_REPORTED and self.usage_cost:
            return self.usage_cost.micro_usd
        return None


def account_attempt(
    registry: ModelRegistry, grant: ExecutionGrant, outcome: AttemptOutcome
) -> AttemptCostRecord:
    """Account one finished attempt under its grant's pricing version.

    Unknown consumption is never zero: only ``NOT_SENT`` evidence without any
    usage gives a zero charge. Partial usage is priced and kept but never
    lowers the charge below the reservation, and it is never treated as final.
    """
    entry = registry.get(grant.model_key)
    price_set = entry.price_set_version(grant.pricing_version)
    usage = outcome.usage
    usage_cost = price_usage(price_set, usage) if usage is not None else None
    flags: set[AccountingFlag] = set()

    final = outcome.usage_basis is UsageBasis.PROVIDER_REPORTED and usage is not None
    if final and usage is not None and usage.flags & PRICING_UNCERTAIN_FLAGS:
        flags.add(AccountingFlag.PRICING_UNCERTAIN)
    if usage is not None and outcome.execution is ExecutionEvidence.NOT_SENT:
        flags.add(AccountingFlag.CONTRADICTORY_EVIDENCE)

    if (
        usage is None
        and outcome.usage_basis is UsageBasis.MISSING
        and outcome.execution is ExecutionEvidence.NOT_SENT
    ):
        basis, charge = CostBasis.NOT_EXECUTED, 0
    elif final and usage_cost is not None and not flags:
        basis, charge = CostBasis.PROVIDER_REPORTED, usage_cost.micro_usd
    else:
        observed = usage_cost.micro_usd if usage_cost is not None else 0
        basis = CostBasis.ESTIMATED_UNCONFIRMED
        charge = max(grant.reserved_micro_usd, observed)

    if usage is not None and usage.total_input_tokens > grant.estimated_input_tokens:
        flags.add(AccountingFlag.ESTIMATE_EXCEEDED)
    if charge > grant.reserved_micro_usd:
        flags.add(AccountingFlag.COST_EXCEEDED_RESERVATION)

    return AttemptCostRecord(
        attempt_id=grant.attempt_id,
        reservation_id=grant.reservation_id,
        model_key=grant.model_key,
        provider=grant.provider,
        model_id=grant.model_id,
        registry_version=grant.registry_version,
        pricing_version=price_set.pricing_version,
        estimated_input_tokens=grant.estimated_input_tokens,
        max_output_tokens=grant.max_output_tokens,
        reserved_micro_usd=grant.reserved_micro_usd,
        status=outcome.status,
        execution=outcome.execution,
        error_code=outcome.error_code,
        usage_basis=outcome.usage_basis,
        usage=usage,
        usage_cost=usage_cost,
        cost_basis=basis,
        charge_micro_usd=charge,
        flags=frozenset(flags),
        provider_request_id=outcome.provider_request_id,
        latency_ms=outcome.latency_ms,
        first_delta_ms=outcome.first_delta_ms,
    )
