"""Data access for ``chat_attempts`` (Block 3.6).

Statements run in the caller's session and never commit, roll back or close it.
Every state change is conditional (``WHERE state = :expected``), so exactly one
writer wins a transition and a repeated call changes nothing (ADR-0009 D1, D9).
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Final

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

_INSERT: Final = text(
    "INSERT INTO chat_attempts (id, run_id, attempt_number, principal_kind, "
    "principal_id, model_key, registry_version, pricing_version, reservation_id, "
    "reserved_micro_usd, estimated_input_tokens, max_output_tokens, state, "
    "deadline_at) VALUES (:id, :run_id, :attempt_number, :principal_kind, "
    ":principal_id, :model_key, :registry_version, :pricing_version, "
    ":reservation_id, :reserved_micro_usd, :estimated_input_tokens, "
    ":max_output_tokens, 'authorized', :deadline_at)"
)
# The claim: the single-use guard before every provider request (D1).
_CLAIM: Final = text(
    "UPDATE chat_attempts SET state = 'executing', claimed_at = now() "
    "WHERE id = :id AND state = 'authorized' AND deadline_at > now() "
    "RETURNING claimed_at"
)
_FINISH: Final = text(
    "UPDATE chat_attempts SET state = 'finished', outcome = :outcome, "
    "error_code = :error_code, finished_at = now() "
    "WHERE id = :id AND state = 'executing' RETURNING id"
)
# Never claimed and past the deadline: the claim can no longer succeed, so no
# provider request was or will be made for it.
_EXPIRE_UNCLAIMED: Final = text(
    "UPDATE chat_attempts SET state = 'finished', outcome = 'expired', "
    "finished_at = now() WHERE id IN (SELECT id FROM chat_attempts "
    "WHERE state = 'authorized' AND deadline_at <= now() "
    "ORDER BY deadline_at LIMIT :limit FOR UPDATE SKIP LOCKED) "
    "RETURNING reservation_id"
)
# Claimed and past the deadline plus a grace period: a live executor finishes
# by its deadline, so only a hung or dead one is left (D14).
_RECOVER_EXECUTING: Final = text(
    "UPDATE chat_attempts SET state = 'finished', outcome = 'recovered', "
    "finished_at = now() WHERE id IN (SELECT id FROM chat_attempts "
    "WHERE state = 'executing' AND deadline_at + :grace * interval '1 second' "
    "< now() ORDER BY deadline_at LIMIT :limit FOR UPDATE SKIP LOCKED) "
    "RETURNING id, run_id, attempt_number, principal_kind, model_key, "
    "registry_version, pricing_version, reservation_id, reserved_micro_usd, "
    "estimated_input_tokens, max_output_tokens"
)


@dataclass(frozen=True, slots=True)
class AttemptRow:
    id: uuid.UUID
    run_id: uuid.UUID
    attempt_number: int
    principal_kind: str
    principal_id: uuid.UUID
    model_key: str
    registry_version: str
    pricing_version: str
    reservation_id: uuid.UUID
    reserved_micro_usd: int
    estimated_input_tokens: int
    max_output_tokens: int
    deadline_at: datetime


@dataclass(frozen=True, slots=True)
class RecoveredAttempt:
    id: uuid.UUID
    run_id: uuid.UUID
    attempt_number: int
    principal_kind: str
    model_key: str
    registry_version: str
    pricing_version: str
    reservation_id: uuid.UUID
    reserved_micro_usd: int
    estimated_input_tokens: int
    max_output_tokens: int


async def insert_attempt(session: AsyncSession, row: AttemptRow) -> None:
    await session.execute(
        _INSERT,
        {
            "id": row.id,
            "run_id": row.run_id,
            "attempt_number": row.attempt_number,
            "principal_kind": row.principal_kind,
            "principal_id": row.principal_id,
            "model_key": row.model_key,
            "registry_version": row.registry_version,
            "pricing_version": row.pricing_version,
            "reservation_id": row.reservation_id,
            "reserved_micro_usd": row.reserved_micro_usd,
            "estimated_input_tokens": row.estimated_input_tokens,
            "max_output_tokens": row.max_output_tokens,
            "deadline_at": row.deadline_at,
        },
    )


async def claim_attempt(
    session: AsyncSession, attempt_id: uuid.UUID
) -> datetime | None:
    """The claim timestamp, or None if the attempt is not claimable."""
    value: datetime | None = (
        await session.execute(_CLAIM, {"id": attempt_id})
    ).scalar_one_or_none()
    return value


async def finish_attempt(
    session: AsyncSession,
    attempt_id: uuid.UUID,
    *,
    outcome: str,
    error_code: str | None,
) -> bool:
    """``executing`` → ``finished``; False if another writer finished it."""
    result = await session.execute(
        _FINISH, {"id": attempt_id, "outcome": outcome, "error_code": error_code}
    )
    return result.scalar_one_or_none() is not None


async def expire_unclaimed(session: AsyncSession, limit: int) -> list[uuid.UUID]:
    rows = await session.execute(_EXPIRE_UNCLAIMED, {"limit": limit})
    return [row[0] for row in rows]


async def recover_executing(
    session: AsyncSession, *, grace_seconds: int, limit: int
) -> list[RecoveredAttempt]:
    rows = await session.execute(
        _RECOVER_EXECUTING, {"grace": grace_seconds, "limit": limit}
    )
    return [RecoveredAttempt(*row) for row in rows]
