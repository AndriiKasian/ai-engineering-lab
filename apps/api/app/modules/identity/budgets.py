"""Monetary budget policies and the budget ledger (Block 3.6; ADR-0009 D1, D6-D7).

Identity owns monetary budgets next to quotas, but they are separate
mechanisms: quotas count logical runs (``quotas``), budgets hold amounts in
whole micro-USD for each provider attempt. Neither consumes the other.

Scopes and windows (D6):

- ``project_global`` (every attempt), ``demo_global`` (every demo attempt):
  shared, keyed by the nil UUID, one window per UTC day;
- ``private_user``: the internal user ID, one window per UTC day;
- ``demo_session``: the demo session ID, one window anchored at the session's
  creation and lasting its lifetime (never reset during a session).

A private attempt takes ``project_global`` and ``private_user``; a demo attempt
``project_global``, ``demo_global`` and ``demo_session``. Scope rows are always
touched in that fixed order (``_ORDER``), then by key, so concurrent
reservations do not deadlock on each other.

Public contract (D1): ``reserve_budget``, ``settle_reservation``,
``release_reservation``, ``recover_reservation``, ``remaining_budget`` and
``record_budget_rejection``. Every function runs in the caller's session and
never commits, rolls back or closes it.

These are application admission limits, not provider billing guarantees: a
reservation is the worst case for the attempt's estimate, output cap and
standard service terms. A charge above it is settled in full, recorded as
overrun and blocks further admission in the window until it ends (D7).
"""

import enum
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.telemetry import (
    SecurityEvent,
    SubjectKind,
    record_security_event,
)
from app.modules.identity.infrastructure.budget_ledger import (
    WindowDelta,
    WindowKey,
    add_rejection,
    adjust_window,
    current_day_window,
    insert_reservation,
    reconcile_estimated,
    release_reserved,
    reservation_windows,
    seconds_until,
    settle_reserved,
    try_reserve,
    window_total,
)
from app.modules.identity.infrastructure.models import QUOTA_SHARED_SUBJECT
from app.modules.identity.principals import (
    DEMO_SESSION_LIFETIME,
    DemoPrincipal,
    PrivatePrincipal,
)

BUDGET_EXCEEDED_EVENT: Final = "budget.exceeded"
# USD 1,000 per window: far above every development limit, and keeps all sums
# well inside PostgreSQL's ``bigint``.
MAX_BUDGET_LIMIT_MICRO_USD: Final = 1_000_000_000
_DAY: Final = timedelta(days=1)


class BudgetScope(enum.StrEnum):
    PROJECT_GLOBAL = "project_global"
    DEMO_GLOBAL = "demo_global"
    PRIVATE_USER = "private_user"
    DEMO_SESSION = "demo_session"


_ORDER: Final = {scope: index for index, scope in enumerate(BudgetScope)}


class SettlementBasis(enum.StrEnum):
    PROVIDER_REPORTED = "provider_reported"
    ESTIMATED_UNCONFIRMED = "estimated_unconfirmed"


class SettlementResult(enum.StrEnum):
    """What a settlement call changed; ``NO_CHANGE`` makes repeats harmless."""

    SETTLED = "settled"
    SETTLED_ESTIMATED = "settled_estimated"
    RECONCILED = "reconciled"
    RELEASED = "released"
    NO_CHANGE = "no_change"


@dataclass(frozen=True, slots=True)
class BudgetLimits:
    """Development admission limits per window, in micro-USD (D6, configurable)."""

    project_global: int
    private_user: int
    demo_global: int
    demo_session: int

    def __post_init__(self) -> None:
        for value in (
            self.project_global,
            self.private_user,
            self.demo_global,
            self.demo_session,
        ):
            if isinstance(value, bool) or not isinstance(value, int):
                raise TypeError("budget limits must be integers")
            if not 1 <= value <= MAX_BUDGET_LIMIT_MICRO_USD:
                raise ValueError("budget limits must be within 1..1e9 micro-USD")

    def limit(self, scope: BudgetScope) -> int:
        value: int = getattr(self, scope.value)
        return value


Principal = PrivatePrincipal | DemoPrincipal


