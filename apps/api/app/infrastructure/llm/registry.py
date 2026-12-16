"""Typed, static Model Registry (Block 3.2; ADR-0009 D2-D5, ADR-0006).

The registry describes models; it makes no provider call and no selection,
routing, admission or budget decision. Each entry keeps three parts apart:

- ``ModelSpec``: provider facts read from official documentation (identifiers,
  limits, capabilities, reasoning or thinking controls), dated with their sources;
- ``PriceSet``: dated, versioned prices in USD per million tokens, as ``Decimal``;
- ``ModelPolicy``: the application's own decisions for the model (execution and
  private-data gates, principal kinds, output caps, reasoning setting).

Routing policies, execution grants and reservations belong to other blocks
(3.3-3.7) and are not represented here. The cost formulas over reported usage
are in ``accounting`` (Block 3.5); they price with the exact-amount helpers
below, so every amount in the package is computed and rounded the same way.

Money: one USD per million tokens equals one micro-USD per token, so a token
count times a rate is an amount in micro-USD. ``cost_micro_usd`` computes it
with ``Decimal`` and rounds up to a whole micro-USD (ADR-0009 D2-D5); binary
floating point is never used for prices or amounts. It prices one token
category only: a request cost must not be the sum of independently rounded
categories (see ``cost_micro_usd``). An attempt's cost is the exact sum of its
categories (``exact_cost_micro_usd``, ``exact_sum``), rounded up once
(``round_up_micro_usd``); see ``accounting``.

The registry validates every entry when it is built and raises
``RegistryValidationError`` on the first violation (fail fast).
"""

import enum
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_CEILING, Context, Decimal, Inexact, Rounded
from types import MappingProxyType
from typing import Final

# Exact arithmetic for amounts: a result that would need rounding inside the
# context (rather than in the explicit ceiling step) raises instead.
_MONEY_CONTEXT: Final = Context(prec=40, traps=[Inexact, Rounded])
# A rate has at most this many decimal places (USD per million tokens).
RATE_MAX_DECIMAL_PLACES: Final = 6


class RegistryValidationError(ValueError):
    """The catalog violates a registry rule; raised when the registry is built."""


class UnknownModelError(LookupError):
    """No registry entry has the requested model key.

    The message never repeats the key, which may come from a request; the
    caller decides how to report it.
    """

    def __init__(self, key: str) -> None:
        super().__init__("unknown model key")
        self.key = key


class Provider(enum.StrEnum):
    OPENAI = "openai"
    ANTHROPIC = "anthropic"


class CapabilityStatus(enum.StrEnum):
    """Evidence status of a provider capability.

    ``SUPPORTED`` and ``UNSUPPORTED`` are stated by dated official documentation.
    ``UNVERIFIED`` means no such statement was found; it counts as absent
    (ADR-0009, model catalog enablement). None of them means the capability was
    exercised against the provider: inference is verified in Block 3.6.
    """

    SUPPORTED = "supported"
    UNSUPPORTED = "unsupported"
    UNVERIFIED = "unverified"


class PrincipalKind(enum.StrEnum):
    """Principal kinds a model may serve; mapped from Identity by the use case."""

    PRIVATE = "private"
    DEMO = "demo"


class ReasoningControl(enum.StrEnum):
    """How a provider exposes reasoning or thinking."""

    OPENAI_REASONING_EFFORT = "openai_reasoning_effort"  # reasoning.effort
    ANTHROPIC_THINKING = "anthropic_thinking"  # thinking.type + output_config.effort


class ThinkingMode(enum.StrEnum):
    """Anthropic ``thinking.type`` values the application may send."""

    ADAPTIVE = "adaptive"
    DISABLED = "disabled"


@dataclass(frozen=True, slots=True)
class Capabilities:
    streaming: CapabilityStatus
    structured_output: CapabilityStatus
    # Recorded for completeness; chat never executes model-requested tools (D18).
    tool_calling: CapabilityStatus


