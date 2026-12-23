"""Data access for conversations, runs and messages (Block 3.8, Task 3.8.1).

Every read is owner-scoped: the owner (kind and ID) comes from the server-side
principal and is part of each query, so another owner's conversation is simply
not found. Statements run in the caller's session and never commit, roll back
or close it.

A logically deleted conversation (``deleted_at`` set) is invisible to every
read here, exactly like an unknown or foreign one.

Ordering is deterministic: conversations by ``(created_at, id)`` descending,
messages by ``position`` (unique per conversation).
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Final

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession

_INSERT_CONVERSATION: Final = text(
    "INSERT INTO conversations (id, owner_kind, owner_id) "
    "VALUES (:id, :owner_kind, :owner_id)"
)
_CONVERSATION: Final = text(
    "SELECT id, created_at, title FROM conversations "
    "WHERE id = :id AND owner_kind = :owner_kind AND owner_id = :owner_id "
    "AND deleted_at IS NULL"
)
_CONVERSATIONS_FIRST: Final = text(
    "SELECT id, created_at, title FROM conversations "
    "WHERE owner_kind = :owner_kind AND owner_id = :owner_id "
    "AND deleted_at IS NULL "
    "ORDER BY created_at DESC, id DESC LIMIT :limit"
)
_CONVERSATIONS_AFTER: Final = text(
    "SELECT id, created_at, title FROM conversations "
    "WHERE owner_kind = :owner_kind AND owner_id = :owner_id "
    "AND deleted_at IS NULL "
    "AND (created_at, id) < (:created_at, :id) "
    "ORDER BY created_at DESC, id DESC LIMIT :limit"
)
# Conversation management: both statements touch only the columns the runtime
# role may update and re-test ownership and deletion state in the statement
# itself, so a deleted, unknown or foreign conversation changes nothing.
_RENAME: Final = text(
    "UPDATE conversations SET title = :title "
    "WHERE id = :id AND owner_kind = :owner_kind AND owner_id = :owner_id "
    "AND deleted_at IS NULL RETURNING id, created_at, title"
)
_SOFT_DELETE: Final = text(
    "UPDATE conversations SET deleted_at = now() "
    "WHERE id = :id AND owner_kind = :owner_kind AND owner_id = :owner_id "
    "AND deleted_at IS NULL"
)
_MESSAGES: Final = text(
    "SELECT id, run_id, role, status, position, content, created_at "
    "FROM chat_messages WHERE conversation_id = :conversation_id "
    "AND position < :before ORDER BY position DESC LIMIT :limit"
)
# Run summaries: the routing view comes from the run's first attempt (every
# attempt of a run carries the same routing record).
_RUN_SUMMARIES: Final = text(
    "SELECT r.id, r.status, r.terminal_code, r.selection_mode, "
    "r.requested_model_key, r.requested_policy, r.admitted_at, r.finished_at, "
    "a.model_key, a.routing_reason "
    "FROM chat_runs r LEFT JOIN chat_attempts a "
    "ON a.run_id = r.id AND a.attempt_number = 1 "
    "WHERE r.conversation_id = :conversation_id AND r.id IN :run_ids "
    "ORDER BY r.admitted_at, r.id"
).bindparams(bindparam("run_ids", expanding=True))

# Larger than any message position the database can hold (``integer``).
NO_POSITION_LIMIT: Final = 2_147_483_647


@dataclass(frozen=True, slots=True)
class Owner:
    """The server-side owner of conversations: principal kind and ID."""

    kind: str
    id: uuid.UUID


@dataclass(frozen=True, slots=True)
class ConversationRow:
    id: uuid.UUID
    created_at: datetime
    title: str | None


@dataclass(frozen=True, slots=True)
class MessageRow:
    id: uuid.UUID
    run_id: uuid.UUID
    role: str
    status: str
    position: int
    content: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class RunSummaryRow:
    id: uuid.UUID
    status: str
    terminal_code: str | None
    selection_mode: str
    requested_model_key: str | None
    requested_policy: str | None
    admitted_at: datetime
    finished_at: datetime | None
    model_key: str | None
    routing_reason: str | None


def _owner(owner: Owner) -> dict[str, object]:
    return {"owner_kind": owner.kind, "owner_id": owner.id}


async def insert_conversation(
    session: AsyncSession, conversation_id: uuid.UUID, owner: Owner
) -> None:
    await session.execute(
        _INSERT_CONVERSATION, {"id": conversation_id, **_owner(owner)}
    )


async def get_conversation(
    session: AsyncSession, conversation_id: uuid.UUID, owner: Owner
) -> ConversationRow | None:
    row = (
        await session.execute(_CONVERSATION, {"id": conversation_id, **_owner(owner)})
    ).first()
    return None if row is None else ConversationRow(*row)


async def list_conversations(
    session: AsyncSession,
    owner: Owner,
    *,
    limit: int,
    after: tuple[datetime, uuid.UUID] | None,
) -> list[ConversationRow]:
    """Newest first; ``after`` continues strictly after a returned row."""
    if after is None:
        result = await session.execute(
            _CONVERSATIONS_FIRST, {"limit": limit, **_owner(owner)}
        )
    else:
        result = await session.execute(
            _CONVERSATIONS_AFTER,
            {
                "limit": limit,
                "created_at": after[0],
                "id": after[1],
                **_owner(owner),
            },
        )
    return [ConversationRow(*row) for row in result]


async def list_messages(
    session: AsyncSession, conversation_id: uuid.UUID, *, before: int, limit: int
) -> list[MessageRow]:
    """Messages with ``position < before``, newest first (the caller reverses)."""
    result = await session.execute(
        _MESSAGES,
        {"conversation_id": conversation_id, "before": before, "limit": limit},
    )
    return [MessageRow(*row) for row in result]


async def run_summaries(
    session: AsyncSession, conversation_id: uuid.UUID, run_ids: list[uuid.UUID]
) -> list[RunSummaryRow]:
    if not run_ids:
        return []
    result = await session.execute(
        _RUN_SUMMARIES, {"conversation_id": conversation_id, "run_ids": run_ids}
    )
    return [RunSummaryRow(*row) for row in result]


async def rename_conversation(
    session: AsyncSession, conversation_id: uuid.UUID, owner: Owner, title: str
) -> ConversationRow | None:
    """Set the title; ``None`` if the conversation is unknown, foreign or deleted."""
    row = (
        await session.execute(
            _RENAME, {"id": conversation_id, "title": title, **_owner(owner)}
        )
    ).first()
    return None if row is None else ConversationRow(*row)


async def soft_delete_conversation(
    session: AsyncSession, conversation_id: uuid.UUID, owner: Owner
) -> bool:
    """Mark the conversation deleted; whether this statement changed a row."""
    result = await session.execute(
        _SOFT_DELETE, {"id": conversation_id, **_owner(owner)}
    )
    return bool(result.rowcount)  # type: ignore[attr-defined]
