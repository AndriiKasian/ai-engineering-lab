"""Manual retry of a failed ingestion (Block 4.3; ADR-0010 D3).

One caller-owned transaction, in the global lock order (version, then job): the
version must be ``failed`` and not deleted; the same job row is requeued with a
fresh attempt budget; the version becomes ``retry_pending``. The job's
``fencing_token`` is never touched, so a worker that held the job before the
retry stays fenced out: the next claim increments the token.

The caller (the API of Block 4.4 or later) authorizes the owner and takes the
earlier locks of the global order (knowledge owner lock, collection, document).
"""

import uuid
from enum import StrEnum

from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.jobs import INGEST_VERSION, retry_failed_job
from app.modules.knowledge import VersionState, lock_version, reopen_failed_version


class RetryResult(StrEnum):
    RETRIED = "retried"
    NOT_FAILED = "not_failed"  # the version is not in the failed state
    DELETED = "deleted"
    MISSING = "missing"


class _RefusedError(Exception):
    """Internal: roll back the savepoint; the retry changes nothing."""


async def retry_failed_ingestion(
    session: AsyncSession, version_id: uuid.UUID
) -> RetryResult:
    """Requeue a failed ingestion; a refusal changes nothing (savepoint)."""
    locked = await lock_version(session, version_id)
    if locked.state is VersionState.MISSING:
        return RetryResult.MISSING
    if locked.state is VersionState.DELETED:
        return RetryResult.DELETED
    if locked.status != "failed":
        return RetryResult.NOT_FAILED
    try:
        async with session.begin_nested():
            if not await retry_failed_job(session, INGEST_VERSION, version_id):
                raise _RefusedError
            if not await reopen_failed_version(session, version_id):
                raise _RefusedError
    except _RefusedError:
        return RetryResult.NOT_FAILED
    return RetryResult.RETRIED