@dataclass(frozen=True, slots=True)
class ReasoningSpec:
    """Provider facts about the model's reasoning or thinking controls."""

    control: ReasoningControl
    # Effort values the provider documents for this model, lowest first.
    supported_efforts: tuple[str, ...]
    # The provider's default effort, or None when it is not documented.
    default_effort: str | None
    # Whether reasoning or thinking can be turned off (OpenAI effort ``none``,
    # Anthropic ``thinking.type = disabled``).
    can_disable: CapabilityStatus
    # Efforts at which turning thinking off is rejected by the provider.
    disable_rejected_at_efforts: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ModelSpec:
    """Provider facts for one model, as documented on ``verified_on``."""

    provider: Provider
    provider_model_id: str
    context_window_tokens: int
    max_input_tokens: int
    max_output_tokens: int
    capabilities: Capabilities
    reasoning: ReasoningSpec
    verified_on: date
    sources: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class PriceTier:
    """Rates in USD per million tokens for one tier.

    ``cached_input`` is OpenAI cached input or Anthropic cache read.
    ``cache_write`` is the shorter cache lifetime (OpenAI 30 minutes, Anthropic
    5 minutes); ``cache_write_extended`` the longer one (OpenAI 12 hours,
    Anthropic 1 hour). Caching is disabled by the application (D19); the rates
    are kept so that reported cache usage is still priced, never dropped.
    """

    input: Decimal
    cached_input: Decimal
    cache_write: Decimal
    cache_write_extended: Decimal
    output: Decimal

    @property
    def max_input_rate(self) -> Decimal:
        """The most expensive input-category rate of this tier (ADR-0009 D2).

        Cache usage reported while application caching is disabled is priced at
        this rate rather than at its documented, cheaper category rate.
        """
        return max(
            self.input, self.cached_input, self.cache_write, self.cache_write_extended
        )


@dataclass(frozen=True, slots=True)
class LongContextTier:
    """Rates that apply to the whole request above a prompt-size threshold.

    OpenAI: more than 272,000 input tokens. Anthropic Haiku 5.5: a prompt of
    more than 100,000 tokens, counting cache reads and writes. For both
    providers the compared total is the sum of all four input categories of
    the normalized usage (``accounting``).
    """

    threshold_tokens: int
    rates: PriceTier


@dataclass(frozen=True, slots=True)
class PriceSet:
    """Standard-tier prices valid from ``effective_from``."""

    pricing_version: str
    effective_from: date
    verified_on: date
    sources: tuple[str, ...]
    standard: PriceTier
    long_context: LongContextTier | None = None

    def tier_for(self, prompt_tokens: int) -> PriceTier:
        """The tier whose rates apply to a request with this prompt size."""
        if prompt_tokens < 0:
            raise ValueError("prompt_tokens must not be negative")
        if self.long_context and prompt_tokens > self.long_context.threshold_tokens:
            return self.long_context.rates
        return self.standard


@dataclass(frozen=True, slots=True)
class ReasoningSetting:
    """The reasoning or thinking configuration the application sends.

    ``effort`` None means the parameter is not sent (provider default).
    ``thinking`` is used only with the Anthropic thinking control.
    """

    effort: str | None
    thinking: ThinkingMode | None = None


@dataclass(frozen=True, slots=True)
class ModelPolicy:
    """Application decisions for one model, separate from provider facts."""

    # False until controlled inference verification (Block 3.6) is recorded.
    execution_enabled: bool
    # False until the developer approves the provider's data handling (T18).
    private_data_approved: bool
    # Application output caps (D11). None: the principal kind may not use the
    # model. The provider's own maximum also applies; the smaller one wins.
    private_max_output_tokens: int | None
    demo_max_output_tokens: int | None
    reasoning: ReasoningSetting
    # Date of the recorded controlled inference verification, if any.
    inference_verified_on: date | None = None

    @property
    def principal_kinds(self) -> frozenset[PrincipalKind]:
        kinds = set()
        if self.private_max_output_tokens is not None:
            kinds.add(PrincipalKind.PRIVATE)
        if self.demo_max_output_tokens is not None:
            kinds.add(PrincipalKind.DEMO)
        return frozenset(kinds)

    def max_output_tokens_for(self, kind: PrincipalKind) -> int | None:
        """The application output cap for a principal kind, or None if not allowed.

        Only ``PrincipalKind`` members are accepted. A plain string (even
        ``"private"``, which compares equal to the member) or any other value
        raises ``TypeError``, so an untrusted value can never fall through to
        another kind's permissions.
        """
        if not isinstance(kind, PrincipalKind):
            raise TypeError("kind must be a PrincipalKind")
        if kind is PrincipalKind.PRIVATE:
            return self.private_max_output_tokens
        if kind is PrincipalKind.DEMO:
            return self.demo_max_output_tokens
        raise TypeError("unsupported principal kind")  # pragma: no cover


