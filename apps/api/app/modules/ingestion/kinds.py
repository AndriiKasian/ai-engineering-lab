"""The ingestion job kinds and how their subjects move (Block 4.3; ADR-0010 D3).

Registers three kinds with the generic job queue:

- ``ingest_version``: the subject is a version that must be **live**. The first
  fenced step moves it to ``processing``; a retry moves it to ``retry_pending``
  and a terminal failure to ``failed``, each in the same transaction as the job.
  A success requires the job's own version to be ``parsed``: the queue checks it
  in the result transaction and otherwise rolls the result back and fails the job.
  A deleted version makes the job obsolete (the queue cancels it).
- ``cleanup_version``: the subject must be **deleted**. It has no hooks: a retry
  or a failure changes only the job, so the deleted state and the outstanding
  storage accounting stay as they are.
- ``cleanup_orphans``: no subject; job-only transitions and no version lookup.

Only the kinds are registered here. The executable handlers (upload registration,
storage cleanup, parsing) belong to Blocks 4.4 and 4.5.
"""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.jobs import (
    CLEANUP_ORPHANS,
    CLEANUP_VERSION,
    INGEST_VERSION,
    JobKindSpec,
    SubjectSpec,
    SubjectState,
)
from app.modules.knowledge import (
    VersionState,
    begin_processing,
    fail_version,
    lock_version,
    require_parsed,
    schedule_retry,
)

_STATE = {
    VersionState.LIVE: SubjectState.LIVE,
    VersionState.DELETED: SubjectState.DELETED,
    VersionState.MISSING: SubjectState.MISSING,
}


async def _lock_version(session: AsyncSession, version_id: uuid.UUID) -> SubjectState:
    return _STATE[(await lock_version(session, version_id)).state]


def ingestion_job_kinds() -> list[JobKindSpec]:
    """The kinds an ingestion-aware process registers (specs only, no handlers)."""
    return [
        JobKindSpec(
            INGEST_VERSION,
            SubjectSpec(
                required=SubjectState.LIVE,
                lock=_lock_version,
                on_start=begin_processing,
                on_success=require_parsed,
                on_retry=schedule_retry,
                on_failure=fail_version,
            ),
        ),
        JobKindSpec(
            CLEANUP_VERSION,
            SubjectSpec(required=SubjectState.DELETED, lock=_lock_version),
        ),
        JobKindSpec(CLEANUP_ORPHANS),
    ]
