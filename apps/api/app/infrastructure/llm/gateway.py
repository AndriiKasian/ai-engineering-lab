"""LLM Gateway: grant revalidation and provider-independent execution (Block 3.3).

ADR-0009 D1: the gateway executes only what it is handed. Before each provider
request it revalidates the ``ExecutionGrant`` against the Model Registry (pure,
no database access) and refuses a second execution of the same attempt within
the process. It never changes the model or provider, never retries and decides
no user-specific quota or budget. Retries, reservations and settlement belong to
the application (Blocks 3.6 and 3.8).

During execution it enforces the attempt deadline and the first-delta and idle
timeouts (D8), measures latency, validates structured output (D18) and makes
sure every attempt ends with exactly one ``AttemptFinished`` event. Cancellation
of the consuming task, or closing the stream early, closes the provider stream;
that is not evidence that remote execution or billing stopped (D14).
"""

import asyncio
import logging
import time
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Mapping
from dataclasses import replace
from datetime import UTC, datetime
from typing import Protocol
from uuid import UUID

from pydantic import ValidationError

from app.infrastructure.llm.accounting import estimate_input_tokens
from app.infrastructure.llm.contracts import (
    DATA_CLASS_FOR_PRINCIPAL,
    AdapterEvent,
    AttemptFinished,
    AttemptOutcome,
    AttemptTimeouts,
    DataClass,
    ExecutionEvidence,
    ExecutionGrant,
    GatewayEvent,
    GatewayRefusalError,
    LLMRequest,
    OutcomeStatus,
    ProviderAccepted,
    ProviderActivity,
    ProviderErrorCode,
    RefusalCode,
    TextDelta,
    TokenUsage,
    UsageBasis,
    UsageObserved,
)
from app.infrastructure.llm.registry import (
    CapabilityStatus,
    ModelEntry,
    ModelRegistry,
    PrincipalKind,
    Provider,
    ReasoningSetting,
    UnknownModelError,
    worst_case_cost_micro_usd,
)

_logger = logging.getLogger(__name__)

# D5: estimated input plus maximum output must stay within 90% of the window.
_CONTEXT_NUMERATOR = 9
_CONTEXT_DENOMINATOR = 10


class ProviderAdapter(Protocol):
    """One provider's native-SDK execution of a revalidated grant.

    ``stream`` yields at most one ``ProviderAccepted``, any number of
    ``TextDelta``, ``UsageObserved`` and ``ProviderActivity`` events, and then
    exactly one ``AttemptFinished``. Provider failures become a failed outcome,
    never an exception (the gateway still contains any exception that
    escapes). Closing the iterator closes the provider stream.
    """

    @property
    def provider(self) -> Provider: ...

    def stream(
        self, grant: ExecutionGrant, entry: ModelEntry, request: LLMRequest
    ) -> AsyncIterator[AdapterEvent]: ...


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _check_grant_types(grant: object, request: object) -> None:
    """Untrusted shapes never reach the eligibility checks (fail closed)."""
    if not isinstance(grant, ExecutionGrant) or not isinstance(request, LLMRequest):
        raise GatewayRefusalError(RefusalCode.INVALID_GRANT)
    valid = (
        isinstance(grant.attempt_id, UUID)
        and isinstance(grant.reservation_id, UUID)
        # Exact enum members: a plain string such as "private" is rejected.
        and isinstance(grant.principal_kind, PrincipalKind)
        and isinstance(grant.data_class, DataClass)
        and isinstance(grant.provider, Provider)
        and isinstance(grant.reasoning, ReasoningSetting)
        and isinstance(grant.timeouts, AttemptTimeouts)
        and isinstance(grant.deadline_at, datetime)
        and grant.deadline_at.tzinfo is not None
        and isinstance(grant.claimed_at, datetime)
        and all(
            isinstance(value, str)
            for value in (
                grant.model_key,
                grant.model_id,
                grant.registry_version,
                grant.pricing_version,
            )
        )
        and (
            grant.structured_output_name is None
            or isinstance(grant.structured_output_name, str)
        )
        and _is_int(grant.reserved_micro_usd)
        and grant.reserved_micro_usd >= 0
        and _is_int(grant.max_output_tokens)
        and grant.max_output_tokens >= 1
        and _is_int(grant.estimated_input_tokens)
        and grant.estimated_input_tokens >= 0
    )
    if not valid:
        raise GatewayRefusalError(RefusalCode.INVALID_GRANT)
    if grant.data_class is not DATA_CLASS_FOR_PRINCIPAL[grant.principal_kind]:
        raise GatewayRefusalError(RefusalCode.INVALID_GRANT)


