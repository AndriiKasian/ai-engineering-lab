"""Shared eligibility rules (Block 3.7): parity with gateway revalidation.

The router filters candidates with ``check_eligibility``; the gateway revalidates
grants with ``revalidate_grant``. Both use the same rule functions. The parity
test checks that, for a grant built from the same request, both give the same
outcome across a matrix of model, principal and request variants, so a change
to one side cannot silently diverge from the other.
"""

from dataclasses import replace
from itertools import product

import pytest
from pydantic import BaseModel, ConfigDict

from app.infrastructure.llm import (
    MODEL_REGISTRY,
    CapabilityStatus,
    DataClass,
    GatewayRefusalError,
    IneligibleModelError,
    LLMRequest,
    ModelEntry,
    ModelRegistry,
    PrincipalKind,
    RefusalCode,
    StructuredOutput,
    check_eligibility,
    estimate_input_tokens,
    revalidate_grant,
)
from tests.support.llm import (
    LUNA,
    NOW,
    TEST_REGISTRY_VERSION,
    enabled,
    grant,
    request,
)

CAP = {PrincipalKind.PRIVATE: 2048, PrincipalKind.DEMO: 512}
DATA = {PrincipalKind.PRIVATE: DataClass.PRIVATE, PrincipalKind.DEMO: DataClass.DEMO}


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answer: str


ANSWER = StructuredOutput.from_model(Answer)


def _capability(entry: ModelEntry, **status: CapabilityStatus) -> ModelEntry:
    capabilities = replace(entry.spec.capabilities, **status)
    return replace(entry, spec=replace(entry.spec, capabilities=capabilities))


def _small_context(entry: ModelEntry) -> ModelEntry:
    return replace(
        entry,
        spec=replace(
            entry.spec,
            context_window_tokens=8_000,
            max_input_tokens=2_000,
            max_output_tokens=4_096,  # at least every application cap
        ),
        price_sets=tuple(replace(p, long_context=None) for p in entry.price_sets),
    )


def _variants(entry: ModelEntry) -> list[ModelEntry]:
    base = enabled(entry)
    return [
        base,
        replace(base, policy=replace(base.policy, execution_enabled=False)),
        enabled(entry, private_data=False),
        _capability(base, structured_output=CapabilityStatus.UNVERIFIED),
        _capability(base, streaming=CapabilityStatus.UNSUPPORTED),
        _small_context(base),
    ]


REQUESTS = [request(), request(structured=ANSWER), request("x" * 3_000)]
CASES = [
    (variant, kind, req)
    for entry in MODEL_REGISTRY.entries()
    for variant in _variants(entry)
    for kind, req in product(PrincipalKind, REQUESTS)
]


def _eligibility_outcome(
    entry: ModelEntry, req: LLMRequest, kind: PrincipalKind
) -> str:
    try:
        check_eligibility(entry, req, kind, DATA[kind], CAP[kind], NOW.date())
    except IneligibleModelError as ineligible:
        return ineligible.code.value
    return "eligible"


def _gateway_outcome(entry: ModelEntry, req: LLMRequest, kind: PrincipalKind) -> str:
    registry = ModelRegistry(TEST_REGISTRY_VERSION, [entry])
    registry_cap = entry.policy.max_output_tokens_for(kind)
    limit = min(CAP[kind], registry_cap or CAP[kind], entry.spec.max_output_tokens)
    g = grant(
        registry,
        entry.key,
        principal_kind=kind,
        estimated_input_tokens=estimate_input_tokens(req, entry.spec.provider),
        max_output_tokens=limit,
        structured_output_name=req.structured_output.name
        if req.structured_output
        else None,
    )
    try:
        revalidate_grant(g, req, registry, NOW)
    except GatewayRefusalError as refusal:
        return refusal.code.value
    return "eligible"


@pytest.mark.parametrize(("entry", "kind", "req"), CASES)
def test_eligibility_and_gateway_revalidation_agree(
    entry: ModelEntry, kind: PrincipalKind, req: LLMRequest
) -> None:
    assert _eligibility_outcome(entry, req, kind) == _gateway_outcome(entry, req, kind)


def test_the_parity_matrix_covers_every_eligibility_outcome() -> None:
    outcomes = {_eligibility_outcome(entry, req, kind) for entry, kind, req in CASES}
    assert outcomes == {
        "eligible",
        RefusalCode.MODEL_NOT_ENABLED.value,
        RefusalCode.MODEL_NOT_ALLOWED.value,
        RefusalCode.PROVIDER_NOT_APPROVED_FOR_DATA.value,
        RefusalCode.CAPABILITY_MISSING.value,
        RefusalCode.CONTEXT_EXCEEDED.value,
    }


def test_estimate_is_the_request_specific_worst_case_at_the_granted_output() -> None:
    entry = enabled(MODEL_REGISTRY.get(LUNA))
    result = check_eligibility(
        entry, request(), PrincipalKind.DEMO, DataClass.DEMO, 10_000, NOW.date()
    )
    # The smallest of the caller's cap, the registry's demo cap and the provider max.
    assert result.estimate.max_output_tokens == 512
    assert result.estimate.estimated_input_tokens == estimate_input_tokens(
        request(), entry.spec.provider
    )


def test_a_model_without_an_effective_price_set_is_not_enabled() -> None:
    entry = enabled(MODEL_REGISTRY.get(LUNA))
    first_price = entry.price_sets[0].effective_from
    with pytest.raises(IneligibleModelError) as raised:
        check_eligibility(
            entry,
            request(),
            PrincipalKind.DEMO,
            DataClass.DEMO,
            512,
            first_price.replace(year=first_price.year - 1),
        )
    assert raised.value.code is RefusalCode.MODEL_NOT_ENABLED


@pytest.mark.parametrize(
    ("kind", "data_class"),
    [
        ("private", DataClass.PRIVATE),
        (PrincipalKind.DEMO, "demo"),
        (PrincipalKind.DEMO, DataClass.PRIVATE),
        (PrincipalKind.PRIVATE, DataClass.DEMO),
    ],
)
def test_untrusted_principal_values_fail_closed(
    kind: object, data_class: object
) -> None:
    entry = enabled(MODEL_REGISTRY.get(LUNA))
    with pytest.raises(TypeError):
        check_eligibility(
            entry,
            request(),
            kind,  # type: ignore[arg-type]
            data_class,  # type: ignore[arg-type]
            512,
            NOW.date(),
        )
