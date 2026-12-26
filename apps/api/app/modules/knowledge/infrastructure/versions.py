"""Data access for version lifecycle transitions (Block 4.3; ADR-0010 D2-D3).

Every transition is a conditional update: it names the states it may leave and
never leaves ``deleted`` (the state sets exclude it), so a stale or obsolete job
can never resurrect a deleted version. ``lock_version`` takes the version row
lock, the first of the two locks (version, then job) of the global order.
Statements run in the caller's session and never commit.
"""

import uuid
from dataclasses import dataclass
from typing import Final

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

_LOCK: Final = text(
    "SELECT status, deleted_at IS NOT NULL FROM document_versions "
    "WHERE id = :id FOR UPDATE"
)
_BEGIN: Final = text(
    "UPDATE document_versions SET status = 'processing', failure_code = NULL "
    "WHERE id = :id AND status IN ('uploaded', 'retry_pending')"
)
_RETRY: Final = text(
    "UPDATE document_versions SET status = 'retry_pending' "
    "WHERE id = :id AND status IN ('uploaded', 'processing', 'retry_pending')"
)
_FAIL: Final = text(
    "UPDATE document_versions SET status = 'failed', failure_code = :code "
    "WHERE id = :id AND status IN ('uploaded', 'processing', 'retry_pending')"
)
_IS_PARSED: Final = text(
    "SELECT status = 'parsed' AND deleted_at IS NULL FROM document_versions "
    "WHERE id = :id"
)
# Manual retry: only a failed, non-deleted version (deleted has its own status).
_REOPEN: Final = text(
    "UPDATE document_versions SET status = 'retry_pending', failure_code = NULL "
    "WHERE id = :id AND status = 'failed' AND deleted_at IS NULL"
)


@dataclass(frozen=True, slots=True)
class LockedVersion:
    status: str
    deleted: bool


async def lock_version(
    session: AsyncSession, version_id: uuid.UUID
) -> LockedVersion | None:
    row = (await session.execute(_LOCK, {"id": version_id})).first()
    return (
        None if row is None else LockedVersion(status=str(row[0]), deleted=bool(row[1]))
    )


async def is_parsed(session: AsyncSession, version_id: uuid.UUID) -> bool:
    """Whether the version is parsed and live (read under the caller's lock)."""
    row = (await session.execute(_IS_PARSED, {"id": version_id})).first()
    return bool(row and row[0])


async def _changed(session: AsyncSession, statement: object, **values: object) -> bool:
    result = await session.execute(statement, values)  # type: ignore[call-overload]
    return bool(result.rowcount)


async def begin_processing(session: AsyncSession, version_id: uuid.UUID) -> bool:
    return await _changed(session, _BEGIN, id=version_id)


async def schedule_retry(session: AsyncSession, version_id: uuid.UUID) -> bool:
    return await _changed(session, _RETRY, id=version_id)


async def fail_version(session: AsyncSession, version_id: uuid.UUID, code: str) -> bool:
    return await _changed(session, _FAIL, id=version_id, code=code)


async def reopen_failed_version(session: AsyncSession, version_id: uuid.UUID) -> bool:
    return await _changed(session, _REOPEN, id=version_id)
