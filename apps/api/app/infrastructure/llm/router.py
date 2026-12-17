"""Model Router: manual selection and deterministic automatic routing (Block 3.7).

ADR-0006 and ADR-0009 D12-D13. The registry describes models; the router
decides which registered model a call uses, or refuses; the application
authorizes, reserves and issues the execution grant; the gateway revalidates the
grant and executes.

The router is pure: no I/O, no provider call, no clock (the caller passes
``now``) and no database. A ``RoutingDecision`` is a recorded choice, not an
authorization: it does not authorize spending, and admission independently
re-checks every constraint and recomputes the reservation it holds.

Selection:

- **Manual:** the requested model is returned if it is eligible, otherwise the
  specific refusal. Another model is never substituted.
- **Automatic:** only a policy the principal kind may use
  (``RoutingPolicyTable``). Eligible candidates are ranked by their
  request-specific worst-case estimate, cheapest first, then by catalog order
  (the explicit, versioned tie-breaker).

  - ``rule.cost_first``: the cheapest eligible model.
  - ``rule.balanced``: the kind's preferred model if eligible, else the cheapest
    eligible model. The preference is a provisional heuristic, not evidence of
    quality.
  - ``budget.aware``: the ``rule.balanced`` choice if its worst case fits the
    caller's remaining-budget snapshot, else the cheapest eligible model that
    fits, else ``budget_insufficient``. The snapshot is advisory: the atomic
    reservation stays authoritative, and a failed reservation is never
    re-routed.
"""

import enum
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from types import MappingProxyType

from app.infrastructure.llm.contracts import (
    DATA_CLASS_FOR_PRINCIPAL,
    DataClass,
    LLMRequest,
)
from app.infrastructure.llm.eligibility import (
    EligibilityResult,
    IneligibleModelError,
    check_eligibility,
)
from app.infrastructure.llm.registry import (
    ModelRegistry,
    PrincipalKind,
    UnknownModelError,
)


class SelectionMode(enum.StrEnum):
    MANUAL = "manual"
    AUTOMATIC = "automatic"


class RoutingPolicy(enum.StrEnum):
    """Named automatic routing policies (ADR-0009 D12)."""

    COST_FIRST = "rule.cost_first"
    BALANCED = "rule.balanced"
    BUDGET_AWARE = "budget.aware"


class RoutingReason(enum.StrEnum):
    """Why a model was chosen; a safe, policy-level code."""

    MANUAL_SELECTION = "manual_selection"
    CHEAPEST_ELIGIBLE = "cheapest_eligible"
    PREFERRED_ELIGIBLE = "preferred_eligible"
    PREFERRED_INELIGIBLE_CHEAPEST = "preferred_ineligible_cheapest"
    BUDGET_FIT_PREFERRED = "budget_fit_preferred"
    BUDGET_FIT_CHEAPEST = "budget_fit_cheapest"


class RoutingRefusalCode(enum.StrEnum):
    """Why routing refused; values match the gateway's codes where shared."""

    MODEL_NOT_ALLOWED = "model_not_allowed"
    MODEL_NOT_ENABLED = "model_not_enabled"
    PROVIDER_NOT_APPROVED_FOR_DATA = "provider_not_approved_for_data"
    CAPABILITY_MISSING = "capability_missing"
    CONTEXT_EXCEEDED = "context_exceeded"
    POLICY_NOT_ALLOWED = "policy_not_allowed"
    NO_ELIGIBLE_MODEL = "no_eligible_model"
    BUDGET_INSUFFICIENT = "budget_insufficient"


class RoutingRefusalError(Exception):
    """Routing refused before anything is admitted; carries safe codes only.

    ``exclusions`` counts the candidates excluded per eligibility code, sorted
    by code (automatic routing); it is empty for manual selection.
    """

    def __init__(
        self,
        code: RoutingRefusalCode,
        exclusions: tuple[tuple[str, int], ...] = (),
    ) -> None:
        super().__init__(code.value)
        self.code = code
        self.exclusions = exclusions


@dataclass(frozen=True, slots=True)
class ManualSelection:
    model_key: str


@dataclass(frozen=True, slots=True)
class AutomaticSelection:
    policy: RoutingPolicy


Selection = ManualSelection | AutomaticSelection


