"""Admission, single-use execution, settlement and recovery of LLM attempts.

Block 3.6 (ADR-0009 D1, D5-D10, D14). The conversations module owns the
application orchestration; it composes Identity's quota and budget contracts,
the LLM infrastructure (registry, accounting, gateway) and Telemetry's usage
records. Runs, conversations, messages and SSE follow in Block 3.8; here a run
is identified by its ``run_id`` only.

Lifecycle of one logical run:

0. **Routing** (``ChatExecutor.route``, Block 3.7): the assembled input cap, then
   the pure Model Router decides a model or refuses. Only ``budget.aware`` reads
   Identity's lock-free remaining-budget snapshot, in its own short read
   transaction. Nothing is written, so a routing refusal consumes no quota.
1. **Admission** (``ChatExecutor.admit``; transaction 1): the routing decision is
   not trusted. Admission checks its types and versions and replays the router
   with the decision's own inputs; the replay must reproduce it exactly
   (``routing_decision_invalid``, ``routing_decision_stale``,
   ``routing_decision_mismatch``). Then every policy check runs
   first, purely, through the same gateway revalidation the provider call will
   face (model enabled, principal kind, data class, capabilities, output cap,
   estimate, context, pricing version, worst case, deadline), plus the assembled
   input cap. Then one transaction consumes one run-quota unit, inserts attempt 1
   (``authorized``) and reserves the worst case in every budget scope. A quota or
   budget rejection rolls all of it back and is recorded in a new transaction.
2. **Claim** (short transaction): ``authorized`` → ``executing`` only before the
   attempt's absolute deadline. This database claim is the authoritative
   single-use guard; the gateway's in-process guard is a second line.
3. **Grant and execution** outside any transaction: the grant carries the
   claimed attempt and the same absolute deadline the claim checked.
4. **Finalization** (transaction 2, retried once): ``executing`` → ``finished``,
   one usage record, and the settlement the attempt's ``AttemptCostRecord``
   decides: release only for established non-execution, settled at the
   calculated cost only for provider-reported usage, otherwise settled as
   estimated at the higher of the reservation and the observed cost.
5. **Retry:** only after a connection-establishment failure with ``not_sent``
   evidence (released reservation, no delta): a new attempt row with its own
   reservation and claim, the same model and routing decision, the same run
   deadline, no new quota unit, at most three attempts. No re-routing and no
   model fallback; the reservation is recomputed for the new attempt.

Cancellation or closing the event stream finalizes the attempt in a shielded
step as possibly executed, with any observed usage as partial: closing the
provider stream is never taken as proof that execution or billing stopped.

Run binding (Block 3.8, Task 3.8.3): when ``execute`` is given a ``RunBinding``,
the last attempt's transaction 2 also carries the run: the conditional terminal
transition (``completed``, ``cancelled`` or ``failed``) and the assistant
message (``complete``, or ``incomplete`` partial text), committed together with
the attempt, the usage record and the settlement. The run's terminal state is
persisted before anything is emitted; a finalization that loses the
conditional transition still settles idempotently but writes no message. The
claim moves the run to ``streaming`` in its own transaction.
``recover_stale`` releases never-claimed attempts past their deadline (no
provider request can have been made) and settles claimed attempts abandoned
past their deadline plus a grace period as estimated, at the full reservation.
"""

import asyncio
import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import aclosing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final, Literal, TypeGuard

from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.infrastructure.llm.accounting import (
    AttemptCostRecord,
    CostBasis,
    account_attempt,
    estimate_attempt,
)
from app.infrastructure.llm.contracts import (
    AttemptFinished,
    AttemptOutcome,
    AttemptTimeouts,
    DataClass,
    ExecutionEvidence,
    ExecutionGrant,
    GatewayRefusalError,
    LLMRequest,
    OutcomeStatus,
    ProviderAccepted,
    ProviderErrorCode,
    TextDelta,
    TokenUsage,
    UsageBasis,
    UsageObserved,
)
from app.infrastructure.llm.gateway import (
    LLMGateway,
    revalidate_grant,
)
from app.infrastructure.llm.registry import (
    ModelRegistry,
    PrincipalKind,
    UnknownModelError,
)
from app.infrastructure.llm.router import (
    ROUTING_POLICY_TABLE,
    AutomaticSelection,
    ManualSelection,
    ModelRouter,
    RoutingDecision,
    RoutingPolicy,
    RoutingPolicyTable,
    RoutingReason,
    RoutingRefusalError,
    RoutingRequest,
    Selection,
    SelectionMode,
)
from app.infrastructure.telemetry import RoutingRecord, UsageRecord, record_llm_usage
from app.modules.conversations.catalog import ModelCatalog, build_catalog
from app.modules.conversations.infrastructure.attempts import (
    AttemptRow,
    claim_attempt,
    expire_unclaimed,
    expire_unclaimed_for_run,
    finish_attempt,
    insert_attempt,
    recover_executing,
    recover_executing_for_run,
)
from app.modules.conversations.infrastructure.models import (
    MAX_ATTEMPTS_PER_RUN,
    MAX_MESSAGE_BYTES,
)
from app.modules.conversations.infrastructure.runs import (
    attempt_state,
    claim_attempt_for_run,
    finish_run,
    finish_unclaimed,
    insert_assistant_message,
    lock_open_run,
    lock_stale_run,
    mark_streaming,
    stale_run_ids,
)
from app.modules.identity import (
    BudgetExceededError,
    BudgetLimits,
    DemoPrincipal,
    DemoQuotaPolicy,
    PrivatePrincipal,
    PrivateQuotaPolicy,
    QuotaExceededError,
    QuotaLimit,
    SessionLifetimeLimit,
    SettlementBasis,
    SettlementResult,
    consume_demo_quota,
    consume_private_quota,
    record_budget_rejection,
    record_quota_rejection,
    recover_reservation,
    release_reservation,
    remaining_budget,
    reserve_budget,
    settle_reservation,
)

# A reservation expires this long after its attempt's deadline (D7), and a
# claimed attempt is recovered only after the same grace period (D14).
STALE_GRACE: Final = timedelta(minutes=5)
# A run is stale only while its heartbeat is also older than this (D14).
HEARTBEAT_STALE: Final = timedelta(seconds=60)
RUN_QUOTA_ACTION: Final = "chat_run"
_REQUEST_ID_MAX: Final = 128

Principal = PrivatePrincipal | DemoPrincipal
# Runs first inside admission's transaction 1 (Block 3.8): (session, attempt).
AdmissionPrelude = Callable[[AsyncSession, "AdmittedAttempt"], Awaitable[None]]