def revalidate_grant(
    grant: ExecutionGrant,
    request: LLMRequest,
    registry: ModelRegistry,
    now: datetime,
) -> ModelEntry:
    """Check a grant against the registry immediately before execution.

    Pure: no I/O. Returns the registry entry, or raises ``GatewayRefusalError`` with
    the first failed rule (ADR-0009 D1 gateway revalidation, D5 context check).
    """
    _check_grant_types(grant, request)
    if grant.deadline_at <= now:
        raise GatewayRefusalError(RefusalCode.DEADLINE_EXCEEDED)

    try:
        entry = registry.get(grant.model_key)
    except UnknownModelError:
        raise GatewayRefusalError(RefusalCode.MODEL_NOT_ALLOWED) from None
    spec, policy = entry.spec, entry.policy
    if (
        grant.registry_version != registry.version
        or grant.provider is not spec.provider
        or grant.model_id != spec.provider_model_id
    ):
        raise GatewayRefusalError(RefusalCode.GRANT_MISMATCH)

    if not policy.execution_enabled:
        raise GatewayRefusalError(RefusalCode.MODEL_NOT_ENABLED)
    cap = policy.max_output_tokens_for(grant.principal_kind)
    if cap is None:
        raise GatewayRefusalError(RefusalCode.MODEL_NOT_ALLOWED)
    if grant.data_class is DataClass.PRIVATE and not policy.private_data_approved:
        raise GatewayRefusalError(RefusalCode.PROVIDER_NOT_APPROVED_FOR_DATA)

    # Every attempt streams; "unverified" counts as absent.
    structured = request.structured_output
    if spec.capabilities.streaming is not CapabilityStatus.SUPPORTED or (
        structured is not None
        and spec.capabilities.structured_output is not CapabilityStatus.SUPPORTED
    ):
        raise GatewayRefusalError(RefusalCode.CAPABILITY_MISSING)
    requested_name = structured.name if structured is not None else None
    if grant.structured_output_name != requested_name:
        raise GatewayRefusalError(RefusalCode.GRANT_MISMATCH)
    if grant.reasoning != policy.reasoning:
        raise GatewayRefusalError(RefusalCode.GRANT_MISMATCH)

    if grant.max_output_tokens > min(cap, spec.max_output_tokens):
        raise GatewayRefusalError(RefusalCode.OUTPUT_LIMIT_EXCEEDED)
    if estimate_input_tokens(request, spec.provider) > grant.estimated_input_tokens:
        raise GatewayRefusalError(RefusalCode.ESTIMATE_BELOW_REQUEST)
    if grant.estimated_input_tokens > spec.max_input_tokens or (
        (grant.estimated_input_tokens + grant.max_output_tokens) * _CONTEXT_DENOMINATOR
        > spec.context_window_tokens * _CONTEXT_NUMERATOR
    ):
        raise GatewayRefusalError(RefusalCode.CONTEXT_EXCEEDED)

    try:
        price_set = entry.price_set_on(now.astimezone(UTC).date())
    except LookupError:
        raise GatewayRefusalError(RefusalCode.GRANT_MISMATCH) from None
    if grant.pricing_version != price_set.pricing_version:
        raise GatewayRefusalError(RefusalCode.GRANT_MISMATCH)
    worst_case = worst_case_cost_micro_usd(
        price_set, grant.estimated_input_tokens, grant.max_output_tokens
    )
    if worst_case > grant.reserved_micro_usd:
        raise GatewayRefusalError(RefusalCode.RESERVATION_INSUFFICIENT)
    return entry


