"""Data access for run admission (Block 3.8, Task 3.8.2).

Statements run in the caller's session and never commit, roll back or close it.

Concurrency (ADR-0009 Block 3.8 record, C5-C6): every write of a new run
happens in admission's transaction 1 after ``lock_owner``, a transaction-scoped
advisory lock on the owner, so all admissions of one owner (and therefore of
each of its conversations) are serialized and see each other's committed rows.
The unique constraints of ``chat_runs`` and ``chat_messages`` stay the backstop
for anything that writes without the lock.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Final

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.conversations.infrastructure.conversations import Owner

# One lock per owner, in a namespace of its own; a hash collision only
# serializes two unrelated owners, never lets two admissions of one owner race.
_LOCK_OWNER: Final = text(
    "SELECT pg_advisory_xact_lock(hashtextextended("
    "'aiel.chat_owner:' || :owner_kind || ':' || :owner_id, 0))"
)
_RUN_BY_KEY: Final = text(
    "SELECT id, request_fingerprint FROM chat_runs "
    "WHERE conversation_id = :conversation_id "
    "AND client_request_id = :client_request_id"
)
_ACTIVE_IN_CONVERSATION: Final = text(
    "SELECT EXISTS (SELECT 1 FROM chat_runs WHERE conversation_id = :conversation_id "
    "AND status IN ('admitted', 'streaming'))"
)
_ACTIVE_FOR_OWNER: Final = text(
    "SELECT count(*) FROM chat_runs r JOIN conversations c "
    "ON c.id = r.conversation_id WHERE c.owner_kind = :owner_kind "
    "AND c.owner_id = :owner_id AND r.status IN ('admitted', 'streaming')"
)
_LAST_POSITION: Final = text(
    "SELECT coalesce(max(position), 0) FROM chat_messages "
    "WHERE conversation_id = :conversation_id"
)
# Completed exchanges only: the user message and the complete assistant message
# of each completed run, newest first, as long as their content fits the byte
# budget (whole exchanges; the first one that does not fit ends the history).
_HISTORY: Final = text(
    "SELECT user_content, assistant_content FROM ("
    "SELECT u.position, u.content AS user_content, a.content AS assistant_content, "
    "sum(octet_length(u.content) + octet_length(a.content)) "
    "OVER (ORDER BY u.position DESC) AS used "
    "FROM chat_runs r "
    "JOIN chat_messages u ON u.run_id = r.id AND u.role = 'user' "
    "JOIN chat_messages a ON a.run_id = r.id AND a.role = 'assistant' "
    "AND a.status = 'complete' "
    "WHERE r.conversation_id = :conversation_id AND r.status = 'completed'"
    ") exchanges WHERE used <= :budget ORDER BY position"
)
_INSERT_RUN: Final = text(
    "INSERT INTO chat_runs (id, conversation_id, client_request_id, "
    "request_fingerprint, selection_mode, requested_model_key, requested_policy, "
    "prompt_version, context_through_position, deadline_at) VALUES (:id, "
    ":conversation_id, :client_request_id, :request_fingerprint, :selection_mode, "
    ":requested_model_key, :requested_policy, :prompt_version, "
    ":context_through_position, :deadline_at)"
)
_INSERT_MESSAGE: Final = text(
    "INSERT INTO chat_messages (id, conversation_id, run_id, role, status, "
    "position, content) VALUES (:id, :conversation_id, :run_id, :role, :status, "
    ":position, :content)"
)


@dataclass(frozen=True, slots=True)
class ExistingRun:
    id: uuid.UUID
    request_fingerprint: bytes


@dataclass(frozen=True, slots=True)
class NewRun:
    id: uuid.UUID
    conversation_id: uuid.UUID
    client_request_id: uuid.UUID
    request_fingerprint: bytes
    selection_mode: str
    requested_model_key: str | None
    requested_policy: str | None
    prompt_version: str
    context_through_position: int
    deadline_at: datetime


async def lock_owner(session: AsyncSession, owner: Owner) -> None:
    await session.execute(
        _LOCK_OWNER, {"owner_kind": owner.kind, "owner_id": str(owner.id)}
    )


async def run_by_key(
    session: AsyncSession, conversation_id: uuid.UUID, client_request_id: uuid.UUID
) -> ExistingRun | None:
    row = (
        await session.execute(
            _RUN_BY_KEY,
            {
                "conversation_id": conversation_id,
                "client_request_id": client_request_id,
            },
        )
    ).first()
    return None if row is None else ExistingRun(row[0], bytes(row[1]))


async def active_run_in_conversation(
    session: AsyncSession, conversation_id: uuid.UUID
) -> bool:
    result = await session.execute(
        _ACTIVE_IN_CONVERSATION, {"conversation_id": conversation_id}
    )
    return bool(result.scalar_one())


async def active_runs_of_owner(session: AsyncSession, owner: Owner) -> int:
    result = await session.execute(
        _ACTIVE_FOR_OWNER, {"owner_kind": owner.kind, "owner_id": owner.id}
    )
    return int(result.scalar_one())


async def last_position(session: AsyncSession, conversation_id: uuid.UUID) -> int:
    result = await session.execute(_LAST_POSITION, {"conversation_id": conversation_id})
    return int(result.scalar_one())


async def history_within(
    session: AsyncSession, conversation_id: uuid.UUID, budget_bytes: int
) -> list[tuple[str, str]]:
    """Completed exchanges (user, assistant), oldest first, within the budget."""
    if budget_bytes <= 0:
        return []
    result = await session.execute(
        _HISTORY, {"conversation_id": conversation_id, "budget": budget_bytes}
    )
    return [(str(row[0]), str(row[1])) for row in result]


async def insert_run(session: AsyncSession, run: NewRun) -> None:
    await session.execute(
        _INSERT_RUN,
        {
            "id": run.id,
            "conversation_id": run.conversation_id,
            "client_request_id": run.client_request_id,
            "request_fingerprint": run.request_fingerprint,
            "selection_mode": run.selection_mode,
            "requested_model_key": run.requested_model_key,
            "requested_policy": run.requested_policy,
            "prompt_version": run.prompt_version,
            "context_through_position": run.context_through_position,
            "deadline_at": run.deadline_at,
        },
    )


async def insert_user_message(
    session: AsyncSession,
    *,
    conversation_id: uuid.UUID,
    run_id: uuid.UUID,
    position: int,
    content: str,
) -> uuid.UUID:
    message_id = uuid.uuid4()
    await session.execute(
        _INSERT_MESSAGE,
        {
            "id": message_id,
            "conversation_id": conversation_id,
            "run_id": run_id,
            "role": "user",
            "status": "complete",
            "position": position,
            "content": content,
        },
    )
    return message_id
