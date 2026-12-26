"""Public lifecycle operations on document versions (Block 4.3; ADR-0010 D2-D3).

The ingestion module and the job queue move a version through its Stage 4 states
only through these functions, in a transaction the caller owns (cross-module
writes in one transaction go through the owning module's public interface,
Architecture §4.7). ``lock_version`` must come before the job row is locked.

A function returns ``True`` when it changed the version and ``False`` when the
version was not in a state the transition may leave (including ``deleted``,
which is terminal): the caller then fails its job instead of guessing.
"""

import uuid
from dataclasses import dataclass
from enum import StrEnum

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.knowledge.infrastructure import versions


class VersionState(StrEnum):
    """Whether a version can still be processed, was deleted, or does not exist."""

    LIVE = "live"
    DELETED = "deleted"
    MISSING = "missing"


@dataclass(frozen=True, slots=True)
class VersionLock:
    state: VersionState
    status: str | None


async def lock_version(session: AsyncSession, version_id: uuid.UUID) -> VersionLock:
    """Lock the version row (``FOR UPDATE``) and report where it stands."""
    row = await versions.lock_version(session, version_id)
    if row is None:
        return VersionLock(VersionState.MISSING, None)
    state = VersionState.DELETED if row.deleted else VersionState.LIVE
    return VersionLock(state, row.status)


async def begin_processing(session: AsyncSession, version_id: uuid.UUID) -> bool:
    """``uploaded`` or ``retry_pending`` to ``processing``."""
    return await versions.begin_processing(session, version_id)


async def require_parsed(session: AsyncSession, version_id: uuid.UUID) -> bool:
    """The success postcondition of an ingestion: the version itself is ``parsed``."""
    return await versions.is_parsed(session, version_id)


async def schedule_retry(session: AsyncSession, version_id: uuid.UUID) -> bool:
    """``uploaded``, ``processing`` or ``retry_pending`` to ``retry_pending``."""
    return await versions.schedule_retry(session, version_id)


async def fail_version(
    session: AsyncSession, version_id: uuid.UUID, failure_code: str
) -> bool:
    """``uploaded``, ``processing`` or ``retry_pending`` to ``failed`` with a reason."""
    return await versions.fail_version(session, version_id, failure_code)


async def reopen_failed_version(session: AsyncSession, version_id: uuid.UUID) -> bool:
    """Manual retry: a ``failed``, non-deleted version to ``retry_pending``."""
    return await versions.reopen_failed_version(session, version_id)
