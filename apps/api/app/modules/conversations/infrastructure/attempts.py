"""Data access for ``chat_attempts`` (Block 3.6).

Statements run in the caller's session and never commit, roll back or close it.
Every state change is conditional (``WHERE state = :expected``), so exactly one
writer wins a transition and a repeated call changes nothing (ADR-0009 D1, D9).
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.telemetry import (
    RoutingRecord,
    routing_columns,
    routing_from_columns,
)

_INSERT: Final = text(
    "INSERT INTO chat_attempts (id, run_id, attempt_number, principal_kind, "
    "principal_id, model_key, registry_version, pricing_version, reservation_id, "
    "reserved_micro_usd, estimated_input_tokens, max_output_tokens, state, "
    "deadline_at, routing_status, routing_mode, routing_requested_model_key, "
    "routing_policy, routing_reason, routing_candidate_count, "
    "routing_eligible_count, routing_estimated_micro_usd, "
    "routing_budget_snapshot_micro_usd, routing_policy_version) "
    "VALUES (:id, :run_id, :attempt_number, "
    ":principal_kind, :principal_id, :model_key, :registry_version, "
    ":pricing_version, :reservation_id, :reserved_micro_usd, "
    ":estimated_input_tokens, :max_output_tokens, 'authorized', :deadline_at, "
    ":routing_status, :routing_mode, :routing_requested_model_key, "
    ":routing_policy, :routing_reason, :routing_candidate_count, "
    ":routing_eligible_count, :routing_estimated_micro_usd, "
    ":routing_budget_snapshot_micro_usd, :routing_policy_version)"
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
# Attempts of an actual chat run are recovered only together with their run, under
# the run's lock and heartbeat protocol (Task 3.8.4); this predicate leaves them
# out of attempt-only recovery. The standalone attempts of the Block 3.6
# inference verification have no run row and keep this path.
_STANDALONE: Final = "NOT EXISTS (SELECT 1 FROM chat_runs r WHERE r.id = a.run_id)"
# Never claimed and past the deadline: the claim can no longer succeed, so no
# provider request was or will be made for it.
_EXPIRE_UNCLAIMED: Final = text(
    "UPDATE chat_attempts SET state = 'finished', outcome = 'expired', "  # noqa: S608 - constant fragments only
    "finished_at = now() WHERE id IN (SELECT a.id FROM chat_attempts a "
    f"WHERE a.state = 'authorized' AND a.deadline_at <= now() AND {_STANDALONE} "
    "ORDER BY a.deadline_at LIMIT :limit FOR UPDATE OF a SKIP LOCKED) "
    "RETURNING reservation_id"
)
# The same transitions for one stale run, whose lock the caller holds: the run's
# own staleness replaces the attempt's deadline test.
_EXPIRE_UNCLAIMED_FOR_RUN: Final = text(
    "UPDATE chat_attempts SET state = 'finished', outcome = 'expired', "
    "finished_at = now() WHERE run_id = :run_id AND state = 'authorized' "
    "RETURNING reservation_id"
)
# Claimed and past the deadline plus a grace period: a live executor finishes
# by its deadline, so only a hung or dead one is left (D14).
_RECOVERED_COLUMNS: Final = (
    "RETURNING id, run_id, attempt_number, principal_kind, model_key, "
    "registry_version, pricing_version, reservation_id, reserved_micro_usd, "
    "estimated_input_tokens, max_output_tokens, routing_status, routing_mode, "
    "routing_requested_model_key, routing_policy, routing_reason, "
    "routing_candidate_count, routing_eligible_count, "
    "routing_estimated_micro_usd, routing_budget_snapshot_micro_usd, "
    "routing_policy_version"
)
_RECOVER_EXECUTING: Final = text(
    "UPDATE chat_attempts SET state = 'finished', outcome = 'recovered', "  # noqa: S608 - constant fragments only
    "finished_at = now() WHERE id IN (SELECT a.id FROM chat_attempts a "
    "WHERE a.state = 'executing' AND a.deadline_at + :grace * interval '1 second' "
    f"< now() AND {_STANDALONE} ORDER BY a.deadline_at LIMIT :limit "
    f"FOR UPDATE OF a SKIP LOCKED) {_RECOVERED_COLUMNS}"
)
_RECOVER_EXECUTING_FOR_RUN: Final = text(
    "UPDATE chat_attempts SET state = 'finished', outcome = 'recovered', "  # noqa: S608 - constant fragments only
    "finished_at = now() WHERE run_id = :run_id AND state = 'executing' "
    f"{_RECOVERED_COLUMNS}"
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
    # New attempts always carry their routing decision (Block 3.7).
    routing: RoutingRecord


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
    # None for an attempt admitted before Block 3.7 (no routing metadata).
    routing: RoutingRecord | None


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
            **routing_columns(row.routing),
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


def _recovered(rows: Any) -> list[RecoveredAttempt]:
    recovered = []
    for row in rows.mappings():
        values = dict(row)
        recovered.append(
            RecoveredAttempt(
                id=values["id"],
                run_id=values["run_id"],
                attempt_number=values["attempt_number"],
                principal_kind=values["principal_kind"],
                model_key=values["model_key"],
                registry_version=values["registry_version"],
                pricing_version=values["pricing_version"],
                reservation_id=values["reservation_id"],
                reserved_micro_usd=values["reserved_micro_usd"],
                estimated_input_tokens=values["estimated_input_tokens"],
                max_output_tokens=values["max_output_tokens"],
                routing=routing_from_columns(values),
            )
        )
    return recovered


async def recover_executing(
    session: AsyncSession, *, grace_seconds: int, limit: int
) -> list[RecoveredAttempt]:
    """Standalone attempts only; a chat run's attempts recover with their run."""
    rows = await session.execute(
        _RECOVER_EXECUTING, {"grace": grace_seconds, "limit": limit}
    )
    return _recovered(rows)


async def expire_unclaimed_for_run(
    session: AsyncSession, run_id: uuid.UUID
) -> list[uuid.UUID]:
    """The never-claimed attempts of a stale run, whose lock the caller holds."""
    rows = await session.execute(_EXPIRE_UNCLAIMED_FOR_RUN, {"run_id": run_id})
    return [row[0] for row in rows]


async def recover_executing_for_run(
    session: AsyncSession, run_id: uuid.UUID
) -> list[RecoveredAttempt]:
    """The claimed, unfinished attempts of a stale run (possibly executed)."""
    rows = await session.execute(_RECOVER_EXECUTING_FOR_RUN, {"run_id": run_id})
    return _recovered(rows)
