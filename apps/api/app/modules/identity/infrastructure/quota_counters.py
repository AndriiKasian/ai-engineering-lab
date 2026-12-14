"""Data access for quota counters (Block 2.6).

Statements run in the caller's session and never commit, roll back or close it;
the use case owns the transaction (``app.modules.identity.quotas``). Windows are
aligned on the database clock: ``now()`` is the start time of the current
transaction, so every statement of one admission sees the same instant.

``try_consume`` is one conditional upsert. PostgreSQL serializes concurrent
upserts of the same key on its row (``INSERT ... ON CONFLICT DO UPDATE`` waits
for a concurrent, uncommitted insert or update of that row and then re-checks
the ``WHERE`` condition against the committed value), so concurrent admissions
can never push ``used`` above the limit at ``READ COMMITTED``. The initial
insert is guarded as well: it is an ``INSERT ... SELECT`` that produces no row
when the amount alone exceeds the limit. The statements need ``SELECT``,
``INSERT`` and ``UPDATE`` on the table.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Final

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

_CURRENT_WINDOW: Final = text(
    "SELECT date_bin(:seconds * interval '1 second', now(), "
    "timestamptz '1970-01-01 00:00:00+00') AS window_start"
)
_SECONDS_UNTIL_END: Final = text(
    "SELECT GREATEST(1, CEIL(EXTRACT(EPOCH FROM "
    "(:window_start + :seconds * interval '1 second') - now())))::integer"
)
_TRY_CONSUME: Final = text(
    "INSERT INTO quota_counters "
    "(scope, subject, action, window_seconds, window_start, used, rejected) "
    "SELECT :scope, :subject, :action, :window_seconds, :window_start, :amount, 0 "
    "WHERE :amount <= :limit "
    "ON CONFLICT ON CONSTRAINT pk_quota_counters DO UPDATE "
    "SET used = quota_counters.used + EXCLUDED.used "
    "WHERE quota_counters.used + EXCLUDED.used <= :limit "
    "RETURNING used"
)
_ADD_REJECTION: Final = text(
    "INSERT INTO quota_counters "
    "(scope, subject, action, window_seconds, window_start, used, rejected) "
    "VALUES (:scope, :subject, :action, :window_seconds, :window_start, 0, 1) "
    "ON CONFLICT ON CONSTRAINT pk_quota_counters DO UPDATE "
    # Saturates at the largest ``integer`` instead of failing.
    "SET rejected = LEAST(quota_counters.rejected, 2147483646) + 1 "
    "RETURNING rejected"
)


@dataclass(frozen=True, slots=True)
class CounterKey:
    """One quota key in one window: the identity of a counter row."""

    scope: str
    subject: uuid.UUID
    action: str
    window_seconds: int
    window_start: datetime

    def parameters(self) -> dict[str, object]:
        return {
            "scope": self.scope,
            "subject": self.subject,
            "action": self.action,
            "window_seconds": self.window_seconds,
            "window_start": self.window_start,
        }


async def current_window_start(session: AsyncSession, window_seconds: int) -> datetime:
    """Return the start of the current window of this length (database clock)."""
    result = await session.execute(_CURRENT_WINDOW, {"seconds": window_seconds})
    window_start: datetime = result.scalar_one()
    return window_start


async def seconds_until_window_end(session: AsyncSession, key: CounterKey) -> int:
    """Whole seconds from now until the key's window ends, at least 1."""
    result = await session.execute(
        _SECONDS_UNTIL_END,
        {"window_start": key.window_start, "seconds": key.window_seconds},
    )
    seconds: int = result.scalar_one()
    return seconds


async def try_consume(
    session: AsyncSession, key: CounterKey, *, amount: int, limit: int
) -> bool:
    """Add ``amount`` to the counter if the result stays within ``limit``."""
    result = await session.execute(
        _TRY_CONSUME, {**key.parameters(), "amount": amount, "limit": limit}
    )
    return result.scalar_one_or_none() is not None


async def add_rejection(session: AsyncSession, key: CounterKey) -> int:
    """Count one rejected attempt for the key and return the window's count."""
    result = await session.execute(_ADD_REJECTION, key.parameters())
    rejected: int = result.scalar_one()
    return rejected