class AdmissionRefusedError(Exception):
    """The request is refused before anything is written; ``code`` is safe."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class AttemptNotClaimableError(Exception):
    """The attempt was already claimed, finished, recovered or is past its deadline.

    No provider request is made.
    """


@dataclass(frozen=True, slots=True)
class KindLimits:
    max_output_tokens: int
    max_input_bytes: int
    first_delta_seconds: int
    run_deadline_seconds: int


@dataclass(frozen=True, slots=True)
class ExecutionPolicy:
    """Configurable execution limits (ADR-0009 D6, D8, D11)."""

    private: KindLimits
    demo: KindLimits
    idle_seconds: int
    budgets: BudgetLimits
    private_quota: PrivateQuotaPolicy
    demo_quota: DemoQuotaPolicy

    @classmethod
    def from_settings(cls, settings: Settings) -> "ExecutionPolicy":
        return cls(
            private=KindLimits(
                settings.llm_private_max_output_tokens,
                settings.llm_private_max_input_bytes,
                settings.llm_private_first_delta_seconds,
                settings.llm_private_run_deadline_seconds,
            ),
            demo=KindLimits(
                settings.llm_demo_max_output_tokens,
                settings.llm_demo_max_input_bytes,
                settings.llm_demo_first_delta_seconds,
                settings.llm_demo_run_deadline_seconds,
            ),
            idle_seconds=settings.llm_idle_timeout_seconds,
            budgets=BudgetLimits(
                project_global=settings.llm_budget_project_global_micro_usd,
                private_user=settings.llm_budget_private_user_micro_usd,
                demo_global=settings.llm_budget_demo_global_micro_usd,
                demo_session=settings.llm_budget_demo_session_micro_usd,
            ),
            private_quota=PrivateQuotaPolicy(
                per_user=(
                    QuotaLimit(
                        RUN_QUOTA_ACTION,
                        settings.llm_private_runs_per_hour,
                        timedelta(hours=1),
                    ),
                    QuotaLimit(
                        RUN_QUOTA_ACTION,
                        settings.llm_private_runs_per_day,
                        timedelta(days=1),
                    ),
                )
            ),
            demo_quota=DemoQuotaPolicy(
                per_session=(
                    QuotaLimit(
                        RUN_QUOTA_ACTION,
                        settings.llm_demo_runs_per_10_minutes,
                        timedelta(minutes=10),
                    ),
                ),
                demo_wide=(
                    QuotaLimit(
                        RUN_QUOTA_ACTION,
                        settings.llm_demo_runs_per_day,
                        timedelta(days=1),
                    ),
                ),
                per_session_lifetime=(
                    SessionLifetimeLimit(
                        RUN_QUOTA_ACTION, settings.llm_demo_runs_per_session
                    ),
                ),
            ),
        )

    def limits_for(self, kind: PrincipalKind) -> KindLimits:
        return self.private if kind is PrincipalKind.PRIVATE else self.demo


@dataclass(frozen=True, slots=True)
class AdmittedAttempt:
    """An attempt that holds its reservation and may be claimed once."""

    attempt_id: uuid.UUID
    run_id: uuid.UUID
    attempt_number: int
    reservation_id: uuid.UUID
    reserved_micro_usd: int
    model_key: str
    registry_version: str
    pricing_version: str
    estimated_input_tokens: int
    max_output_tokens: int
    principal_kind: PrincipalKind
    principal_id: uuid.UUID
    deadline_at: datetime
    # The run's routing decision; every attempt of the run carries the same one.
    routing: RoutingDecision


@dataclass(frozen=True, slots=True)
class ExecutionFinished:
    """The terminal event of a run's execution (after every retry)."""

    outcome: AttemptOutcome
    cost: AttemptCostRecord
    attempt_id: uuid.UUID
    attempts: int


ExecutionEvent = ProviderAccepted | TextDelta | UsageObserved | ExecutionFinished

RunStatus = Literal["completed", "cancelled", "failed"]
# Longest partial text kept, in characters: four UTF-8 bytes each stay within a
# stored message's byte limit.
MAX_PARTIAL_CHARACTERS: Final = MAX_MESSAGE_BYTES // 4


@dataclass(frozen=True, slots=True)
class RunAbort:
    """Why the stream layer stops a run; set before it cancels the execution."""

    status: Literal["cancelled", "failed"]
    code: str


@dataclass(frozen=True, slots=True)
class StoredMessage:
    """The persisted assistant message of a run."""

    id: uuid.UUID
    position: int
    status: Literal["complete", "incomplete"]
    content: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class FinalizedRun:
    """The committed terminal state of a run (what the stream may announce)."""

    status: RunStatus
    terminal_code: str | None
    message: StoredMessage | None
    usage: TokenUsage | None
    # False: another writer (recovery) had already made the run terminal; this
    # finalizer only settled idempotently and wrote no message.
    won: bool


class RunBinding:
    """Ties one execution to its chat run (Block 3.8).

    ``abort`` is set by the stream layer before it cancels the execution;
    ``finalized`` is set by the executor after the finalization commits;
    ``pending`` is the finalization in flight, which the stream layer awaits so
    that nothing outlives the request.
    """

    __slots__ = (
        "abort",
        "assistant_position",
        "conversation_id",
        "finalized",
        "pending",
        "run_id",
    )

    def __init__(
        self,
        run_id: uuid.UUID,
        conversation_id: uuid.UUID,
        assistant_position: int,
    ) -> None:
        self.run_id = run_id
        self.conversation_id = conversation_id
        self.assistant_position = assistant_position
        self.abort: RunAbort | None = None
        self.finalized: FinalizedRun | None = None
        self.pending: asyncio.Future[None] | None = None


@dataclass(frozen=True, slots=True)
class _Terminal:
    status: RunStatus
    code: str | None
    text: str
    message_status: Literal["complete", "incomplete"]


def _bounded(text: str) -> str:
    encoded = text.encode()
    if len(encoded) <= MAX_MESSAGE_BYTES:
        return text
    return encoded[:MAX_MESSAGE_BYTES].decode(errors="ignore")