@dataclass(frozen=True, slots=True)
class RoutingRequest:
    """One routing question, built by the application use case.

    ``principal_kind`` and ``data_class`` come from the server-side principal;
    ``output_cap`` is the application's output limit for that kind; ``now`` is
    timezone-aware. ``remaining_budget_micro_usd`` is the advisory snapshot and
    is given for ``budget.aware`` only (it may be negative after an overrun).
    """

    selection: Selection
    request: LLMRequest = field(repr=False)
    principal_kind: PrincipalKind
    data_class: DataClass
    output_cap: int
    now: datetime
    remaining_budget_micro_usd: int | None = None

    def __post_init__(self) -> None:
        if isinstance(self.selection, ManualSelection):
            if not isinstance(self.selection.model_key, str):
                raise TypeError("model_key must be a string")
            budget_aware = False
        elif isinstance(self.selection, AutomaticSelection):
            if not isinstance(self.selection.policy, RoutingPolicy):
                raise TypeError("policy must be a RoutingPolicy member")
            budget_aware = self.selection.policy is RoutingPolicy.BUDGET_AWARE
        else:
            raise TypeError("selection must be ManualSelection or AutomaticSelection")
        if not isinstance(self.request, LLMRequest):
            raise TypeError("request must be an LLMRequest")
        if not isinstance(self.principal_kind, PrincipalKind) or not isinstance(
            self.data_class, DataClass
        ):
            raise TypeError("principal_kind and data_class must be enum members")
        if self.data_class is not DATA_CLASS_FOR_PRINCIPAL[self.principal_kind]:
            raise TypeError("data_class does not match the principal kind")
        if not isinstance(self.now, datetime) or self.now.tzinfo is None:
            raise TypeError("now must be a timezone-aware datetime")
        remaining = self.remaining_budget_micro_usd
        if budget_aware:
            if isinstance(remaining, bool) or not isinstance(remaining, int):
                raise TypeError("budget.aware needs an integer budget snapshot")
        elif remaining is not None:
            # Only budget.aware ranks by budget; a snapshot elsewhere would
            # suggest a budget check that does not happen there.
            raise ValueError("only budget.aware takes a budget snapshot")


@dataclass(frozen=True, slots=True)
class RoutingPolicyTable:
    """The versioned, repository-reviewed routing policy (Block 3.7).

    ``allowed`` lists the automatic policies each principal kind may use;
    ``preferred`` names each kind's ``rule.balanced`` preference. Preferences
    are provisional heuristics until comparative evaluations exist (Stage 8),
    and they never override eligibility.
    """

    version: str
    allowed: Mapping[PrincipalKind, frozenset[RoutingPolicy]]
    preferred: Mapping[PrincipalKind, str]


ROUTING_POLICY_TABLE = RoutingPolicyTable(
    version="2026-12-17.1",
    allowed=MappingProxyType(
        {
            PrincipalKind.PRIVATE: frozenset(RoutingPolicy),
            PrincipalKind.DEMO: frozenset(
                {RoutingPolicy.COST_FIRST, RoutingPolicy.BUDGET_AWARE}
            ),
        }
    ),
    preferred=MappingProxyType(
        {
            PrincipalKind.PRIVATE: "openai:gpt-6.2-sol",
            PrincipalKind.DEMO: "anthropic:claude-haiku-5-5",
        }
    ),
)


@dataclass(frozen=True, slots=True)
class RoutingDecision:
    """A recorded routing choice. Not an authorization token.

    ``estimated_worst_case_micro_usd`` is the ranking estimate at routing time;
    admission recomputes the reservation and never trusts this value.
    ``budget_snapshot_micro_usd`` is the advisory snapshot ``budget.aware`` ranked
    with (None for every other selection), so admission can replay the decision
    exactly (Block 3.7, Task 3.7.2).
    """

    model_key: str
    mode: SelectionMode
    requested_model_key: str | None
    policy: RoutingPolicy | None
    reason: RoutingReason
    candidate_count: int
    eligible_count: int
    estimated_worst_case_micro_usd: int
    registry_version: str
    policy_version: str
    budget_snapshot_micro_usd: int | None


@dataclass(frozen=True, slots=True)
class _Candidate:
    index: int  # catalog order: the tie-breaker
    result: EligibilityResult

    @property
    def key(self) -> str:
        return self.result.entry.key

    @property
    def worst_case(self) -> int:
        return self.result.estimate.worst_case_micro_usd


def _rank(candidate: _Candidate) -> tuple[int, int]:
    return candidate.worst_case, candidate.index