def _utc_now() -> datetime:
    return datetime.now(UTC)


class LLMGateway:
    """Executes revalidated grants through the configured provider adapters."""

    def __init__(
        self,
        registry: ModelRegistry,
        adapters: Mapping[Provider, ProviderAdapter],
        *,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        for provider, adapter in adapters.items():
            if adapter.provider is not provider:
                raise ValueError("adapter registered under the wrong provider")
        self._registry = registry
        self._adapters = dict(adapters)
        self._clock = clock
        # Second, in-process single-use guard (D1); the database claim is
        # authoritative. Attempt ID -> deadline. An entry is pruned once its
        # deadline has passed: revalidation refuses that grant anyway, so the
        # set holds only attempts that could still run.
        self._executed: dict[UUID, datetime] = {}

    def stream(
        self, grant: ExecutionGrant, request: LLMRequest
    ) -> AsyncGenerator[GatewayEvent]:
        """Revalidate now, then return the attempt's event stream.

        Raises ``GatewayRefusalError`` before any provider request. The caller must
        consume the stream to its ``AttemptFinished`` event or close it
        (``contextlib.aclosing``); closing or cancelling closes the provider
        stream and produces no outcome (the application settles conservatively).

        The absolute deadline is fixed here, so a delay before the stream is
        first read never extends it.
        """
        now = self._clock()
        entry = revalidate_grant(grant, request, self._registry, now)
        self._executed = {
            attempt: deadline
            for attempt, deadline in self._executed.items()
            if deadline > now
        }
        if grant.attempt_id in self._executed:
            raise GatewayRefusalError(RefusalCode.GRANT_ALREADY_USED)
        adapter = self._adapters.get(grant.provider)
        if adapter is None:
            raise GatewayRefusalError(RefusalCode.PROVIDER_NOT_CONFIGURED)
        self._executed[grant.attempt_id] = grant.deadline_at
        # Monotonic clock (the asyncio event loop's default time source).
        deadline = time.monotonic() + (grant.deadline_at - now).total_seconds()
        return self._run(adapter, grant, entry, request, deadline)

    async def _run(
        self,
        adapter: ProviderAdapter,
        grant: ExecutionGrant,
        entry: ModelEntry,
        request: LLMRequest,
        deadline: float,
    ) -> AsyncGenerator[GatewayEvent]:
        started = time.monotonic()
        first_delta_deadline = started + grant.timeouts.first_delta_seconds
        first_delta_at: float | None = None
        request_id: str | None = None
        observed: TokenUsage | None = None

        def elapsed_ms(at: float | None) -> int | None:
            return None if at is None else int((at - started) * 1000)

        def failure(
            code: ProviderErrorCode,
            execution: ExecutionEvidence = ExecutionEvidence.POSSIBLY_EXECUTED,
        ) -> AttemptFinished:
            return AttemptFinished(
                AttemptOutcome(
                    status=OutcomeStatus.FAILED,
                    execution=execution,
                    usage_basis=(
                        UsageBasis.PARTIAL if observed else UsageBasis.MISSING
                    ),
                    usage=observed,
                    error_code=code,
                    provider_request_id=request_id,
                    latency_ms=elapsed_ms(time.monotonic()),
                    first_delta_ms=elapsed_ms(first_delta_at),
                )
            )

        if started >= deadline:
            # The deadline passed before the stream was read: the adapter is
            # never started, so nothing was sent.
            finished = failure(
                ProviderErrorCode.DEADLINE_EXCEEDED, ExecutionEvidence.NOT_SENT
            )
            _log_outcome(grant, finished.outcome)
            yield finished
            return

        loop = asyncio.get_running_loop()
        # Convert the monotonic deadlines to event-loop time once.
        offset = loop.time() - time.monotonic()
        events = adapter.stream(grant, entry, request)
        try:
            while True:
                now = time.monotonic()
                bound = now + grant.timeouts.idle_seconds
                if first_delta_at is None:
                    bound = min(bound, first_delta_deadline)
                deadline_bound = deadline <= bound
                bound = min(bound, deadline)
                timer = asyncio.timeout_at(bound + offset)
                try:
                    async with timer:
                        event = await anext(events)
                except StopAsyncIteration:
                    finished = failure(ProviderErrorCode.STREAM_INTERRUPTED)
                except TimeoutError as exc:
                    if not timer.expired():  # raised by the adapter, not the timer
                        _log_contained(grant, exc)
                        finished = failure(ProviderErrorCode.PROVIDER_ERROR)
                    else:
                        finished = failure(
                            ProviderErrorCode.DEADLINE_EXCEEDED
                            if deadline_bound
                            else ProviderErrorCode.TIMEOUT
                        )
                except Exception as exc:
                    # A non-SDK failure escaped the adapter: still one safe,
                    # possibly-executed outcome. The exception is not kept.
                    _log_contained(grant, exc)
                    finished = failure(ProviderErrorCode.PROVIDER_ERROR)
                else:
                    if isinstance(event, ProviderActivity):
                        continue
                    if isinstance(event, ProviderAccepted):
                        request_id = event.provider_request_id
                        yield event
                        continue
                    if isinstance(event, UsageObserved):
                        observed = event.usage
                        yield event
                        continue
                    if isinstance(event, TextDelta):
                        if first_delta_at is None:
                            first_delta_at = time.monotonic()
                        yield event
                        continue
                    finished = AttemptFinished(
                        self._finalize(
                            event.outcome,
                            request,
                            latency_ms=elapsed_ms(time.monotonic()),
                            first_delta_ms=elapsed_ms(first_delta_at),
                        )
                    )
                _log_outcome(grant, finished.outcome)
                yield finished
                return
        finally:
            aclose = getattr(events, "aclose", None)
            if aclose is not None:
                try:
                    await aclose()
                except Exception:
                    _logger.warning(
                        "llm adapter close failed attempt_id=%s", grant.attempt_id
                    )

    @staticmethod
    def _finalize(
        outcome: AttemptOutcome,
        request: LLMRequest,
        *,
        latency_ms: int | None,
        first_delta_ms: int | None,
    ) -> AttemptOutcome:
        outcome = replace(outcome, latency_ms=latency_ms, first_delta_ms=first_delta_ms)
        structured = request.structured_output
        if (
            structured is None
            or outcome.status is not OutcomeStatus.COMPLETED
            or outcome.refusal is not None
        ):
            return outcome
        try:
            parsed = structured.model.model_validate_json(outcome.text)
        except ValidationError:
            # The validation error quotes model output; it is never kept.
            return replace(
                outcome,
                status=OutcomeStatus.FAILED,
                error_code=ProviderErrorCode.STRUCTURED_OUTPUT_INVALID,
            )
        return replace(outcome, structured=parsed)


def _log_contained(grant: ExecutionGrant, exc: BaseException) -> None:
    """An exception that escaped an adapter: its type only, never its text."""
    _logger.error(
        "llm adapter raised attempt_id=%s model=%s error_type=%s",
        grant.attempt_id,
        grant.model_key,
        type(exc).__name__,
    )


def _log_outcome(grant: ExecutionGrant, outcome: AttemptOutcome) -> None:
    """Identifiers, codes and counts only: never content or provider messages."""
    _logger.info(
        "llm attempt finished attempt_id=%s model=%s status=%s code=%s "
        "usage=%s request_id=%s latency_ms=%s",
        grant.attempt_id,
        grant.model_key,
        outcome.status.value,
        outcome.error_code.value if outcome.error_code else None,
        outcome.usage_basis.value,
        outcome.provider_request_id,
        outcome.latency_ms,
    )
