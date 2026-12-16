"""Quota policies and atomic quota enforcement (Block 2.6; ADR-0008 D6).

Identity owns quota policies and quota state (Architecture §7, §11.3). This
module enforces fixed-window counters persisted in PostgreSQL, so quota state is
shared by all processes and survives restarts.

Scopes (a closed set) and their subjects; the subject always comes from the
server-side principal, never from the caller:

- ``private_user``: the internal user ID of a ``PrivatePrincipal``;
- ``demo_session``: the session ID of a ``DemoPrincipal``;
- ``demo_global``: shared by every demo session (nil UUID);
- ``demo_issuance``: shared by every anonymous caller that starts a demo
  session (nil UUID). No caller-controlled value, and no client IP address, is
  part of the key, so creating more sessions or varying request data cannot
  bypass it.

Private and demo policies are separate types: ``consume_private_quota`` accepts
only a ``PrivatePrincipal`` with a ``PrivateQuotaPolicy`` and counts only
``private_user``; ``consume_demo_quota`` accepts only a ``DemoPrincipal`` with a
``DemoQuotaPolicy`` and always counts both ``demo_session`` and ``demo_global``.

Algorithm: fixed windows aligned on the database clock (``date_bin`` from the
Unix epoch, so daily windows start at 00:00 UTC). One admission consumes every
applicable limit in one caller-owned transaction, in a fixed key order
(``_ORDER``) that reduces the risk of deadlocks between admissions; it does not
rule out every possible deadlock, which PostgreSQL then resolves by aborting one
transaction (a database error, so the request fails closed). A limit that would
be exceeded raises ``QuotaExceededError``; the caller's transaction must then roll
back, which undoes the consumption of every other limit of the admission.
Rejected attempts consume nothing.

Known limitation: a fixed window admits up to twice its limit within a period of
one window length that spans a window boundary (the end of one window and the
start of the next).

Session-lifetime limits (Block 3.6; ADR-0009 D11): ``SessionLifetimeLimit`` on a
``DemoQuotaPolicy`` counts per demo session in one window anchored at the
session's creation and as long as its lifetime, so it never resets during a
session (an epoch-aligned window could roll over mid-session). A policy may not
also have an epoch-aligned per-session limit with the same action and window
length, which could share the anchored counter row.

Rejection accounting: after the rollback, ``record_quota_rejection`` counts the
attempt on the exact counter and window that rejected it (preserved in
``QuotaExceededError``, so a window rollover in between cannot attribute it to
another window) and writes a ``quota.exceeded`` audit record only for the first
rejection of that counter window. The rejection count is an atomic upsert, so
concurrent rejections produce exactly one audit record per counter window; the
audit table cannot grow without bound from repeated rejections, but each
rejected request still costs database work.

These functions run in the caller's session and never commit, roll back or
close it. Monetary budgets, token accounting and reservation with later
reconciliation are Stage 3; application admission will compose these
mechanisms before provider execution. Nothing is logged here.
"""

import enum
import re
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.telemetry import (
    SecurityEvent,
    SubjectKind,
    record_security_event,
)
from app.modules.identity.infrastructure.models import (
    QUOTA_ACTION_MAX_LENGTH,
    QUOTA_ACTION_PATTERN,
    QUOTA_MAX_WINDOW_SECONDS,
    QUOTA_SHARED_SUBJECT,
)
from app.modules.identity.infrastructure.quota_counters import (
    CounterKey,
    add_rejection,
    current_window_start,
    seconds_until_window_end,
    try_consume,
)
from app.modules.identity.principals import (
    DEMO_SESSION_LIFETIME,
    DemoPrincipal,
    PrivatePrincipal,
)

# ``used + amount`` stays within PostgreSQL's ``integer`` for any accepted values.
MAX_QUOTA_LIMIT: Final = 1_000_000_000
MAX_QUOTA_WINDOW: Final = timedelta(seconds=QUOTA_MAX_WINDOW_SECONDS)
QUOTA_EXCEEDED_EVENT: Final = "quota.exceeded"
_ACTION: Final = re.compile(QUOTA_ACTION_PATTERN, re.ASCII)


class QuotaScope(enum.StrEnum):
    """Whose consumption a counter measures."""

    PRIVATE_USER = "private_user"
    DEMO_SESSION = "demo_session"
    DEMO_GLOBAL = "demo_global"
    DEMO_ISSUANCE = "demo_issuance"