class ModelRouter:
    """Pure, deterministic model selection over one registry and policy table."""

    def __init__(
        self,
        registry: ModelRegistry,
        table: RoutingPolicyTable = ROUTING_POLICY_TABLE,
    ) -> None:
        if not table.version:
            raise ValueError("routing policy version must not be empty")
        for kind in PrincipalKind:
            if kind not in table.allowed:
                raise ValueError("every principal kind needs its allowed policies")
            uses_preference = bool(
                table.allowed[kind]
                & {RoutingPolicy.BALANCED, RoutingPolicy.BUDGET_AWARE}
            )
            if uses_preference and kind not in table.preferred:
                raise ValueError("balanced routing needs a preferred model")
        for key in table.preferred.values():
            try:
                registry.get(key)
            except UnknownModelError:
                raise ValueError(
                    "routing policy references a model outside the registry"
                ) from None
        self._registry = registry
        self._table = table

    @property
    def table(self) -> RoutingPolicyTable:
        """The policy table this router enforces."""
        return self._table

    def route(self, routing: RoutingRequest) -> RoutingDecision:
        """The decision for ``routing``; raises ``RoutingRefusalError``."""
        if not isinstance(routing, RoutingRequest):
            raise TypeError("routing must be a RoutingRequest")
        if isinstance(routing.selection, ManualSelection):
            return self._manual(routing, routing.selection.model_key)
        return self._automatic(routing, routing.selection.policy)

    def _check(self, routing: RoutingRequest, index: int, key: str) -> _Candidate:
        entry = self._registry.get(key)
        result = check_eligibility(
            entry,
            routing.request,
            routing.principal_kind,
            routing.data_class,
            routing.output_cap,
            routing.now.astimezone(UTC).date(),
        )
        return _Candidate(index, result)

    def _decision(
        self,
        routing: RoutingRequest,
        chosen: _Candidate,
        reason: RoutingReason,
        *,
        candidates: int,
        eligible: int,
    ) -> RoutingDecision:
        selection = routing.selection
        manual = isinstance(selection, ManualSelection)
        return RoutingDecision(
            model_key=chosen.key,
            mode=SelectionMode.MANUAL if manual else SelectionMode.AUTOMATIC,
            requested_model_key=selection.model_key
            if isinstance(selection, ManualSelection)
            else None,
            policy=selection.policy
            if isinstance(selection, AutomaticSelection)
            else None,
            reason=reason,
            candidate_count=candidates,
            eligible_count=eligible,
            estimated_worst_case_micro_usd=chosen.worst_case,
            registry_version=self._registry.version,
            policy_version=self._table.version,
            budget_snapshot_micro_usd=routing.remaining_budget_micro_usd,
        )

    def _manual(self, routing: RoutingRequest, key: str) -> RoutingDecision:
        try:
            candidate = self._check(routing, 0, key)
        except UnknownModelError:
            raise RoutingRefusalError(RoutingRefusalCode.MODEL_NOT_ALLOWED) from None
        except IneligibleModelError as ineligible:
            raise RoutingRefusalError(
                RoutingRefusalCode(ineligible.code.value)
            ) from None
        return self._decision(
            routing,
            candidate,
            RoutingReason.MANUAL_SELECTION,
            candidates=1,
            eligible=1,
        )

    def _automatic(
        self, routing: RoutingRequest, policy: RoutingPolicy
    ) -> RoutingDecision:
        kind = routing.principal_kind
        if policy not in self._table.allowed[kind]:
            raise RoutingRefusalError(RoutingRefusalCode.POLICY_NOT_ALLOWED)
        entries = self._registry.entries()
        eligible: list[_Candidate] = []
        excluded: Counter[str] = Counter()
        for index, entry in enumerate(entries):
            try:
                eligible.append(self._check(routing, index, entry.key))
            except IneligibleModelError as ineligible:
                excluded[ineligible.code.value] += 1
        exclusions = tuple(sorted(excluded.items()))
        if not eligible:
            raise RoutingRefusalError(RoutingRefusalCode.NO_ELIGIBLE_MODEL, exclusions)
        ranked = sorted(eligible, key=_rank)
        cheapest = ranked[0]
        counts = {"candidates": len(entries), "eligible": len(eligible)}

        if policy is RoutingPolicy.COST_FIRST:
            return self._decision(
                routing, cheapest, RoutingReason.CHEAPEST_ELIGIBLE, **counts
            )

        preferred_key = self._table.preferred[kind]
        preferred = next((c for c in ranked if c.key == preferred_key), None)
        if policy is RoutingPolicy.BALANCED:
            if preferred is not None:
                return self._decision(
                    routing, preferred, RoutingReason.PREFERRED_ELIGIBLE, **counts
                )
            return self._decision(
                routing,
                cheapest,
                RoutingReason.PREFERRED_INELIGIBLE_CHEAPEST,
                **counts,
            )

        # budget.aware: the snapshot only ranks; the reservation decides.
        remaining = routing.remaining_budget_micro_usd
        if remaining is None:  # pragma: no cover - RoutingRequest enforces it
            raise TypeError("budget.aware needs a budget snapshot")
        if preferred is not None and preferred.worst_case <= remaining:
            return self._decision(
                routing, preferred, RoutingReason.BUDGET_FIT_PREFERRED, **counts
            )
        fitting = next((c for c in ranked if c.worst_case <= remaining), None)
        if fitting is None:
            raise RoutingRefusalError(
                RoutingRefusalCode.BUDGET_INSUFFICIENT, exclusions
            )
        return self._decision(
            routing, fitting, RoutingReason.BUDGET_FIT_CHEAPEST, **counts
        )
