"""Data access for the monetary budget ledger (Block 3.6; ADR-0009 D6-D7).

Statements run in the caller's session and never commit, roll back or close it;
the use case owns the transaction (``app.modules.identity.budgets``).

- **Reservation:** ``try_reserve`` is one conditional upsert per scope window,
  like the quota counters: ``INSERT ... SELECT ... WHERE`` for a new window and
  ``ON CONFLICT DO UPDATE ... WHERE reserved + settled + amount <= limit`` for an
  existing one. PostgreSQL serializes concurrent upserts of the same row and
  re-checks the condition against the committed value, so concurrent
  reservations never exceed a limit at ``READ COMMITTED``.
- **Transitions:** every reservation transition is a state-conditional
  ``UPDATE ... WHERE id = :id AND state = :expected``. Only the caller whose
  update changed the row adjusts the window totals, in the same transaction,
  so a repeated or concurrent transition changes nothing.
- **Windows:** settlement adjusts the windows recorded for the reservation
  (``budget_reservation_scopes``), never "the current window".
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Final

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

_DAY_WINDOW: Final = text(
    "SELECT date_bin(interval '1 day', now(), "
    "timestamptz '1970-01-01 00:00:00+00') AS window_start"
)
_SECONDS_UNTIL: Final = text(
    "SELECT GREATEST(1, CEIL(EXTRACT(EPOCH FROM (:end_at - now()))))::integer"
)
_TRY_RESERVE: Final = text(
    "INSERT INTO budget_windows (scope, scope_key, window_start, "
    "reserved_micro_usd, settled_micro_usd, overrun_micro_usd, rejected) "
    "SELECT :scope, :scope_key, :window_start, :amount, 0, 0, 0 "
    "WHERE :amount <= :limit "
    "ON CONFLICT ON CONSTRAINT pk_budget_windows DO UPDATE "
    "SET reserved_micro_usd = budget_windows.reserved_micro_usd "
    "+ EXCLUDED.reserved_micro_usd "
    "WHERE budget_windows.reserved_micro_usd + budget_windows.settled_micro_usd "
    "+ EXCLUDED.reserved_micro_usd <= :limit "
    "RETURNING reserved_micro_usd"
)
_ADD_REJECTION: Final = text(
    "INSERT INTO budget_windows (scope, scope_key, window_start, "
    "reserved_micro_usd, settled_micro_usd, overrun_micro_usd, rejected) "
    "VALUES (:scope, :scope_key, :window_start, 0, 0, 0, 1) "
    "ON CONFLICT ON CONSTRAINT pk_budget_windows DO UPDATE "
    "SET rejected = LEAST(budget_windows.rejected, 2147483646) + 1 "
    "RETURNING rejected"
)
_INSERT_RESERVATION: Final = text(
    "INSERT INTO budget_reservations (id, attempt_id, principal_kind, "
    "principal_id, state, reserved_micro_usd, expires_at) "
    "VALUES (:id, :attempt_id, :principal_kind, :principal_id, 'reserved', "
    ":amount, :expires_at)"
)
_INSERT_SCOPE: Final = text(
    "INSERT INTO budget_reservation_scopes "
    "(reservation_id, scope, scope_key, window_start) "
    "VALUES (:reservation_id, :scope, :scope_key, :window_start)"
)
_SCOPES_OF: Final = text(
    "SELECT scope, scope_key, window_start FROM budget_reservation_scopes "
    "WHERE reservation_id = :reservation_id"
)
_SETTLE_RESERVED: Final = text(
    "UPDATE budget_reservations SET state = :state, basis = :basis, "
    "settled_micro_usd = :amount, settled_at = now() "
    "WHERE id = :id AND state = 'reserved' RETURNING reserved_micro_usd"
)
_RECONCILE_ESTIMATED: Final = text(
    "UPDATE budget_reservations SET state = 'settled', "
    "basis = 'provider_reported', "
    "previous_settled_micro_usd = settled_micro_usd, "
    "settled_micro_usd = :amount, settled_at = now() "
    "WHERE id = :id AND state = 'settled_estimated' "
    "RETURNING reserved_micro_usd, previous_settled_micro_usd"
)
_RELEASE: Final = text(
    "UPDATE budget_reservations SET state = 'released', released_at = now() "
    "WHERE id = :id AND state = 'reserved' RETURNING reserved_micro_usd"
)
_ADJUST_WINDOW: Final = text(
    "UPDATE budget_windows SET "
    "reserved_micro_usd = reserved_micro_usd + :reserved_delta, "
    "settled_micro_usd = settled_micro_usd + :settled_delta, "
    "overrun_micro_usd = overrun_micro_usd + :overrun_delta "
    "WHERE scope = :scope AND scope_key = :scope_key "
    "AND window_start = :window_start"
)
_WINDOW_TOTAL: Final = text(
    "SELECT reserved_micro_usd + settled_micro_usd FROM budget_windows "
    "WHERE scope = :scope AND scope_key = :scope_key "
    "AND window_start = :window_start"
)


@dataclass(frozen=True, slots=True)
class WindowKey:
    """One budget window: the identity of a ``budget_windows`` row."""

    scope: str
    scope_key: uuid.UUID
    window_start: datetime

    def parameters(self) -> dict[str, object]:
        return {
            "scope": self.scope,
            "scope_key": self.scope_key,
            "window_start": self.window_start,
        }


@dataclass(frozen=True, slots=True)
class WindowDelta:
    reserved: int = 0
    settled: int = 0
    overrun: int = 0


async def current_day_window(session: AsyncSession) -> datetime:
    """Start of the current UTC day on the database clock."""
    window_start: datetime = (await session.execute(_DAY_WINDOW)).scalar_one()
    return window_start


async def seconds_until(session: AsyncSession, end_at: datetime) -> int:
    seconds: int = (
        await session.execute(_SECONDS_UNTIL, {"end_at": end_at})
    ).scalar_one()
    return seconds


async def try_reserve(
    session: AsyncSession, key: WindowKey, *, amount: int, limit: int
) -> bool:
    result = await session.execute(
        _TRY_RESERVE, {**key.parameters(), "amount": amount, "limit": limit}
    )
    return result.scalar_one_or_none() is not None


async def add_rejection(session: AsyncSession, key: WindowKey) -> int:
    rejected: int = (
        await session.execute(_ADD_REJECTION, key.parameters())
    ).scalar_one()
    return rejected


async def window_total(session: AsyncSession, key: WindowKey) -> int:
    """Reserved plus settled in the window, or 0 if it has no row yet."""
    value = (await session.execute(_WINDOW_TOTAL, key.parameters())).scalar()
    return int(value or 0)


async def insert_reservation(
    session: AsyncSession,
    *,
    reservation_id: uuid.UUID,
    attempt_id: uuid.UUID,
    principal_kind: str,
    principal_id: uuid.UUID,
    amount: int,
    expires_at: datetime,
    windows: list[WindowKey],
) -> None:
    await session.execute(
        _INSERT_RESERVATION,
        {
            "id": reservation_id,
            "attempt_id": attempt_id,
            "principal_kind": principal_kind,
            "principal_id": principal_id,
            "amount": amount,
            "expires_at": expires_at,
        },
    )
    for key in windows:
        await session.execute(
            _INSERT_SCOPE, {"reservation_id": reservation_id, **key.parameters()}
        )


async def reservation_windows(
    session: AsyncSession, reservation_id: uuid.UUID
) -> list[WindowKey]:
    rows = await session.execute(_SCOPES_OF, {"reservation_id": reservation_id})
    return [WindowKey(str(r[0]), r[1], r[2]) for r in rows]


async def settle_reserved(
    session: AsyncSession,
    reservation_id: uuid.UUID,
    *,
    amount: int,
    state: str,
    basis: str,
) -> int | None:
    """``reserved`` → ``state``; the reserved amount, or None if not reserved."""
    result = await session.execute(
        _SETTLE_RESERVED,
        {"id": reservation_id, "amount": amount, "state": state, "basis": basis},
    )
    value = result.scalar_one_or_none()
    return None if value is None else int(value)


async def reconcile_estimated(
    session: AsyncSession, reservation_id: uuid.UUID, *, amount: int
) -> tuple[int, int] | None:
    """``settled_estimated`` → ``settled``; (reserved, previous) or None."""
    row = (
        await session.execute(
            _RECONCILE_ESTIMATED, {"id": reservation_id, "amount": amount}
        )
    ).one_or_none()
    return None if row is None else (int(row[0]), int(row[1]))


async def release_reserved(
    session: AsyncSession, reservation_id: uuid.UUID
) -> int | None:
    value = (
        await session.execute(_RELEASE, {"id": reservation_id})
    ).scalar_one_or_none()
    return None if value is None else int(value)


async def adjust_window(
    session: AsyncSession, key: WindowKey, delta: WindowDelta
) -> None:
    await session.execute(
        _ADJUST_WINDOW,
        {
            **key.parameters(),
            "reserved_delta": delta.reserved,
            "settled_delta": delta.settled,
            "overrun_delta": delta.overrun,
        },
    )