def run_terminal(
    outcome: AttemptOutcome,
    label: str,
    partial: str,
    abort: RunAbort | None,
    refusal_code: str | None = None,
) -> _Terminal:
    """The run's terminal state for an attempt's end (pure; ADR-0009 D14).

    A completed outcome wins over a concurrent abort: the conditional
    transition decides races, and the provider's complete answer is the record.
    Cancelled and failed runs keep the partial text, labelled ``incomplete``.
    """
    partial = _bounded(partial)
    if label == "refused":
        return _Terminal("failed", refusal_code or "gateway_refused", "", "incomplete")
    if label in ("cancelled", "interrupted"):
        if abort is not None:
            return _Terminal(abort.status, abort.code, partial, "incomplete")
        if label == "cancelled":
            return _Terminal("cancelled", "client_disconnected", partial, "incomplete")
        return _Terminal("failed", "interrupted", partial, "incomplete")
    if outcome.status is OutcomeStatus.COMPLETED:
        text = outcome.text
        if outcome.refusal is not None:
            return _Terminal("failed", "model_refused", partial, "incomplete")
        if not text:
            return _Terminal("failed", "empty_response", "", "incomplete")
        if len(text.encode()) > MAX_MESSAGE_BYTES:
            return _Terminal("failed", "output_too_large", partial, "incomplete")
        return _Terminal("completed", None, text, "complete")
    code = (
        outcome.error_code.value
        if outcome.error_code is not None
        else "incomplete_output"
    )
    return _Terminal("failed", code, partial, "incomplete")


@dataclass(frozen=True, slots=True)
class RecoveryReport:
    released: int
    recovered: int


@dataclass(frozen=True, slots=True)
class RunRecoveryReport:
    """Stale chat runs recovered: the runs, and their attempts by outcome."""

    runs: int
    released: int
    recovered: int


def _kind(principal: Principal) -> tuple[PrincipalKind, uuid.UUID]:
    if isinstance(principal, PrivatePrincipal):
        return PrincipalKind.PRIVATE, principal.user_id
    if isinstance(principal, DemoPrincipal):
        return PrincipalKind.DEMO, principal.session_id
    raise TypeError("execution needs a PrivatePrincipal or DemoPrincipal")


def _data_class(kind: PrincipalKind) -> DataClass:
    return DataClass.PRIVATE if kind is PrincipalKind.PRIVATE else DataClass.DEMO


def _safe_request_id(value: str | None) -> str | None:
    if value is None or len(value) > _REQUEST_ID_MAX:
        return None
    if not value.isascii() or not value.isprintable():
        return None
    return value


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _well_formed(decision: object) -> TypeGuard[RoutingDecision]:
    """Exact types for every field: a plain string never passes for an enum."""
    if not isinstance(decision, RoutingDecision):
        return False
    return (
        isinstance(decision.model_key, str)
        and isinstance(decision.mode, SelectionMode)
        and (
            decision.requested_model_key is None
            or isinstance(decision.requested_model_key, str)
        )
        and (decision.policy is None or isinstance(decision.policy, RoutingPolicy))
        and isinstance(decision.reason, RoutingReason)
        and _is_int(decision.candidate_count)
        and _is_int(decision.eligible_count)
        and _is_int(decision.estimated_worst_case_micro_usd)
        and isinstance(decision.registry_version, str)
        and isinstance(decision.policy_version, str)
        and (
            decision.budget_snapshot_micro_usd is None
            or _is_int(decision.budget_snapshot_micro_usd)
        )
    )


def _routing_record(decision: RoutingDecision) -> RoutingRecord:
    return RoutingRecord(
        mode=decision.mode.value,
        requested_model_key=decision.requested_model_key,
        policy=decision.policy.value if decision.policy else None,
        reason=decision.reason.value,
        candidate_count=decision.candidate_count,
        eligible_count=decision.eligible_count,
        estimated_micro_usd=decision.estimated_worst_case_micro_usd,
        budget_snapshot_micro_usd=decision.budget_snapshot_micro_usd,
        policy_version=decision.policy_version,
    )