@dataclass(frozen=True, slots=True)
class _Window:
    scope: BudgetScope
    key: WindowKey
    end_at: datetime


class BudgetExceededError(Exception):
    """A scope cannot hold the amount; the caller's transaction must roll back.

    ``retry_after``: whole seconds until the exceeded window ends (at least 1).
    """

    def __init__(
        self, window: _Window, subject: tuple[SubjectKind, uuid.UUID], retry_after: int
    ) -> None:
        super().__init__("Budget exceeded")
        self.retry_after = retry_after
        self._window = window
        self._subject = subject

    @property
    def scope(self) -> BudgetScope:
        return self._window.scope


def _subject(principal: Principal) -> tuple[SubjectKind, uuid.UUID]:
    if isinstance(principal, PrivatePrincipal):
        return SubjectKind.PRIVATE_USER, principal.user_id
    if isinstance(principal, DemoPrincipal):
        return SubjectKind.DEMO_SESSION, principal.session_id
    raise TypeError("a budget needs a PrivatePrincipal or DemoPrincipal")


async def _windows(session: AsyncSession, principal: Principal) -> list[_Window]:
    """The scope windows of one attempt, in the fixed lock order."""
    _subject(principal)  # type check before any statement
    day = await current_day_window(session)
    shared = QUOTA_SHARED_SUBJECT
    windows = [
        _Window(
            BudgetScope.PROJECT_GLOBAL,
            WindowKey(BudgetScope.PROJECT_GLOBAL.value, shared, day),
            day + _DAY,
        )
    ]
    if isinstance(principal, PrivatePrincipal):
        windows.append(
            _Window(
                BudgetScope.PRIVATE_USER,
                WindowKey(BudgetScope.PRIVATE_USER.value, principal.user_id, day),
                day + _DAY,
            )
        )
    else:
        started = principal.expires_at - DEMO_SESSION_LIFETIME
        windows += [
            _Window(
                BudgetScope.DEMO_GLOBAL,
                WindowKey(BudgetScope.DEMO_GLOBAL.value, shared, day),
                day + _DAY,
            ),
            _Window(
                BudgetScope.DEMO_SESSION,
                WindowKey(
                    BudgetScope.DEMO_SESSION.value, principal.session_id, started
                ),
                principal.expires_at,
            ),
        ]
    return sorted(windows, key=lambda w: (_ORDER[w.scope], str(w.key.scope_key)))


