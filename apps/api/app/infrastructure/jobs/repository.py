"""SQL of the durable job queue (Block 4.3; ADR-0010 D3).

Statements run in the caller's session and never commit, roll back or close it.
Every time-dependent decision (due, leased, expired, backoff) is made by the
database clock: ``clock_timestamp()`` is evaluated inside the statement, after
the row lock the statement takes, never from a worker's clock.

Lock order (global, ADR-0010 D3): a transaction that locks several rows locks the
subject row first and the job row after it. ``claim_job`` and ``heartbeat`` lock
the job row only and read no other table.
"""

import uuid
from typing import Final

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.jobs.contracts import ClaimedJob, JobPolicy, JobRecord

_ENQUEUE: Final = text(
    "INSERT INTO jobs (id, kind, subject_id) VALUES (:id, :kind, :subject) "
    "ON CONFLICT DO NOTHING RETURNING id"
)
# One atomic statement: pick the next due, claimable job (skipping rows another
# transaction holds), then take it. Eligibility (due and attempts remaining) is
# part of the same statement; the lease is computed after the row lock.
_CLAIM: Final = text(
    "WITH next AS ("
    "SELECT id FROM jobs WHERE status = 'queued' AND run_after <= clock_timestamp() "
    "AND attempts < max_attempts AND kind IN :kinds "
    "ORDER BY run_after, created_at, id LIMIT 1 FOR UPDATE SKIP LOCKED) "
    "UPDATE jobs j SET status = 'running', attempts = j.attempts + 1, "
    "fencing_token = j.fencing_token + 1, "
    "lease_expires_at = clock_timestamp() + make_interval(secs => :lease), "
    "heartbeat_at = clock_timestamp() FROM next WHERE j.id = next.id "
    "RETURNING j.id, j.kind, j.subject_id, j.fencing_token, j.attempts, "
    "j.max_attempts, j.lease_expires_at"
).bindparams(bindparam("kinds", expanding=True))
# Taking the row lock is a statement of its own. PostgreSQL does not re-evaluate
# a WHERE clause or a select list for a row that was merely locked (not changed)
# by another transaction, so a clock read in the locking statement may predate the
# wait. Every verdict on a lease is therefore taken by a LATER statement, in the
# same transaction, once the lock is held.
_LOCK_ROW: Final = text("SELECT id FROM jobs WHERE id = :id FOR UPDATE")
# The current, unexpired lease only; a stale token or an expired lease matches no
# row. Runs after _LOCK_ROW, so the clock is read with the lock held.
_HEARTBEAT: Final = text(
    "UPDATE jobs SET lease_expires_at = clock_timestamp() "
    "+ make_interval(secs => :lease), heartbeat_at = clock_timestamp() "
    "WHERE id = :id AND fencing_token = :token AND status = 'running' "
    "AND lease_expires_at > clock_timestamp()"
)
# The verdict statement: runs after _LOCK_ROW (the row lock is held).
_LOCK: Final = text(
    "SELECT id, kind, subject_id, status, attempts, max_attempts, fencing_token, "
    "coalesce(lease_expires_at > clock_timestamp(), false), "
    "coalesce(lease_expires_at <= clock_timestamp(), false) "
    "FROM jobs WHERE id = :id"
)
_SUCCEED: Final = text(
    "UPDATE jobs SET status = 'succeeded', lease_expires_at = NULL, "
    "heartbeat_at = NULL, failure_code = NULL, finished_at = clock_timestamp() "
    "WHERE id = :id AND status = 'running'"
)
_REQUEUE: Final = text(
    "UPDATE jobs SET status = 'queued', lease_expires_at = NULL, heartbeat_at = NULL, "
    "run_after = clock_timestamp() + make_interval(secs => :delay), "
    "failure_code = :code WHERE id = :id AND status = 'running'"
)
_FAIL: Final = text(
    "UPDATE jobs SET status = 'failed', lease_expires_at = NULL, heartbeat_at = NULL, "
    "failure_code = :code, finished_at = clock_timestamp() "
    "WHERE id = :id AND status = 'running'"
)
# Clears the lease together with the status, so the running/lease constraint holds.
_CANCEL_RUNNING: Final = text(
    "UPDATE jobs SET status = 'cancelled', lease_expires_at = NULL, "
    "heartbeat_at = NULL, failure_code = :code, finished_at = clock_timestamp() "
    "WHERE id = :id AND status = 'running'"
)
# The application role's cancellation: queued jobs only (it cannot touch a lease).
_CANCEL_QUEUED: Final = text(
    "UPDATE jobs SET status = 'cancelled', finished_at = clock_timestamp() "
    "WHERE kind = :kind AND subject_id = :subject AND status = 'queued'"
)
# Manual retry: the same row, a fresh attempt budget, the fencing token untouched.
_MANUAL_RETRY: Final = text(
    "UPDATE jobs SET status = 'queued', attempts = 0, run_after = clock_timestamp(), "
    "failure_code = NULL, finished_at = NULL "
    "WHERE kind = :kind AND subject_id = :subject AND status = 'failed'"
)
_EXPIRED: Final = text(
    "SELECT id, kind, subject_id, fencing_token FROM jobs WHERE status = 'running' "
    "AND lease_expires_at <= clock_timestamp() AND kind IN :kinds "
    "ORDER BY lease_expires_at, id LIMIT :limit"
).bindparams(bindparam("kinds", expanding=True))
_BY_SUBJECT: Final = text(
    "SELECT id FROM jobs WHERE kind = :kind AND subject_id = :subject"
)