@dataclass(frozen=True, slots=True)
class DataHandling:
    """Provider data-handling classification as configured and documented."""

    # Standard retention of inputs and outputs (abuse monitoring), at most.
    retention_up_to_days: int
    zero_data_retention: bool
    trains_on_api_data: bool
    # Where inference may run ("global": not restricted to a region).
    inference_geography: str
    verified_on: date


@dataclass(frozen=True, slots=True)
class ModelEntry:
    """One catalog model: ``key`` is ``"<provider>:<provider model ID>"``."""

    key: str
    spec: ModelSpec
    price_sets: tuple[PriceSet, ...]
    data_handling: DataHandling
    policy: ModelPolicy

    def price_set_on(self, day: date) -> PriceSet:
        """The price set effective on ``day`` (the latest one not after it)."""
        effective = [p for p in self.price_sets if p.effective_from <= day]
        if not effective:
            raise LookupError("no price set is effective on the requested date")
        return effective[-1]

    def price_set_version(self, pricing_version: str) -> PriceSet:
        """The price set with exactly this ``pricing_version``.

        Reported usage is priced with the version recorded on the attempt's
        grant, never with the set effective when the cost is calculated.
        """
        for price_set in self.price_sets:
            if price_set.pricing_version == pricing_version:
                return price_set
        raise LookupError("unknown pricing version")


@dataclass(frozen=True, slots=True)
class FramingAllowance:
    """Token allowances added to the byte estimate of a request (ADR-0009 D5).

    ``per_message_tokens`` is added for every message, counting the
    instructions as one; ``per_request_tokens`` once per request. Neither
    provider documents the framing of the current models, so both values are
    conservative heuristics, checked against reported input from Block 3.6
    (``estimate_exceeded``).
    """

    per_request_tokens: int
    per_message_tokens: int


# Initial values (Block 3.5). Per message: role and message delimiters, which
# take a few tokens per message in the formats the providers have published
# for earlier models; 8 leaves at least double that. Per request: reply
# priming plus provider-side preambles that are not documented for these APIs
# (structured-output format, reasoning or thinking configuration); 512 tokens
# is a heuristic allowance, not a documented size. Each costs well below one
# US cent per attempt at the catalog's highest input rate.
FRAMING_ALLOWANCES: Final[Mapping[Provider, FramingAllowance]] = MappingProxyType(
    {
        Provider.OPENAI: FramingAllowance(per_request_tokens=512, per_message_tokens=8),
        Provider.ANTHROPIC: FramingAllowance(
            per_request_tokens=512, per_message_tokens=8
        ),
    }
)


def model_key(provider: Provider, provider_model_id: str) -> str:
    return f"{provider.value}:{provider_model_id}"


def cost_micro_usd(tokens: int, usd_per_million_tokens: Decimal) -> int:
    """Cost of ``tokens`` of one token category at one rate, in whole micro-USD.

    Semantics:

    - One USD per million tokens is one micro-USD per token, so the product is
      already in micro-USD. The multiplication is exact: any rounding inside the
      ``Decimal`` context raises instead of losing precision.
    - The exact product is rounded once, up (``ROUND_CEILING``), to a whole
      micro-USD. The result therefore exceeds the exact cost by less than one
      micro-USD and is never below it.

    Scope: this is not a request cost. Summing the rounded results of several
    categories (input, cached input, cache writes, output) can exceed the
    rounded exact request cost by up to one micro-USD per extra category. Block
    3.5 computes a request cost as the exact ``Decimal`` sum over all categories,
    rounded up once per attempt; conservative budget reservations (Block 3.6)
    are a separate, worst-case amount.
    """
    return round_up_micro_usd(exact_cost_micro_usd(tokens, usd_per_million_tokens))


def exact_cost_micro_usd(tokens: int, usd_per_million_tokens: Decimal) -> Decimal:
    """Exact cost of ``tokens`` at one rate, in micro-USD, without rounding.

    Any rounding inside the ``Decimal`` context raises instead of losing
    precision. Combine with ``exact_sum`` and round once with
    ``round_up_micro_usd``.
    """
    if isinstance(tokens, bool) or not isinstance(tokens, int) or tokens < 0:
        raise ValueError("tokens must be a non-negative integer")
    _check_rate(usd_per_million_tokens, "rate")
    return _MONEY_CONTEXT.multiply(Decimal(tokens), usd_per_million_tokens)


