"""The ``jobs`` table of the durable job queue (Block 4.3; ADR-0010 D3).

Shared infrastructure: a generic PostgreSQL queue, owned by no domain module. A
job names its ``kind`` (a fixed set; the queue never stores executable code or
free-form payloads) and, for the kinds that work on one thing, an opaque
``subject_id`` (no cross-module foreign key).

Invariants kept by the database:

- ``status = 'running'`` if and only if a lease is set; a lease is therefore
  never left behind on a job that is not running, which is what lets a job leave
  the running state only through a transaction that clears it.
- ``attempts`` never exceeds ``max_attempts``; ``fencing_token`` never goes
  below zero (the application only ever increments it, at claim).
- A terminal job (succeeded, failed, cancelled) has ``finished_at``; a failed
  job has a ``failure_code``; only a running job has a heartbeat.
- One job per ``(kind, subject_id)`` for ever (a manual retry reuses the row),
  and at most one active job of a kind that has no subject (orphan cleanup).

Runtime privileges are column-level (migration ``f6c9e4b2d857``): the worker
role owns the lease and fencing columns; the application role can enqueue,
cancel a queued job and retry a failed one, and cannot touch them.
"""

import uuid
from datetime import datetime
from typing import Final

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Index,
    SmallInteger,
    String,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.base import Base

INGEST_VERSION: Final = "ingest_version"
CLEANUP_VERSION: Final = "cleanup_version"
CLEANUP_ORPHANS: Final = "cleanup_orphans"
JOB_KINDS: Final = (INGEST_VERSION, CLEANUP_VERSION, CLEANUP_ORPHANS)
JOB_STATUSES: Final = ("queued", "running", "succeeded", "failed", "cancelled")
DEFAULT_MAX_ATTEMPTS: Final = 3


def _quoted(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{value}'" for value in values)


class Job(Base):
    """One durable job."""

    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint(f"kind IN ({_quoted(JOB_KINDS)})", name="kind_known"),
        CheckConstraint(f"status IN ({_quoted(JOB_STATUSES)})", name="status_known"),
        CheckConstraint(
            f"(kind = '{CLEANUP_ORPHANS}') = (subject_id IS NULL)",
            name="subject_matches_kind",
        ),
        CheckConstraint("attempts >= 0", name="attempts_not_negative"),
        CheckConstraint("max_attempts BETWEEN 1 AND 10", name="max_attempts_range"),
        CheckConstraint("attempts <= max_attempts", name="attempts_within_max"),
        CheckConstraint("fencing_token >= 0", name="fencing_not_negative"),
        # The lease exists exactly while the job runs (ADR-0010 D3).
        CheckConstraint(
            "(status = 'running') = (lease_expires_at IS NOT NULL)",
            name="lease_iff_running",
        ),
        CheckConstraint(
            "status <> 'running' OR attempts >= 1", name="running_has_attempt"
        ),
        CheckConstraint(
            "status = 'running' OR heartbeat_at IS NULL",
            name="heartbeat_only_when_running",
        ),
        CheckConstraint(
            "(status IN ('succeeded', 'failed', 'cancelled')) "
            "= (finished_at IS NOT NULL)",
            name="finished_iff_terminal",
        ),
        CheckConstraint(
            "status <> 'failed' OR failure_code IS NOT NULL", name="failed_has_reason"
        ),
        CheckConstraint(
            "failure_code IS NULL OR failure_code ~ '^[a-z][a-z0-9_]*$'",
            name="failure_code_format",
        ),
        Index(
            "uq_jobs_kind_subject",
            "kind",
            "subject_id",
            unique=True,
            postgresql_where=text("subject_id IS NOT NULL"),
        ),
        Index(
            "uq_jobs_one_active_without_subject",
            "kind",
            unique=True,
            postgresql_where=text(
                "subject_id IS NULL AND status IN ('queued', 'running')"
            ),
        ),
        Index(
            "ix_jobs_claimable",
            "run_after",
            "created_at",
            "id",
            postgresql_where=text("status = 'queued'"),
        ),
        Index(
            "ix_jobs_lease_expiry",
            "lease_expires_at",
            postgresql_where=text("status = 'running'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    kind: Mapped[str] = mapped_column(String(32))
    subject_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    status: Mapped[str] = mapped_column(String(16), server_default="queued")
    attempts: Mapped[int] = mapped_column(SmallInteger, server_default="0")
    max_attempts: Mapped[int] = mapped_column(
        SmallInteger, server_default=str(DEFAULT_MAX_ATTEMPTS)
    )
    run_after: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    fencing_token: Mapped[int] = mapped_column(BigInteger, server_default="0")
    failure_code: Mapped[str | None] = mapped_column(String(48))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