# Fixed acquisition order of counters within one admission.
_ORDER: Final = {scope: index for index, scope in enumerate(QuotaScope)}


def _require_positive_int(value: object, maximum: int, name: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise TypeError(f"{name} must be an integer")
    if not 1 <= value <= maximum:
        raise ValueError(f"{name} must be between 1 and {maximum}")
    return value


@dataclass(frozen=True, slots=True)
class QuotaLimit:
    """At most ``limit`` units of ``action`` per fixed window of ``window``."""

    action: str
    limit: int
    window: timedelta

    def __post_init__(self) -> None:
        if (
            not isinstance(self.action, str)
            or len(self.action) > QUOTA_ACTION_MAX_LENGTH
            or _ACTION.match(self.action) is None
        ):
            raise ValueError("action must be a lowercase identifier")
        _require_positive_int(self.limit, MAX_QUOTA_LIMIT, "limit")
        if not isinstance(self.window, timedelta):
            raise TypeError("window must be a timedelta")
        if self.window % timedelta(seconds=1) or not (
            timedelta(seconds=1) <= self.window <= MAX_QUOTA_WINDOW
        ):
            raise ValueError(
                "window must be whole seconds between 1 second and 31 days"
            )

    @property
    def window_seconds(self) -> int:
        return int(self.window.total_seconds())


def _limits(limits: Iterable[QuotaLimit], name: str) -> tuple[QuotaLimit, ...]:
    result = tuple(limits)
    if not result:
        raise ValueError(f"{name} needs at least one limit")
    if not all(isinstance(limit, QuotaLimit) for limit in result):
        raise TypeError(f"{name} must contain QuotaLimit values")
    keys = {(limit.action, limit.window_seconds) for limit in result}
    if len(keys) != len(result):
        raise ValueError(f"{name} has two limits for one action and window")
    return result


@dataclass(frozen=True, slots=True)
class PrivateQuotaPolicy:
    """Limits per private user."""

    per_user: tuple[QuotaLimit, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "per_user", _limits(self.per_user, "per_user"))


@dataclass(frozen=True, slots=True)
class SessionLifetimeLimit:
    """At most ``limit`` units of ``action`` during one demo session's lifetime."""

    action: str
    limit: int

    def __post_init__(self) -> None:
        QuotaLimit(self.action, self.limit, DEMO_SESSION_LIFETIME)  # same rules


@dataclass(frozen=True, slots=True)
class DemoQuotaPolicy:
    """Limits per demo session and shared by all demo sessions; both required.

    ``per_session_lifetime`` limits are anchored at the session's creation.
    """

    per_session: tuple[QuotaLimit, ...]
    demo_wide: tuple[QuotaLimit, ...]
    per_session_lifetime: tuple[SessionLifetimeLimit, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "per_session", _limits(self.per_session, "per_session")
        )
        object.__setattr__(self, "demo_wide", _limits(self.demo_wide, "demo_wide"))
        lifetime = tuple(self.per_session_lifetime)
        if not all(isinstance(limit, SessionLifetimeLimit) for limit in lifetime):
            raise TypeError("per_session_lifetime must contain SessionLifetimeLimit")
        actions = [limit.action for limit in lifetime]
        if len(set(actions)) != len(actions):
            raise ValueError("per_session_lifetime has two limits for one action")
        seconds = int(DEMO_SESSION_LIFETIME.total_seconds())
        if any(
            limit.action in actions and limit.window_seconds == seconds
            for limit in self.per_session
        ):
            raise ValueError("a per-session limit would share the lifetime counter")
        object.__setattr__(self, "per_session_lifetime", lifetime)


@dataclass(frozen=True, slots=True)
class _Requester:
    kind: SubjectKind
    subject_id: uuid.UUID | None


class QuotaExceededError(Exception):
    """A limit would be exceeded; the caller's transaction must roll back.

    ``retry_after`` is the number of whole seconds until the exceeded window
    ends (database clock, at least 1). It is a hint: another limit may still
    apply then, and an amount larger than the limit is never admitted.
    """

    def __init__(
        self, counter: CounterKey, requester: _Requester, retry_after: int
    ) -> None:
        super().__init__("Quota exceeded")
        self.retry_after = retry_after
        self._counter = counter
        self._requester = requester

    @property
    def scope(self) -> QuotaScope:
        return QuotaScope(self._counter.scope)

    @property
    def action(self) -> str:
        return self._counter.action


async def _consume(
    session: AsyncSession,
    entries: list[tuple[QuotaScope, uuid.UUID, QuotaLimit]],
    requester: _Requester,
    amount: int,
    anchored: Iterable[tuple[uuid.UUID, QuotaLimit, datetime]] = (),
) -> None:
    _require_positive_int(amount, MAX_QUOTA_LIMIT, "amount")
    ordered = sorted(
        entries,
        key=lambda entry: (
            _ORDER[entry[0]],
            str(entry[1]),
            entry[2].action,
            entry[2].window_seconds,
        ),
    )
    anchored_keys = [
        (QuotaScope.DEMO_SESSION, subject, limit, start)
        for subject, limit, start in anchored
    ]
    for scope, subject, limit, start in [
        (scope, subject, limit, None) for scope, subject, limit in ordered
    ] + anchored_keys:
        window_start = (
            start
            if start is not None
            else await current_window_start(session, limit.window_seconds)
        )
        key = CounterKey(
            scope=scope.value,
            subject=subject,
            action=limit.action,
            window_seconds=limit.window_seconds,
            window_start=window_start,
        )
        if not await try_consume(session, key, amount=amount, limit=limit.limit):
            retry_after = await seconds_until_window_end(session, key)
            raise QuotaExceededError(key, requester, retry_after)


async def consume_private_quota(
    session: AsyncSession,
    principal: PrivatePrincipal,
    policy: PrivateQuotaPolicy,
    amount: int = 1,
) -> None:
    """Consume ``amount`` from every per-user limit, or raise ``QuotaExceededError``."""
    if not isinstance(principal, PrivatePrincipal):
        raise TypeError("A private quota needs a PrivatePrincipal")
    if not isinstance(policy, PrivateQuotaPolicy):
        raise TypeError("A private quota needs a PrivateQuotaPolicy")
    entries = [
        (QuotaScope.PRIVATE_USER, principal.user_id, limit) for limit in policy.per_user
    ]
    requester = _Requester(SubjectKind.PRIVATE_USER, principal.user_id)
    await _consume(session, entries, requester, amount)


async def consume_demo_quota(
    session: AsyncSession,
    principal: DemoPrincipal,
    policy: DemoQuotaPolicy,
    amount: int = 1,
) -> None:
    """Consume ``amount`` per session and demo-wide, or raise ``QuotaExceededError``."""
    if not isinstance(principal, DemoPrincipal):
        raise TypeError("A demo quota needs a DemoPrincipal")
    if not isinstance(policy, DemoQuotaPolicy):
        raise TypeError("A demo quota needs a DemoQuotaPolicy")
    entries = [
        (QuotaScope.DEMO_SESSION, principal.session_id, limit)
        for limit in policy.per_session
    ] + [
        (QuotaScope.DEMO_GLOBAL, QUOTA_SHARED_SUBJECT, limit)
        for limit in policy.demo_wide
    ]
    requester = _Requester(SubjectKind.DEMO_SESSION, principal.session_id)
    started = principal.expires_at - DEMO_SESSION_LIFETIME
    anchored = [
        (
            principal.session_id,
            QuotaLimit(limit.action, limit.limit, DEMO_SESSION_LIFETIME),
            started,
        )
        for limit in policy.per_session_lifetime
    ]
    await _consume(session, entries, requester, amount, anchored)


async def consume_demo_issuance_quota(
    session: AsyncSession, limits: Iterable[QuotaLimit]
) -> None:
    """Consume one anonymous demo session issuance from the shared limits."""
    entries = [
        (QuotaScope.DEMO_ISSUANCE, QUOTA_SHARED_SUBJECT, limit)
        for limit in _limits(limits, "demo issuance limits")
    ]
    await _consume(session, entries, _Requester(SubjectKind.ANONYMOUS, None), 1)


async def record_quota_rejection(
    session: AsyncSession, exceeded: QuotaExceededError
) -> None:
    """Count a rejection; audit only the first one of its counter window.

    Run in a new transaction after the rejected admission rolled back.
    """
    counter = exceeded._counter
    if await add_rejection(session, counter) == 1:
        requester = exceeded._requester
        await record_security_event(
            session,
            SecurityEvent(
                event_type=QUOTA_EXCEEDED_EVENT,
                reason_code=f"{counter.scope}.{counter.action}",
                subject_kind=requester.kind,
                subject_id=requester.subject_id,
            ),
        )