def exact_sum(amounts: Iterable[Decimal]) -> Decimal:
    """Exact sum of exact amounts; rounding inside the context raises."""
    total = Decimal(0)
    for amount in amounts:
        total = _MONEY_CONTEXT.add(total, amount)
    return total


def round_up_micro_usd(amount: Decimal) -> int:
    """Round an exact, non-negative amount up to a whole micro-USD (once)."""
    if not isinstance(amount, Decimal) or not amount.is_finite() or amount < 0:
        raise ValueError("amount must be a finite, non-negative Decimal")
    return int(amount.to_integral_value(rounding=ROUND_CEILING))


def worst_case_cost_micro_usd(
    price_set: PriceSet, input_tokens: int, max_output_tokens: int
) -> int:
    """Worst-case cost of one attempt, in whole micro-USD (ADR-0009 D2, D5).

    ``input_tokens`` (the admission estimate) at the uncached input rate plus
    ``max_output_tokens`` at the output rate, both from the tier selected by
    ``input_tokens``. The exact ``Decimal`` sum is rounded up once. Application
    prompt caching is disabled (D19), so no cache-write rate applies; a cache
    field reported anyway is flagged in the normalized usage. This is the bound
    the gateway checks against a grant's reservation; it is not a calculated
    cost from reported usage (``accounting.price_usage``).
    """
    for name, value in (
        ("input_tokens", input_tokens),
        ("max_output_tokens", max_output_tokens),
    ):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"{name} must be a non-negative integer")
    rates = price_set.tier_for(input_tokens)
    return round_up_micro_usd(
        exact_sum(
            (
                exact_cost_micro_usd(input_tokens, rates.input),
                exact_cost_micro_usd(max_output_tokens, rates.output),
            )
        )
    )


class ModelRegistry:
    """Immutable, validated lookup of catalog entries by model key."""

    def __init__(self, version: str, entries: Iterable[ModelEntry]) -> None:
        entries = tuple(entries)
        if not version:
            raise RegistryValidationError("registry version must not be empty")
        if not entries:
            raise RegistryValidationError("registry must contain at least one model")
        by_key: dict[str, ModelEntry] = {}
        for entry in entries:
            _validate_entry(entry)
            if entry.key in by_key:
                raise RegistryValidationError(f"{entry.key}: duplicate model key")
            by_key[entry.key] = entry
        self._version = version
        self._entries = entries
        # Read-only view: the lookup table cannot be changed through the registry.
        self._by_key: Mapping[str, ModelEntry] = MappingProxyType(by_key)

    @property
    def version(self) -> str:
        return self._version

    def get(self, key: str) -> ModelEntry:
        """The entry for ``key``; raises ``UnknownModelError`` if there is none."""
        try:
            return self._by_key[key]
        except KeyError:
            raise UnknownModelError(key) from None

    def entries(self) -> tuple[ModelEntry, ...]:
        """All entries in catalog order."""
        return self._entries


# --- validation ---------------------------------------------------------------


def _fail(entry: ModelEntry, message: str) -> RegistryValidationError:
    return RegistryValidationError(f"{entry.key}: {message}")


def _check_rate(rate: object, name: str) -> None:
    if not isinstance(rate, Decimal):
        raise RegistryValidationError(f"{name} must be a Decimal")
    if not rate.is_finite() or rate < 0:
        raise RegistryValidationError(f"{name} must be finite and non-negative")
    exponent = rate.as_tuple().exponent
    if isinstance(exponent, int) and exponent < -RATE_MAX_DECIMAL_PLACES:
        raise RegistryValidationError(
            f"{name} has more than {RATE_MAX_DECIMAL_PLACES} decimal places"
        )


_RATE_FIELDS: Final = (
    "input",
    "cached_input",
    "cache_write",
    "cache_write_extended",
    "output",
)


def _validate_tier(entry: ModelEntry, tier: PriceTier, label: str) -> None:
    for field in _RATE_FIELDS:
        _check_rate(getattr(tier, field), f"{entry.key}: {label}.{field}")