async def enqueue_job(
    session: AsyncSession, kind: str, subject_id: uuid.UUID | None
) -> uuid.UUID | None:
    """Insert a queued job in the caller's transaction (atomic with its state change).

    Returns the new job's ID, or ``None`` when the same lifecycle job already
    exists (one job per kind and subject; one active job of a kind without one).
    """
    job_id = uuid.uuid4()
    row = (
        await session.execute(
            _ENQUEUE, {"id": job_id, "kind": kind, "subject": subject_id}
        )
    ).first()
    return None if row is None else job_id


async def claim_job(
    session: AsyncSession, kinds: tuple[str, ...], policy: JobPolicy
) -> ClaimedJob | None:
    """Claim the next due queued job of ``kinds`` (job-only; no other table)."""
    if not kinds:
        return None
    row = (
        await session.execute(
            _CLAIM, {"kinds": list(kinds), "lease": policy.lease_seconds}
        )
    ).first()
    return None if row is None else ClaimedJob(*row)


async def heartbeat(
    session: AsyncSession, job_id: uuid.UUID, token: int, policy: JobPolicy
) -> bool:
    """Extend the current lease; false for a stale token or an expired lease.

    The job row is locked first and the lease judged afterwards, so a heartbeat
    that waited for another transaction never renews a lease that expired meanwhile.
    """
    await session.execute(_LOCK_ROW, {"id": job_id})
    result = await session.execute(
        _HEARTBEAT, {"id": job_id, "token": token, "lease": policy.lease_seconds}
    )
    return bool(result.rowcount)  # type: ignore[attr-defined]


async def lock_job(session: AsyncSession, job_id: uuid.UUID) -> JobRecord | None:
    """Lock the job row (after the subject row), then read it with its lease verdict.

    Two statements in the caller's transaction: the lock, then the verdict, so
    the database clock is read after any wait for the lock.
    """
    if (await session.execute(_LOCK_ROW, {"id": job_id})).first() is None:
        return None
    row = (await session.execute(_LOCK, {"id": job_id})).first()
    return None if row is None else JobRecord(*row)


async def _changed(session: AsyncSession, statement: object, **values: object) -> bool:
    result = await session.execute(statement, values)  # type: ignore[call-overload]
    return bool(result.rowcount)


async def mark_succeeded(session: AsyncSession, job_id: uuid.UUID) -> bool:
    return await _changed(session, _SUCCEED, id=job_id)


async def mark_requeued(
    session: AsyncSession, job_id: uuid.UUID, *, delay: float, code: str
) -> bool:
    return await _changed(session, _REQUEUE, id=job_id, delay=delay, code=code)


async def mark_failed(session: AsyncSession, job_id: uuid.UUID, code: str) -> bool:
    return await _changed(session, _FAIL, id=job_id, code=code)


async def mark_cancelled(session: AsyncSession, job_id: uuid.UUID, code: str) -> bool:
    """Cancel a running job and clear its lease (worker role only)."""
    return await _changed(session, _CANCEL_RUNNING, id=job_id, code=code)


async def cancel_queued_job(
    session: AsyncSession, kind: str, subject_id: uuid.UUID
) -> bool:
    """Cancel a queued job of a subject (what deletion does; application role).

    A running job is not touched: its worker observes the deletion and cancels it
    through a guarded transaction, or recovery does after the lease expires.
    """
    return await _changed(session, _CANCEL_QUEUED, kind=kind, subject=subject_id)


async def retry_failed_job(
    session: AsyncSession, kind: str, subject_id: uuid.UUID
) -> bool:
    """Requeue a failed job with a fresh attempt budget; the fencing token is kept."""
    return await _changed(session, _MANUAL_RETRY, kind=kind, subject=subject_id)


async def job_of(
    session: AsyncSession, kind: str, subject_id: uuid.UUID
) -> uuid.UUID | None:
    row = (
        await session.execute(_BY_SUBJECT, {"kind": kind, "subject": subject_id})
    ).first()
    return None if row is None else uuid.UUID(str(row[0]))


async def expired_candidates(
    session: AsyncSession, kinds: tuple[str, ...], limit: int
) -> list[tuple[uuid.UUID, str, uuid.UUID | None, int]]:
    """Running jobs whose lease has expired (unlocked read; verified under locks)."""
    if not kinds:
        return []
    rows = await session.execute(_EXPIRED, {"kinds": list(kinds), "limit": limit})
    return [(r[0], r[1], r[2], int(r[3])) for r in rows]