class ChatExecutor:
    """Runs attempts through admission, claim, gateway, finalization and retry."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        gateway: LLMGateway,
        registry: ModelRegistry,
        policy: ExecutionPolicy,
        clock: Callable[[], datetime] = _utc_now,
        *,
        max_attempts: int = MAX_ATTEMPTS_PER_RUN,
        routing_policy: RoutingPolicyTable = ROUTING_POLICY_TABLE,
    ) -> None:
        """``max_attempts`` (1-3) bounds provider attempts per run, retries included.

        The application uses the D8 maximum of three; a caller that must bound
        provider requests exactly (the controlled inference verification) passes
        1, which disables retries.
        """
        if isinstance(max_attempts, bool) or max_attempts not in range(
            1, MAX_ATTEMPTS_PER_RUN + 1
        ):
            raise ValueError("max_attempts must be 1, 2 or 3")
        self._max_attempts = max_attempts
        self._sessions = session_factory
        self._gateway = gateway
        self._registry = registry
        self._router = ModelRouter(registry, routing_policy)
        self._policy = policy
        self._clock = clock

    # --- catalog --------------------------------------------------------------

    def model_catalog(self, principal: Principal) -> "ModelCatalog":
        """The models and routing policies the principal may select, with their
        present availability (the same checks admission applies)."""
        kind, _ = _kind(principal)
        return build_catalog(
            self._registry,
            self._router.table,
            kind,
            self._gateway.is_configured,
        )

    # --- routing --------------------------------------------------------------

    def _routing_request(
        self,
        kind: PrincipalKind,
        selection: Selection,
        request: LLMRequest,
        remaining: int | None,
    ) -> RoutingRequest:
        return RoutingRequest(
            selection=selection,
            request=request,
            principal_kind=kind,
            data_class=_data_class(kind),
            output_cap=self._policy.limits_for(kind).max_output_tokens,
            now=self._clock(),
            remaining_budget_micro_usd=remaining,
        )

    async def route(
        self, principal: Principal, selection: Selection, request: LLMRequest
    ) -> RoutingDecision:
        """Decide the model for a new run; raises ``AdmissionRefusedError``.

        Writes nothing and consumes no quota. Only ``budget.aware`` reads the
        remaining-budget snapshot (the smallest remainder of the principal's
        scopes), in a short read transaction released before routing; it only
        ranks candidates. Admission's reservation stays authoritative.
        """
        kind, _ = _kind(principal)
        max_input = self._policy.limits_for(kind).max_input_bytes
        if request.serialized_size_bytes() > max_input:
            raise AdmissionRefusedError("input_too_large")
        remaining: int | None = None
        if (
            isinstance(selection, AutomaticSelection)
            and selection.policy is RoutingPolicy.BUDGET_AWARE
        ):
            async with self._sessions() as session, session.begin():
                snapshot = await remaining_budget(
                    session, principal, self._policy.budgets
                )
            remaining = min(snapshot.values())
        try:
            return self._router.route(
                self._routing_request(kind, selection, request, remaining)
            )
        except RoutingRefusalError as refusal:
            raise AdmissionRefusedError(refusal.code.value) from None

    def _verify_decision(
        self, principal: Principal, decision: object, request: LLMRequest
    ) -> RoutingDecision:
        """The decision, if it is exactly what the router decides for it now.

        A ``RoutingDecision`` is not an authorization token: it may be
        fabricated, stale or altered. Admission checks its field types and
        versions, rebuilds the routing request from the principal and the
        decision's own inputs (selection and, for ``budget.aware``, its
        snapshot) and replays the pure router. Any difference — model, reason,
        counts, estimate, versions — refuses the admission. The replay also
        re-applies the policy table and every eligibility rule.
        """
        if not _well_formed(decision):
            raise AdmissionRefusedError("routing_decision_invalid")
        if (
            decision.registry_version != self._registry.version
            or decision.policy_version != self._router.table.version
        ):
            raise AdmissionRefusedError("routing_decision_stale")
        kind, _ = _kind(principal)
        selection: Selection
        try:
            if decision.mode is SelectionMode.MANUAL:
                if decision.requested_model_key is None or decision.policy:
                    raise AdmissionRefusedError("routing_decision_invalid")
                selection = ManualSelection(decision.requested_model_key)
            else:
                if decision.policy is None or decision.requested_model_key:
                    raise AdmissionRefusedError("routing_decision_invalid")
                selection = AutomaticSelection(decision.policy)
            routing = self._routing_request(
                kind, selection, request, decision.budget_snapshot_micro_usd
            )
        except (TypeError, ValueError):
            raise AdmissionRefusedError("routing_decision_invalid") from None
        try:
            replayed = self._router.route(routing)
        except RoutingRefusalError as refusal:
            raise AdmissionRefusedError(refusal.code.value) from None
        if replayed != decision:
            raise AdmissionRefusedError("routing_decision_mismatch")
        return replayed

    # --- admission ------------------------------------------------------------

    def _grant(
        self,
        attempt: AdmittedAttempt,
        request: LLMRequest,
        claimed_at: datetime,
    ) -> ExecutionGrant:
        entry = self._registry.get(attempt.model_key)
        limits = self._policy.limits_for(attempt.principal_kind)
        structured = request.structured_output
        return ExecutionGrant(
            attempt_id=attempt.attempt_id,
            claimed_at=claimed_at,
            reservation_id=attempt.reservation_id,
            reserved_micro_usd=attempt.reserved_micro_usd,
            model_key=attempt.model_key,
            provider=entry.spec.provider,
            model_id=entry.spec.provider_model_id,
            registry_version=attempt.registry_version,
            pricing_version=attempt.pricing_version,
            max_output_tokens=attempt.max_output_tokens,
            estimated_input_tokens=attempt.estimated_input_tokens,
            reasoning=entry.policy.reasoning,
            structured_output_name=structured.name if structured else None,
            timeouts=AttemptTimeouts(
                float(limits.first_delta_seconds), float(self._policy.idle_seconds)
            ),
            deadline_at=attempt.deadline_at,
            principal_kind=attempt.principal_kind,
            data_class=_data_class(attempt.principal_kind),
        )

    def _plan(
        self,
        principal: Principal,
        routing: RoutingDecision,
        request: LLMRequest,
        *,
        run_id: uuid.UUID,
        attempt_number: int,
        deadline_at: datetime,
    ) -> AdmittedAttempt:
        """Every admission check, purely; raises ``AdmissionRefusedError``.

        The reservation is recomputed here from the registry and the request;
        the decision's advisory estimate is never used to authorize spending.
        """
        model_key = routing.model_key
        kind, principal_id = _kind(principal)
        limits = self._policy.limits_for(kind)
        now = self._clock()
        try:
            entry = self._registry.get(model_key)
        except UnknownModelError:
            raise AdmissionRefusedError("model_not_allowed") from None
        registry_cap = entry.policy.max_output_tokens_for(kind)
        if registry_cap is None:
            raise AdmissionRefusedError("model_not_allowed")
        if request.serialized_size_bytes() > limits.max_input_bytes:
            raise AdmissionRefusedError("input_too_large")
        max_output = min(
            limits.max_output_tokens, registry_cap, entry.spec.max_output_tokens
        )
        try:
            estimate = estimate_attempt(
                entry, request, max_output, now.astimezone(UTC).date()
            )
        except LookupError:
            raise AdmissionRefusedError("model_not_enabled") from None
        attempt = AdmittedAttempt(
            attempt_id=uuid.uuid4(),
            run_id=run_id,
            attempt_number=attempt_number,
            reservation_id=uuid.uuid4(),
            reserved_micro_usd=estimate.worst_case_micro_usd,
            model_key=entry.key,
            registry_version=self._registry.version,
            pricing_version=estimate.pricing_version,
            estimated_input_tokens=estimate.estimated_input_tokens,
            max_output_tokens=max_output,
            principal_kind=kind,
            principal_id=principal_id,
            deadline_at=deadline_at,
            routing=routing,
        )
        try:
            # The same pure checks the gateway repeats before the provider call.
            revalidate_grant(
                self._grant(attempt, request, now), request, self._registry, now
            )
        except GatewayRefusalError as refusal:
            raise AdmissionRefusedError(refusal.code.value) from None
        return attempt

    async def _write_attempt(
        self,
        principal: Principal,
        attempt: AdmittedAttempt,
        *,
        consume_quota: bool,
        prelude: AdmissionPrelude | None = None,
    ) -> None:
        rejection: QuotaExceededError | BudgetExceededError | None = None
        async with self._sessions() as session:
            try:
                async with session.begin():
                    # Lock order (Block 3.8): the prelude's owner lock and run
                    # rows first, then quota counters, the attempt and the
                    # budget windows, each in their own fixed order.
                    if prelude is not None:
                        await prelude(session, attempt)
                    if consume_quota:
                        if isinstance(principal, PrivatePrincipal):
                            await consume_private_quota(
                                session, principal, self._policy.private_quota
                            )
                        else:
                            await consume_demo_quota(
                                session, principal, self._policy.demo_quota
                            )
                    await insert_attempt(session, _row(attempt))
                    await reserve_budget(
                        session,
                        principal,
                        self._policy.budgets,
                        reservation_id=attempt.reservation_id,
                        attempt_id=attempt.attempt_id,
                        amount_micro_usd=attempt.reserved_micro_usd,
                        expires_at=attempt.deadline_at + STALE_GRACE,
                    )
            except (QuotaExceededError, BudgetExceededError) as exceeded:
                rejection = exceeded
            if rejection is not None:
                async with session.begin():
                    if isinstance(rejection, QuotaExceededError):
                        await record_quota_rejection(session, rejection)
                    else:
                        await record_budget_rejection(session, rejection)
                raise rejection

    async def admit(
        self,
        principal: Principal,
        decision: RoutingDecision,
        request: LLMRequest,
        *,
        run_id: uuid.UUID,
        prelude: AdmissionPrelude | None = None,
    ) -> AdmittedAttempt:
        """Admit the first attempt of a run for a routing decision (transaction 1).

        The decision is verified by replay (``_verify_decision``) and every
        policy check runs before anything is written; then quota, attempt and
        reservation commit together. Raises ``AdmissionRefusedError`` before
        writing anything, or ``QuotaExceededError`` / ``BudgetExceededError``
        after rolling back. A budget refusal is final for this decision: the
        executor never routes again or substitutes another model.

        ``prelude`` (Block 3.8) runs first inside transaction 1 with the session
        and the planned attempt: the chat run use case takes its owner lock,
        re-checks idempotency, concurrency and context, and inserts the run and
        the user message there, so they commit or roll back with the quota unit,
        the attempt and the reservation. An exception it raises rolls back
        everything and propagates. The provider of the decided model must be
        configured (``provider_not_configured`` otherwise), checked before any
        write.
        """
        routing = self._verify_decision(principal, decision, request)
        provider = self._registry.get(routing.model_key).spec.provider
        if not self._gateway.is_configured(provider):
            raise AdmissionRefusedError("provider_not_configured")
        kind, _ = _kind(principal)
        deadline_at = self._clock() + timedelta(
            seconds=self._policy.limits_for(kind).run_deadline_seconds
        )
        attempt = self._plan(
            principal,
            routing,
            request,
            run_id=run_id,
            attempt_number=1,
            deadline_at=deadline_at,
        )
        await self._write_attempt(
            principal, attempt, consume_quota=True, prelude=prelude
        )
        return attempt

    async def _admit_retry(
        self, principal: Principal, previous: AdmittedAttempt, request: LLMRequest
    ) -> AdmittedAttempt:
        # The run's decision and model are reused, not re-routed; the attempt's
        # estimate and reservation are recomputed by ``_plan``.
        attempt = self._plan(
            principal,
            previous.routing,
            request,
            run_id=previous.run_id,
            attempt_number=previous.attempt_number + 1,
            deadline_at=previous.deadline_at,
        )
        await self._write_attempt(principal, attempt, consume_quota=False)
        return attempt

    async def _admit_retry_bound(
        self,
        principal: Principal,
        previous: AdmittedAttempt,
        request: LLMRequest,
        binding: RunBinding,
        failure_code: str,
    ) -> AdmittedAttempt | None:
        """Admit the next attempt of a bound run, or close the run.

        A retry that cannot be admitted (refused, over budget, a database
        failure) or that is cancelled mid-write ends the run ``failed`` (the
        refusal's code, else the previous attempt's) or ``cancelled``, from the
        already persisted state: the previous attempt was settled by its own
        transaction and is not settled again. None means the run is closed.
        """
        try:
            attempt = self._plan(
                principal,
                previous.routing,
                request,
                run_id=previous.run_id,
                attempt_number=previous.attempt_number + 1,
                deadline_at=previous.deadline_at,
            )
        except AdmissionRefusedError as refused:
            await self._close_unadmitted(binding, refused.code)
            return None
        write = asyncio.ensure_future(
            self._write_attempt(
                principal,
                attempt,
                consume_quota=False,
                prelude=_require_open_run(binding.run_id),
            )
        )
        try:
            await asyncio.shield(write)
        except AdmissionRefusedError as refused:
            # The run ended, or its deadline passed, while the retry was being
            # admitted: nothing was authorized (the transaction rolled back).
            await self._close_unadmitted(binding, refused.code)
            return None
        except BudgetExceededError:
            await self._close_unadmitted(binding, "budget_exceeded")
            return None
        except QuotaExceededError:
            await self._close_unadmitted(binding, "quota_exceeded")
            return None
        except asyncio.CancelledError:
            await asyncio.wait({write})
            if not write.cancelled():
                write.exception()
            await self._resolve_unsent(attempt, request, binding, None, uncertain=True)
            raise
        except DBAPIError:
            # The commit may or may not have happened: the durable state decides.
            await self._resolve_unsent(
                attempt,
                request,
                binding,
                RunAbort("failed", failure_code),
                uncertain=True,
            )
            return None
        return attempt

    async def _close_unadmitted(self, binding: RunBinding, code: str) -> None:
        if binding.abort is None:
            binding.abort = RunAbort("failed", code)
        await self._finish_run_only(binding)

    # --- execution ------------------------------------------------------------

    async def _claim(
        self, attempt: AdmittedAttempt, binding: RunBinding | None = None
    ) -> datetime:
        async with self._sessions() as session, session.begin():
            if binding is None:
                claimed_at = await claim_attempt(session, attempt.attempt_id)
            else:
                # The run row is locked first and must still be active; the
                # attempt must be the run's own (lock order of transaction 2).
                claimed_at = await claim_attempt_for_run(
                    session, binding.run_id, attempt.attempt_id
                )
                if claimed_at is not None:
                    # The run starts streaming with its first claim (D14).
                    await mark_streaming(session, binding.run_id)
        if claimed_at is None:
            raise AttemptNotClaimableError("attempt is not claimable")
        return claimed_at

    async def _claim_guarded(
        self, attempt: AdmittedAttempt, request: LLMRequest, binding: RunBinding
    ) -> datetime:
        """Claim so that nothing is left open if the claim does not complete.

        The claim runs as its own task, shielded: a cancellation, or a database
        error whose commit is unknown, leaves its outcome to the durable state,
        which ``_resolve_unsent`` reads. A claim that is refused (past its
        deadline, a terminal run) closes the never-claimed attempt and the run.
        """
        claim = asyncio.ensure_future(self._claim(attempt, binding))
        try:
            return await asyncio.shield(claim)
        except AttemptNotClaimableError:
            await self._resolve_unsent(
                attempt,
                request,
                binding,
                RunAbort("failed", "deadline_exceeded"),
                uncertain=False,
            )
            raise
        except BaseException as interruption:
            # Cancelled or failed: the claim may have committed. It is never
            # sent from here, so the durable state decides what to close.
            await asyncio.wait({claim})
            if not claim.cancelled():
                claim.exception()  # retrieved: reported through the resolution
            cancelled = isinstance(interruption, asyncio.CancelledError)
            await self._resolve_unsent(
                attempt,
                request,
                binding,
                None if cancelled else RunAbort("failed", "interrupted"),
                uncertain=True,
            )
            raise

    async def _resolve_unsent(
        self,
        attempt: AdmittedAttempt,
        request: LLMRequest,
        binding: RunBinding,
        abort: RunAbort | None,
        *,
        uncertain: bool,
    ) -> None:
        """Close a run whose attempt never reached the provider, from durable state.

        ``authorized``: never claimed, so no request can have been made; closed
        at any time, also past its deadline, and its reservation is released.
        ``executing``: only this process claims, and it did not send; when the
        claim's outcome was ``uncertain`` it is finalized as not sent (a claim
        that is not ours is left alone). ``finished``: settled elsewhere; only
        the run is closed. No row: the write was rolled back; only the run is
        closed. Every transition is conditional, so nothing is settled twice.
        """
        if abort is not None and binding.abort is None:
            binding.abort = abort
        state = await self._attempt_state(attempt.attempt_id)
        if state in (None, "finished"):
            await self._finish_run_only(binding)
        elif state == "authorized" or uncertain:
            grant = self._grant(attempt, request, self._clock())
            await self._finalize(
                attempt,
                grant,
                _not_sent(),
                "cancelled",
                binding=binding,
                unclaimed=state == "authorized",
            )

    async def _attempt_state(self, attempt_id: uuid.UUID) -> str | None:
        async with self._sessions() as session:
            return await attempt_state(session, attempt_id)

    async def _finish_run_only(self, binding: RunBinding) -> None:
        """Make the run terminal from already persisted attempt state.

        No attempt, usage or settlement is written: the attempts were finalized
        by their own transactions (or never existed).
        """
        terminal = run_terminal(_not_sent(), "cancelled", "", binding.abort)
        task: asyncio.Future[None] = asyncio.ensure_future(
            _retry_once(lambda: self._close_run(binding, terminal))
        )
        binding.pending = task
        await asyncio.shield(task)

    async def _close_run(self, binding: RunBinding, terminal: _Terminal) -> None:
        async with self._sessions() as session, session.begin():
            won = await finish_run(
                session,
                binding.run_id,
                status=terminal.status,
                terminal_code=terminal.code,
            )
        binding.finalized = FinalizedRun(
            status=terminal.status,
            terminal_code=terminal.code,
            message=None,
            usage=None,
            won=won,
        )

    async def abandon(
        self,
        principal: Principal,
        attempt: AdmittedAttempt,
        request: LLMRequest,
        binding: RunBinding,
    ) -> None:
        """Close a run whose execution never began, without a provider request.

        For a stream that ends before its first iteration (the client is gone,
        or the task is cancelled before the generator starts). No claim is
        needed and none is attempted: the durable state decides (see
        ``_resolve_unsent``), the reservation is released and the run is
        persisted ``cancelled`` (``binding.abort`` or ``client_disconnected``).
        """
        if _kind(principal) != (attempt.principal_kind, attempt.principal_id):
            raise AdmissionRefusedError("principal_mismatch")
        await self._resolve_unsent(attempt, request, binding, None, uncertain=False)

    async def execute(
        self,
        principal: Principal,
        attempt: AdmittedAttempt,
        request: LLMRequest,
        *,
        binding: RunBinding | None = None,
    ) -> AsyncGenerator[ExecutionEvent]:
        """Claim and execute ``attempt``, retrying only established non-execution.

        Yields provider events and ends with exactly one ``ExecutionFinished``,
        unless the attempt cannot be claimed (``AttemptNotClaimableError``), a
        grant is refused (``GatewayRefusalError``; the claimed attempt is
        released) or the consumer cancels or closes the stream (finalized as
        possibly executed, then re-raised).

        With a ``binding`` the final attempt's transaction 2 also persists the
        run's terminal state and assistant message (see the module docs); the
        caller reads ``binding.finalized`` after the commit.
        """
        if _kind(principal) != (attempt.principal_kind, attempt.principal_id):
            raise AdmissionRefusedError("principal_mismatch")
        current = attempt
        while True:
            if binding is None:
                claimed_at = await self._claim(current)
            else:
                claimed_at = await self._claim_guarded(current, request, binding)
            grant = self._grant(current, request, claimed_at)
            try:
                stream = self._gateway.stream(grant, request)
            except GatewayRefusalError as refusal:
                await self._finalize(
                    current,
                    grant,
                    _not_sent(),
                    "refused",
                    binding=binding,
                    refusal_code=refusal.code.value,
                )
                raise
            outcome: AttemptOutcome | None = None
            observed: TokenUsage | None = None
            delivered = False
            partial: list[str] = []
            partial_size = 0
            try:
                async with aclosing(stream) as events:
                    async for event in events:
                        if isinstance(event, AttemptFinished):
                            outcome = event.outcome
                            continue
                        if isinstance(event, UsageObserved):
                            observed = event.usage
                        elif isinstance(event, TextDelta):
                            delivered = True
                            # Bounded even when one delta exceeds what is left.
                            room = MAX_PARTIAL_CHARACTERS - partial_size
                            if room > 0:
                                partial.append(event.text[:room])
                                partial_size += min(len(event.text), room)
                        yield event
            except BaseException as interruption:
                label = (
                    "cancelled"
                    if isinstance(interruption, asyncio.CancelledError | GeneratorExit)
                    else "interrupted"
                )
                await self._finalize(
                    current,
                    grant,
                    outcome or _interrupted(observed),
                    label,
                    binding=binding,
                    partial="".join(partial),
                )
                raise
            # The gateway guarantees a terminal outcome; fail closed anyway.
            outcome = outcome or _interrupted(observed)
            cost = account_attempt(self._registry, grant, outcome)
            retrying = (
                cost.cost_basis is CostBasis.NOT_EXECUTED
                and outcome.error_code is ProviderErrorCode.CONNECTION_FAILED
                and not delivered
                and current.attempt_number < self._max_attempts
            )
            # A retry keeps the run open: only the last attempt closes it.
            try:
                await self._finalize_cost(
                    current,
                    cost,
                    outcome,
                    outcome.status.value,
                    binding=binding,
                    partial="".join(partial),
                    close_run=not retrying,
                )
            except asyncio.CancelledError:
                if retrying and binding is not None:
                    # Cancelled between attempts: the attempt's own transaction
                    # still completes; the run is closed from that state.
                    if binding.pending is not None:
                        await asyncio.wait({binding.pending})
                    await self._finish_run_only(binding)
                raise
            if retrying:
                if binding is None:
                    current = await self._admit_retry(principal, current, request)
                    continue
                next_attempt = await self._admit_retry_bound(
                    principal,
                    current,
                    request,
                    binding,
                    outcome.error_code.value if outcome.error_code else "interrupted",
                )
                if next_attempt is None:
                    return  # the run was closed from persisted state
                current = next_attempt
                continue
            yield ExecutionFinished(
                outcome=outcome,
                cost=cost,
                attempt_id=current.attempt_id,
                attempts=current.attempt_number,
            )
            return

    # --- finalization ---------------------------------------------------------

    async def _finalize(
        self,
        attempt: AdmittedAttempt,
        grant: ExecutionGrant,
        outcome: AttemptOutcome,
        label: str,
        *,
        binding: RunBinding | None = None,
        partial: str = "",
        refusal_code: str | None = None,
        unclaimed: bool = False,
    ) -> AttemptCostRecord:
        """Transaction 2: finish, record usage, settle; retried once (D9)."""
        cost = account_attempt(self._registry, grant, outcome)
        await self._finalize_cost(
            attempt,
            cost,
            outcome,
            label,
            binding=binding,
            partial=partial,
            refusal_code=refusal_code,
            unclaimed=unclaimed,
        )
        return cost

    async def _finalize_cost(
        self,
        attempt: AdmittedAttempt,
        cost: AttemptCostRecord,
        outcome: AttemptOutcome,
        label: str,
        *,
        binding: RunBinding | None,
        partial: str,
        refusal_code: str | None = None,
        unclaimed: bool = False,
        close_run: bool = True,
    ) -> None:
        """Run transaction 2 to completion even if the caller is cancelled.

        The transaction is shielded, and with a binding it is also registered
        as ``binding.pending`` so that the stream layer awaits it: nothing
        outlives the request that started it.
        """
        terminal = (
            run_terminal(outcome, label, partial, binding.abort, refusal_code)
            if binding is not None and close_run
            else None
        )
        task = asyncio.ensure_future(
            _retry_once(
                lambda: self._finalize_once(
                    attempt, cost, label, binding, terminal, unclaimed
                )
            )
        )
        if binding is not None:
            binding.pending = task
        await asyncio.shield(task)

    async def _finalize_once(
        self,
        attempt: AdmittedAttempt,
        cost: AttemptCostRecord,
        label: str,
        binding: RunBinding | None = None,
        terminal: _Terminal | None = None,
        unclaimed: bool = False,
    ) -> None:
        finalized: FinalizedRun | None = None
        async with self._sessions() as session, session.begin():
            run_won = False
            message: StoredMessage | None = None
            if binding is not None and terminal is not None:
                # The run row first (lock order), then the attempt.
                run_won = await finish_run(
                    session,
                    binding.run_id,
                    status=terminal.status,
                    terminal_code=terminal.code,
                )
                if run_won and terminal.text:
                    message_id, created_at = await insert_assistant_message(
                        session,
                        conversation_id=binding.conversation_id,
                        run_id=binding.run_id,
                        position=binding.assistant_position,
                        status=terminal.message_status,
                        content=terminal.text,
                    )
                    message = StoredMessage(
                        id=message_id,
                        position=binding.assistant_position,
                        status=terminal.message_status,
                        content=terminal.text,
                        created_at=created_at,
                    )
                finalized = FinalizedRun(
                    status=terminal.status,
                    terminal_code=terminal.code,
                    message=message,
                    usage=cost.usage,
                    won=run_won,
                )
            if unclaimed:
                won = await finish_unclaimed(session, attempt.attempt_id, outcome=label)
            else:
                won = await finish_attempt(
                    session,
                    attempt.attempt_id,
                    outcome=label,
                    error_code=cost.error_code.value if cost.error_code else None,
                )
            if won:
                await record_llm_usage(
                    session, _usage_record(attempt, cost, "finalization", label)
                )
                await _settle(session, cost)
            elif cost.cost_basis is CostBasis.PROVIDER_REPORTED:
                # Lost to recovery: reconcile once with authoritative usage (D7).
                result = await settle_reservation(
                    session,
                    attempt.reservation_id,
                    amount_micro_usd=cost.charge_micro_usd,
                    basis=SettlementBasis.PROVIDER_REPORTED,
                )
                if result is SettlementResult.RECONCILED:
                    await record_llm_usage(
                        session,
                        _usage_record(attempt, cost, "reconciliation", label),
                    )
        # Only after the commit: the stream announces nothing before it.
        if binding is not None and finalized is not None:
            binding.finalized = finalized

    # --- recovery -------------------------------------------------------------

    async def recover_stale(self, limit: int = 100) -> RecoveryReport:
        """Bounded recovery of expired and abandoned attempts (D7, D14).

        Standalone attempts only (the Block 3.6 verification attempts): the
        attempts of a chat run recover with their run (``recover_runs``), under
        the run's lock and heartbeat protocol.
        """
        async with self._sessions() as session, session.begin():
            released = 0
            for reservation_id in await expire_unclaimed(session, limit):
                result = await release_reservation(session, reservation_id)
                released += result is SettlementResult.RELEASED
            recovered = await recover_executing(
                session, grace_seconds=int(STALE_GRACE.total_seconds()), limit=limit
            )
            for row in recovered:
                await recover_reservation(
                    session, row.reservation_id, row.reserved_micro_usd
                )
                await record_llm_usage(session, _recovery_usage(row))
        return RecoveryReport(released=released, recovered=len(recovered))

    async def recover_runs(
        self,
        *,
        limit: int = 50,
        run_id: uuid.UUID | None = None,
        conversation_id: uuid.UUID | None = None,
    ) -> RunRecoveryReport:
        """Recover stale chat runs (ADR-0009 D14, I10; Task 3.8.4); bounded.

        A run is stale only if it is ``admitted`` or ``streaming``, the database
        clock is past its deadline plus 5 minutes and its heartbeat is older than
        60 seconds (a never-started run has none). Each run is recovered in its
        own transaction, which first re-checks all three conditions under the run
        lock (``SKIP LOCKED``: a run another transaction holds is skipped).
        ``run_id`` and ``conversation_id`` narrow the candidates (the lazy
        triggers). A persistence failure rolls the run's transaction back whole
        and propagates; nothing is ever sent to a provider.
        """
        async with self._sessions() as session:
            candidates = await stale_run_ids(
                session,
                grace_seconds=int(STALE_GRACE.total_seconds()),
                heartbeat_seconds=int(HEARTBEAT_STALE.total_seconds()),
                limit=limit,
                run_id=run_id,
                conversation_id=conversation_id,
            )
        runs = released = recovered = 0
        for candidate in candidates:
            async with self._sessions() as session, session.begin():
                outcome = await self._recover_run(session, candidate)
            if outcome is not None:
                runs += 1
                released += outcome[0]
                recovered += outcome[1]
        return RunRecoveryReport(runs=runs, released=released, recovered=recovered)

    async def _recover_run(
        self, session: AsyncSession, run_id: uuid.UUID
    ) -> tuple[int, int] | None:
        """One stale run, in the caller's transaction: run lock first, then its
        attempts, then the ledger (the lock order of every other writer)."""
        if not await lock_stale_run(
            session,
            run_id,
            grace_seconds=int(STALE_GRACE.total_seconds()),
            heartbeat_seconds=int(HEARTBEAT_STALE.total_seconds()),
        ):
            return None  # fresh, terminal, or held by another transaction
        released = 0
        # Never claimed: no request was or will be sent (the run is terminal now).
        for reservation_id in await expire_unclaimed_for_run(session, run_id):
            result = await release_reservation(session, reservation_id)
            released += result is SettlementResult.RELEASED
        # Claimed and unfinished: possibly executed, settled as estimated. An
        # attempt that already finished is not touched, so nothing is charged
        # again; a run between attempts simply has none open.
        recovered = await recover_executing_for_run(session, run_id)
        for row in recovered:
            await recover_reservation(
                session, row.reservation_id, row.reserved_micro_usd
            )
            await record_llm_usage(session, _recovery_usage(row))
        # No assistant message and no usage are invented.
        await finish_run(session, run_id, status="failed", terminal_code="interrupted")
        return released, len(recovered)


def _require_open_run(run_id: uuid.UUID) -> AdmissionPrelude:
    """A retry may be authorized only for an active run inside its deadline."""

    async def prelude(session: AsyncSession, attempt: AdmittedAttempt) -> None:
        state = await lock_open_run(session, run_id)
        if state != "open":
            raise AdmissionRefusedError(
                "deadline_exceeded" if state == "expired" else "run_not_active"
            )

    return prelude


def _recovery_usage(row: Any) -> UsageRecord:
    return UsageRecord(
        source="recovery",
        attempt_id=row.id,
        run_id=row.run_id,
        attempt_number=row.attempt_number,
        reservation_id=row.reservation_id,
        principal_kind=row.principal_kind,
        model_key=row.model_key,
        registry_version=row.registry_version,
        pricing_version=row.pricing_version,
        outcome="recovered",
        execution=ExecutionEvidence.POSSIBLY_EXECUTED.value,
        error_code=None,
        usage_basis=UsageBasis.MISSING.value,
        tokens=None,
        usage_flags=(),
        unknown_usage_fields=(),
        estimated_input_tokens=row.estimated_input_tokens,
        max_output_tokens=row.max_output_tokens,
        reserved_micro_usd=row.reserved_micro_usd,
        calculated_micro_usd=None,
        observed_micro_usd=None,
        charge_micro_usd=row.reserved_micro_usd,
        cost_basis=CostBasis.ESTIMATED_UNCONFIRMED.value,
        accounting_flags=(),
        provider_request_id=None,
        latency_ms=None,
        first_delta_ms=None,
        routing=row.routing,
    )


def _interrupted(observed: TokenUsage | None) -> AttemptOutcome:
    """Possibly executed; observed usage is partial, never final."""
    return AttemptOutcome(
        status=OutcomeStatus.FAILED,
        execution=ExecutionEvidence.POSSIBLY_EXECUTED,
        usage_basis=UsageBasis.PARTIAL if observed else UsageBasis.MISSING,
        usage=observed,
    )


def _not_sent() -> AttemptOutcome:
    """A refused grant: claimed, but no provider request was made."""
    return AttemptOutcome(
        status=OutcomeStatus.FAILED,
        execution=ExecutionEvidence.NOT_SENT,
        usage_basis=UsageBasis.MISSING,
        usage=None,
    )


def _row(attempt: AdmittedAttempt) -> AttemptRow:
    return AttemptRow(
        id=attempt.attempt_id,
        run_id=attempt.run_id,
        attempt_number=attempt.attempt_number,
        principal_kind=attempt.principal_kind.value,
        principal_id=attempt.principal_id,
        model_key=attempt.model_key,
        registry_version=attempt.registry_version,
        pricing_version=attempt.pricing_version,
        reservation_id=attempt.reservation_id,
        reserved_micro_usd=attempt.reserved_micro_usd,
        estimated_input_tokens=attempt.estimated_input_tokens,
        max_output_tokens=attempt.max_output_tokens,
        deadline_at=attempt.deadline_at,
        routing=_routing_record(attempt.routing),
    )


async def _settle(session: AsyncSession, cost: AttemptCostRecord) -> None:
    if cost.cost_basis is CostBasis.NOT_EXECUTED:
        await release_reservation(session, cost.reservation_id)
        return
    await settle_reservation(
        session,
        cost.reservation_id,
        amount_micro_usd=cost.charge_micro_usd,
        basis=(
            SettlementBasis.PROVIDER_REPORTED
            if cost.cost_basis is CostBasis.PROVIDER_REPORTED
            else SettlementBasis.ESTIMATED_UNCONFIRMED
        ),
    )


def _usage_record(
    attempt: AdmittedAttempt, cost: AttemptCostRecord, source: str, label: str
) -> UsageRecord:
    usage = cost.usage
    observed = (
        cost.usage_cost.micro_usd
        if cost.usage_cost is not None and cost.calculated_micro_usd is None
        else None
    )
    return UsageRecord(
        source=source,
        attempt_id=attempt.attempt_id,
        run_id=attempt.run_id,
        attempt_number=attempt.attempt_number,
        reservation_id=attempt.reservation_id,
        principal_kind=attempt.principal_kind.value,
        model_key=cost.model_key,
        registry_version=cost.registry_version,
        pricing_version=cost.pricing_version,
        outcome=label,
        execution=cost.execution.value,
        error_code=cost.error_code.value if cost.error_code else None,
        usage_basis=cost.usage_basis.value,
        tokens=(
            None
            if usage is None
            else (
                usage.input_tokens,
                usage.cached_input_tokens,
                usage.cache_write_tokens,
                usage.cache_write_extended_tokens,
                usage.output_tokens,
                usage.reasoning_tokens,
            )
        ),
        usage_flags=tuple(flag.value for flag in cost.usage_flags),
        unknown_usage_fields=tuple(
            name[:128] for name in (usage.unknown_fields if usage else ())
        ),
        estimated_input_tokens=cost.estimated_input_tokens,
        max_output_tokens=cost.max_output_tokens,
        reserved_micro_usd=cost.reserved_micro_usd,
        calculated_micro_usd=cost.calculated_micro_usd,
        observed_micro_usd=observed,
        charge_micro_usd=cost.charge_micro_usd,
        cost_basis=cost.cost_basis.value,
        accounting_flags=tuple(flag.value for flag in cost.flags),
        provider_request_id=_safe_request_id(cost.provider_request_id),
        latency_ms=cost.latency_ms,
        first_delta_ms=cost.first_delta_ms,
        routing=_routing_record(attempt.routing),
    )


async def _retry_once(operation: Callable[[], Awaitable[None]]) -> None:
    """Run a finalization transaction; retry once on a database error (D9)."""
    try:
        await operation()
    except DBAPIError:
        await operation()