def _validate_entry(entry: ModelEntry) -> None:
    spec, policy = entry.spec, entry.policy
    if entry.key != model_key(spec.provider, spec.provider_model_id):
        raise _fail(entry, "key must be '<provider>:<provider model ID>'")

    # Limits.
    if not 0 < spec.max_input_tokens <= spec.context_window_tokens:
        raise _fail(entry, "max input must be positive and within the context")
    if not 0 < spec.max_output_tokens <= spec.context_window_tokens:
        raise _fail(entry, "max output must be positive and within the context")
    if not spec.sources:
        raise _fail(entry, "provider facts need at least one source")

    # Reasoning facts.
    reasoning = spec.reasoning
    if len(set(reasoning.supported_efforts)) != len(reasoning.supported_efforts):
        raise _fail(entry, "duplicate effort values")
    if (
        reasoning.default_effort is not None
        and reasoning.default_effort not in reasoning.supported_efforts
    ):
        raise _fail(entry, "default effort is not a supported effort")
    if not set(reasoning.disable_rejected_at_efforts) <= set(
        reasoning.supported_efforts
    ):
        raise _fail(entry, "disable-rejected efforts must be supported efforts")
    expected_control = {
        Provider.OPENAI: ReasoningControl.OPENAI_REASONING_EFFORT,
        Provider.ANTHROPIC: ReasoningControl.ANTHROPIC_THINKING,
    }[spec.provider]
    if reasoning.control is not expected_control:
        raise _fail(entry, "reasoning control does not match the provider")
    if reasoning.control is ReasoningControl.OPENAI_REASONING_EFFORT:
        # Effort ``none`` is how OpenAI turns reasoning off.
        documented_none = "none" in reasoning.supported_efforts
        if documented_none != (reasoning.can_disable is CapabilityStatus.SUPPORTED):
            raise _fail(entry, "effort 'none' and can_disable disagree")

    # Prices.
    if not entry.price_sets:
        raise _fail(entry, "at least one price set is required")
    versions = [p.pricing_version for p in entry.price_sets]
    if len(set(versions)) != len(versions):
        raise _fail(entry, "duplicate pricing versions")
    starts = [p.effective_from for p in entry.price_sets]
    if starts != sorted(starts) or len(set(starts)) != len(starts):
        raise _fail(entry, "price sets must have strictly increasing effective dates")
    for price_set in entry.price_sets:
        if not price_set.sources:
            raise _fail(entry, f"{price_set.pricing_version}: no source")
        _validate_tier(entry, price_set.standard, "standard")
        long_context = price_set.long_context
        if long_context is not None:
            if not 0 < long_context.threshold_tokens < spec.context_window_tokens:
                raise _fail(entry, "long-context threshold must be within the context")
            _validate_tier(entry, long_context.rates, "long_context")
            for field in _RATE_FIELDS:
                if getattr(long_context.rates, field) < getattr(
                    price_set.standard, field
                ):
                    raise _fail(entry, f"long-context {field} is below standard")

    # Application policy.
    if policy.execution_enabled and policy.inference_verified_on is None:
        raise _fail(entry, "execution requires a recorded inference verification")
    if not policy.principal_kinds:
        raise _fail(entry, "at least one principal kind must be allowed")
    for cap in (policy.private_max_output_tokens, policy.demo_max_output_tokens):
        if cap is not None and not 0 < cap <= spec.max_output_tokens:
            raise _fail(
                entry, "output cap must be positive and within the provider max"
            )
    setting = policy.reasoning
    if setting.effort is not None and setting.effort not in reasoning.supported_efforts:
        raise _fail(entry, "reasoning setting uses an unsupported effort")
    if reasoning.control is ReasoningControl.OPENAI_REASONING_EFFORT:
        if setting.thinking is not None:
            raise _fail(entry, "OpenAI models take no thinking mode")
    else:
        if setting.thinking is None:
            raise _fail(entry, "Anthropic models need an explicit thinking mode")
        if setting.thinking is ThinkingMode.DISABLED:
            if reasoning.can_disable is not CapabilityStatus.SUPPORTED:
                raise _fail(entry, "thinking cannot be disabled for this model")
            if setting.effort in reasoning.disable_rejected_at_efforts:
                raise _fail(entry, "thinking cannot be disabled at this effort")
