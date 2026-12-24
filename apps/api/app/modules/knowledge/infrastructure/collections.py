"""Data access for collections and version numbering (Block 4.2).

Every collection statement is owner-scoped in SQL: the owner (kind and ID) comes
from the server-side principal and is part of the statement itself, and a
logically deleted collection (``deleted_at`` set) is excluded exactly like an
unknown or foreign one. Statements run in the caller's session and never commit,
roll back or close it.

Ordering is deterministic: collections by ``(created_at, id)`` descending.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Final

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

_INSERT: Final = text(
    "INSERT INTO collections (id, owner_kind, owner_id, name) "
    "VALUES (:id, :owner_kind, :owner_id, :name) "
    "RETURNING id, name, created_at, updated_at"
)
_GET: Final = text(
    "SELECT id, name, created_at, updated_at FROM collections "
    "WHERE id = :id AND owner_kind = :owner_kind AND owner_id = :owner_id "
    "AND deleted_at IS NULL"
)
_FIRST: Final = text(
    "SELECT id, name, created_at, updated_at FROM collections "
    "WHERE owner_kind = :owner_kind AND owner_id = :owner_id "
    "AND deleted_at IS NULL ORDER BY created_at DESC, id DESC LIMIT :limit"
)
_AFTER: Final = text(
    "SELECT id, name, created_at, updated_at FROM collections "
    "WHERE owner_kind = :owner_kind AND owner_id = :owner_id "
    "AND deleted_at IS NULL AND (created_at, id) < (:created_at, :id) "
    "ORDER BY created_at DESC, id DESC LIMIT :limit"
)
# The ownership and deletion state are tested by the statement itself, so a
# foreign, deleted or unknown collection changes nothing.
_RENAME: Final = text(
    "UPDATE collections SET name = :name, updated_at = now() "
    "WHERE id = :id AND owner_kind = :owner_kind AND owner_id = :owner_id "
    "AND deleted_at IS NULL RETURNING id, name, created_at, updated_at"
)
# Version numbers are allocated under the document row lock and never reused
# (ADR-0010 D2): the counter only grows, even when versions are deleted.
_ALLOCATE_VERSION: Final = text(
    "UPDATE documents SET last_version_number = last_version_number + 1 "
    "WHERE id = :id AND deleted_at IS NULL RETURNING last_version_number"
)


@dataclass(frozen=True, slots=True)
class Owner:
    """The server-side owner of collections: principal kind and ID."""

    kind: str
    id: uuid.UUID


@dataclass(frozen=True, slots=True)
class CollectionRow:
    id: uuid.UUID
    name: str
    created_at: datetime
    updated_at: datetime


def _owner(owner: Owner) -> dict[str, object]:
    return {"owner_kind": owner.kind, "owner_id": owner.id}


async def insert_collection(
    session: AsyncSession, collection_id: uuid.UUID, owner: Owner, name: str
) -> CollectionRow:
    row = (
        await session.execute(
            _INSERT, {"id": collection_id, "name": name, **_owner(owner)}
        )
    ).one()
    return CollectionRow(*row)


async def get_collection(
    session: AsyncSession, collection_id: uuid.UUID, owner: Owner
) -> CollectionRow | None:
    row = (await session.execute(_GET, {"id": collection_id, **_owner(owner)})).first()
    return None if row is None else CollectionRow(*row)


async def list_collections(
    session: AsyncSession,
    owner: Owner,
    *,
    limit: int,
    after: tuple[datetime, uuid.UUID] | None,
) -> list[CollectionRow]:
    """Newest first; ``after`` continues strictly after a returned row."""
    if after is None:
        result = await session.execute(_FIRST, {"limit": limit, **_owner(owner)})
    else:
        result = await session.execute(
            _AFTER,
            {"limit": limit, "created_at": after[0], "id": after[1], **_owner(owner)},
        )
    return [CollectionRow(*row) for row in result]


async def rename_collection(
    session: AsyncSession, collection_id: uuid.UUID, owner: Owner, name: str
) -> CollectionRow | None:
    """Set the name; ``None`` if the collection is unknown, foreign or deleted."""
    row = (
        await session.execute(
            _RENAME, {"id": collection_id, "name": name, **_owner(owner)}
        )
    ).first()
    return None if row is None else CollectionRow(*row)


async def allocate_version_number(
    session: AsyncSession, document_id: uuid.UUID
) -> int | None:
    """The next version number of a live document, or ``None``.

    The ``UPDATE`` takes the document row lock for the rest of the caller's
    transaction, so concurrent allocations are serialized and each receives a
    distinct, increasing number. The runtime role does not hold the privilege
    yet (the upload registration of Block 4.4 grants it).
    """
    value = (await session.execute(_ALLOCATE_VERSION, {"id": document_id})).scalar()
    return None if value is None else int(value)