def _require_amount(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")
    if not 0 <= value <= MAX_BUDGET_LIMIT_MICRO_USD:
        raise ValueError(f"{name} must be within 0..1e9 micro-USD")
    return value


async def reserve_budget(
    session: AsyncSession,
    principal: Principal,
    limits: BudgetLimits,
    *,
    reservation_id: uuid.UUID,
    attempt_id: uuid.UUID,
    amount_micro_usd: int,
    expires_at: datetime,
) -> None:
    """Reserve ``amount_micro_usd`` in every scope of the principal, atomically.

    Raises ``BudgetExceededError`` on the first scope that cannot hold it; the
    caller's transaction must roll back, which undoes the other scopes.
    """
    if not isinstance(limits, BudgetLimits):
        raise TypeError("limits must be BudgetLimits")
    amount = _require_amount(amount_micro_usd, "amount_micro_usd")
    subject = _subject(principal)
    windows = await _windows(session, principal)
    for window in windows:
        if not await try_reserve(
            session, window.key, amount=amount, limit=limits.limit(window.scope)
        ):
            retry_after = await seconds_until(session, window.end_at)
            raise BudgetExceededError(window, subject, retry_after)
    await insert_reservation(
        session,
        reservation_id=reservation_id,
        attempt_id=attempt_id,
        principal_kind="private" if subject[0] is SubjectKind.PRIVATE_USER else "demo",
        principal_id=subject[1],
        amount=amount,
        expires_at=expires_at,
        windows=[w.key for w in windows],
    )


def _ordered(windows: list[WindowKey]) -> list[WindowKey]:
    return sorted(
        windows, key=lambda k: (_ORDER[BudgetScope(k.scope)], str(k.scope_key))
    )


async def _adjust(
    session: AsyncSession, reservation_id: uuid.UUID, delta: WindowDelta
) -> None:
    for key in _ordered(await reservation_windows(session, reservation_id)):
        await adjust_window(session, key, delta)


async def settle_reservation(
    session: AsyncSession,
    reservation_id: uuid.UUID,
    *,
    amount_micro_usd: int,
    basis: SettlementBasis,
) -> SettlementResult:
    """Settle a reservation at ``amount_micro_usd``; idempotent (D7).

    - ``reserved`` → ``settled`` (provider-reported) or ``settled_estimated``;
      the amount is charged in full, even above the reservation, and the part
      above it is added to the windows' overrun.
    - ``settled_estimated`` → ``settled`` once, for a provider-reported amount
      arriving late: the original windows move by ``amount - previous``.
    - Anything else changes nothing (``NO_CHANGE``).
    """
    amount = _require_amount(amount_micro_usd, "amount_micro_usd")
    basis = SettlementBasis(basis)
    state = (
        "settled" if basis is SettlementBasis.PROVIDER_REPORTED else "settled_estimated"
    )
    reserved = await settle_reserved(
        session, reservation_id, amount=amount, state=state, basis=basis.value
    )
    if reserved is not None:
        await _adjust(
            session,
            reservation_id,
            WindowDelta(
                reserved=-reserved, settled=amount, overrun=max(0, amount - reserved)
            ),
        )
        return (
            SettlementResult.SETTLED
            if basis is SettlementBasis.PROVIDER_REPORTED
            else SettlementResult.SETTLED_ESTIMATED
        )
    if basis is SettlementBasis.PROVIDER_REPORTED:
        reconciled = await reconcile_estimated(session, reservation_id, amount=amount)
        if reconciled is not None:
            reserved, previous = reconciled
            await _adjust(
                session,
                reservation_id,
                WindowDelta(
                    settled=amount - previous,
                    overrun=max(0, amount - reserved) - max(0, previous - reserved),
                ),
            )
            return SettlementResult.RECONCILED
    return SettlementResult.NO_CHANGE


async def release_reservation(
    session: AsyncSession, reservation_id: uuid.UUID
) -> SettlementResult:
    """``reserved`` → ``released``; only for established non-execution (D8).

    The caller is responsible for the evidence; a settled or recovered
    reservation is never released (``NO_CHANGE``).
    """
    reserved = await release_reserved(session, reservation_id)
    if reserved is None:
        return SettlementResult.NO_CHANGE
    await _adjust(session, reservation_id, WindowDelta(reserved=-reserved))
    return SettlementResult.RELEASED


async def recover_reservation(
    session: AsyncSession, reservation_id: uuid.UUID, reserved_micro_usd: int
) -> SettlementResult:
    """Settle an abandoned reservation as estimated at its full amount (D7, D14)."""
    return await settle_reservation(
        session,
        reservation_id,
        amount_micro_usd=reserved_micro_usd,
        basis=SettlementBasis.ESTIMATED_UNCONFIRMED,
    )


async def remaining_budget(
    session: AsyncSession, principal: Principal, limits: BudgetLimits
) -> dict[BudgetScope, int]:
    """Lock-free snapshot of what each scope could still reserve (may be < 0).

    For ranking only (D13): the reservation remains authoritative.
    """
    result: dict[BudgetScope, int] = {}
    for window in await _windows(session, principal):
        used = await window_total(session, window.key)
        result[window.scope] = limits.limit(window.scope) - used
    return result


async def record_budget_rejection(
    session: AsyncSession, exceeded: BudgetExceededError
) -> None:
    """Count a rejection; audit only the first one of its scope window.

    Run in a new transaction after the rejected admission rolled back.
    """
    window = exceeded._window
    if await add_rejection(session, window.key) == 1:
        kind, subject_id = exceeded._subject
        await record_security_event(
            session,
            SecurityEvent(
                event_type=BUDGET_EXCEEDED_EVENT,
                reason_code=f"budget.{window.scope.value}",
                subject_kind=kind,
                subject_id=subject_id,
            ),
        )
