"""Shared, pure model eligibility rules (Block 3.7; ADR-0009 D1, D5, D12).

One definition of "may this model serve this request for this principal kind",
used by the Model Router to filter candidates and by the gateway's grant
revalidation, so the two cannot drift apart. The rules are, in this order:

1. execution enablement (``model_not_enabled``);
2. principal-kind eligibility: the registry's per-kind output cap
   (``model_not_allowed``);
3. private-data approval for private data (``provider_not_approved_for_data``);
4. streaming, and structured output when requested; "unverified" counts as
   absent (``capability_missing``);
5. the output limit: the smallest of the caller's cap, the registry cap and the
   provider maximum;
6. the input limit and 90 % of the context window (``context_exceeded``);
7. an effective price set and the request's worst-case estimate.

Pure: no I/O and no clock; the caller passes the day. Grant-specific checks
(grant types and fields, deadline, single use, reservation amount) stay in
``gateway.revalidate_grant``.
"""

from dataclasses import dataclass
from datetime import date
from typing import Final

from app.infrastructure.llm.accounting import (
    AttemptEstimate,
    estimate_attempt,
    estimate_input_tokens,
)
from app.infrastructure.llm.contracts import (
    DATA_CLASS_FOR_PRINCIPAL,
    DataClass,
    LLMRequest,
    RefusalCode,
    StructuredOutput,
)
from app.infrastructure.llm.registry import (
    CapabilityStatus,
    ModelEntry,
    ModelSpec,
    PrincipalKind,
)

# D5: estimated input plus maximum output must stay within 90% of the window.
CONTEXT_NUMERATOR: Final = 9
CONTEXT_DENOMINATOR: Final = 10


class IneligibleModelError(Exception):
    """The model may not serve the request; ``code`` is a safe refusal code."""

    def __init__(self, code: RefusalCode) -> None:
        super().__init__(code.value)
        self.code = code


def model_refusal(
    entry: ModelEntry,
    principal_kind: PrincipalKind,
    data_class: DataClass,
    structured_output: StructuredOutput | None,
) -> RefusalCode | None:
    """Rules 1-4: the first model-level refusal, or None if the model qualifies.

    ``principal_kind`` and ``data_class`` must be exact enum members; anything
    else raises ``TypeError`` (an untrusted value never falls through).
    """
    if not isinstance(principal_kind, PrincipalKind) or not isinstance(
        data_class, DataClass
    ):
        raise TypeError("principal_kind and data_class must be enum members")
    spec, policy = entry.spec, entry.policy
    if not policy.execution_enabled:
        return RefusalCode.MODEL_NOT_ENABLED
    if policy.max_output_tokens_for(principal_kind) is None:
        return RefusalCode.MODEL_NOT_ALLOWED
    if data_class is DataClass.PRIVATE and not policy.private_data_approved:
        return RefusalCode.PROVIDER_NOT_APPROVED_FOR_DATA
    if spec.capabilities.streaming is not CapabilityStatus.SUPPORTED or (
        structured_output is not None
        and spec.capabilities.structured_output is not CapabilityStatus.SUPPORTED
    ):
        return RefusalCode.CAPABILITY_MISSING
    return None


def model_output_limit(entry: ModelEntry, principal_kind: PrincipalKind) -> int:
    """The registry's output limit for a kind: its cap and the provider maximum.

    Only for a kind the model allows (``model_refusal`` returned None).
    """
    cap = entry.policy.max_output_tokens_for(principal_kind)
    if cap is None:
        raise ValueError("the model does not allow this principal kind")
    return min(cap, entry.spec.max_output_tokens)


def exceeds_context(spec: ModelSpec, input_tokens: int, max_output_tokens: int) -> bool:
    """Rule 6: input above the provider's input limit, or input plus output
    above 90 % of the context window."""
    return input_tokens > spec.max_input_tokens or (
        (input_tokens + max_output_tokens) * CONTEXT_DENOMINATOR
        > spec.context_window_tokens * CONTEXT_NUMERATOR
    )


@dataclass(frozen=True, slots=True)
class EligibilityResult:
    """An eligible model with the request-specific worst-case estimate."""

    entry: ModelEntry
    estimate: AttemptEstimate


def check_eligibility(
    entry: ModelEntry,
    request: LLMRequest,
    principal_kind: PrincipalKind,
    data_class: DataClass,
    output_cap: int,
    day: date,
) -> EligibilityResult:
    """All seven rules for one model; raises ``IneligibleModelError``.

    ``output_cap`` is the caller's (application) output limit for the
    principal kind; the granted output is the smallest of it, the registry cap
    and the provider maximum. ``data_class`` must be the one the principal
    kind implies. The estimate is advisory for ranking: admission recomputes
    the reservation it holds, and the gateway checks it again.
    """
    if (
        isinstance(output_cap, bool)
        or not isinstance(output_cap, int)
        or output_cap < 1
    ):
        raise ValueError("output_cap must be a positive integer")
    if not isinstance(request, LLMRequest):
        raise TypeError("request must be an LLMRequest")
    code = model_refusal(entry, principal_kind, data_class, request.structured_output)
    if data_class is not DATA_CLASS_FOR_PRINCIPAL[principal_kind]:
        raise TypeError("data_class does not match the principal kind")
    if code is not None:
        raise IneligibleModelError(code)
    max_output = min(output_cap, model_output_limit(entry, principal_kind))
    input_tokens = estimate_input_tokens(request, entry.spec.provider)
    if exceeds_context(entry.spec, input_tokens, max_output):
        raise IneligibleModelError(RefusalCode.CONTEXT_EXCEEDED)
    try:
        estimate = estimate_attempt(entry, request, max_output, day)
    except LookupError:
        # No price set effective on ``day``: the model cannot be priced, so it
        # is treated as not enabled (the same code admission uses).
        raise IneligibleModelError(RefusalCode.MODEL_NOT_ENABLED) from None
    return EligibilityResult(entry=entry, estimate=estimate)
