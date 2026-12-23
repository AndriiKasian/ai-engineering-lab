"""Data access for runs (Block 3.8, Tasks 3.8.2 and 3.8.3).

Statements run in the caller's session and never commit, roll back or close it.

Concurrency (ADR-0009 Block 3.8 record, C5-C6): every write of a new run
happens in admission's transaction 1 after ``lock_owner``, a transaction-scoped
advisory lock on the owner, so all admissions of one owner (and therefore of
each of its conversations) are serialized and see each other's committed rows.
The unique constraints of ``chat_runs`` and ``chat_messages`` stay the backstop
for anything that writes without the lock.

Execution (Task 3.8.3): every run state change is a conditional update, so
exactly one writer wins a transition and a repeated call changes nothing
(ADR-0009 D9). Lock order of transaction 2: the run row first, then the
attempt, then the message, usage and settlement rows; stale-run recovery
(Task 3.8.4) must take them in the same order.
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


# Execution start: the run becomes ``streaming`` in the attempt's claim
# transaction; the heartbeat is first set here (D14).
_MARK_STREAMING: Final = text(
    "UPDATE chat_runs SET status = 'streaming', heartbeat_at = now() "
    "WHERE id = :id AND status = 'admitted'"
)
_HEARTBEAT: Final = text(
    "UPDATE chat_runs SET heartbeat_at = now() "
    "WHERE id = :id AND status IN ('admitted', 'streaming')"
)
_CANCEL_REQUESTED: Final = text(
    "SELECT cancel_requested_at IS NOT NULL FROM chat_runs WHERE id = :id"
)
# The one authoritative terminal transition (D9): exactly one writer wins.
_FINISH_RUN: Final = text(
    "UPDATE chat_runs SET status = :status, terminal_code = :terminal_code, "
    "finished_at = now() WHERE id = :id AND status IN ('admitted', 'streaming') "
    "RETURNING id"
)
# Stale runs (D14, I10): all three conditions. A null heartbeat belongs to a run
# that never started, so it counts as old: such a run is recoverable once its
# deadline is five minutes past.
_STALE_PREDICATE: Final = (
    "status IN ('admitted', 'streaming') "
    "AND now() > deadline_at + :grace * interval '1 second' "
    "AND (heartbeat_at IS NULL "
    "OR heartbeat_at < now() - :heartbeat * interval '1 second')"
)
_STALE_CANDIDATES: Final = text(
    f"SELECT id FROM chat_runs WHERE {_STALE_PREDICATE} "  # noqa: S608 - constant fragments only
    "AND (CAST(:run_id AS uuid) IS NULL OR id = CAST(:run_id AS uuid)) "
    "AND (CAST(:conversation_id AS uuid) IS NULL "
    "OR conversation_id = CAST(:conversation_id AS uuid)) "
    "ORDER BY deadline_at, id LIMIT :limit"
)
# The recheck under the lock; a run another transaction holds is skipped.
_LOCK_STALE: Final = text(
    f"SELECT id FROM chat_runs WHERE id = :id AND {_STALE_PREDICATE} "  # noqa: S608 - constant fragments only
    "FOR UPDATE SKIP LOCKED"
)
# Retry admission: lock the run first, then read its state and the deadline in a
# second statement. ``now()`` is the transaction's start, which may be long before
# a lock wait ends; ``clock_timestamp()`` of a statement that runs after the lock
# is the actual time. (In one statement the select list could be evaluated before
# the lock is granted.)
_LOCK_RUN_ROW: Final = text("SELECT id FROM chat_runs WHERE id = :id FOR UPDATE")
_RUN_OPEN: Final = text(
    "SELECT status IN ('admitted', 'streaming'), clock_timestamp() < deadline_at "
    "FROM chat_runs WHERE id = :id"
)
_RUN_OF_OWNER: Final = text(
    "SELECT r.id, r.conversation_id, r.status, r.terminal_code, r.selection_mode, "
    "r.requested_model_key, r.requested_policy, r.admitted_at, r.finished_at, "
    "r.cancel_requested_at FROM chat_runs r JOIN conversations c "
    "ON c.id = r.conversation_id WHERE r.id = :id "
    "AND c.owner_kind = :owner_kind AND c.owner_id = :owner_id "
    "AND c.deleted_at IS NULL"
)
_RUN_DECISION: Final = text(
    "SELECT routing_mode, routing_requested_model_key, routing_policy, "
    "routing_reason, model_key FROM chat_attempts "
    "WHERE run_id = :id AND attempt_number = 1"
)
_RUN_ASSISTANT: Final = text(
    "SELECT id, status, position, content, created_at FROM chat_messages "
    "WHERE run_id = :id AND role = 'assistant'"
)
# Every attempt of the run with its effective usage (the I11 projection); usage
# is null where none was recorded, never zero.
_RUN_USAGE: Final = text(
    "SELECT a.attempt_number, u.usage_basis, u.input_tokens, "
    "u.cached_input_tokens, u.output_tokens, u.reasoning_tokens, "
    "u.exceeded_reservation FROM chat_attempts a "
    "LEFT JOIN chat_run_usage u ON u.attempt_id = a.id "
    "WHERE a.run_id = :id ORDER BY a.attempt_number"
)
# Idempotent and monotonic: set once, on an active run, and never again.
_REQUEST_CANCEL: Final = text(
    "UPDATE chat_runs r SET cancel_requested_at = now() FROM conversations c "
    "WHERE c.id = r.conversation_id AND c.owner_kind = :owner_kind "
    "AND c.owner_id = :owner_id AND c.deleted_at IS NULL AND r.id = :id "
    "AND r.status IN ('admitted', 'streaming') AND r.cancel_requested_at IS NULL"
)
# The claim of a run's attempt (Task 3.8.3 fix): the run row is locked first (the
# lock order of transaction 2) and must still be active; the attempt must be the
# run's own, authorized and unexpired.
_LOCK_RUN: Final = text("SELECT status FROM chat_runs WHERE id = :id FOR UPDATE")
_CLAIM_FOR_RUN: Final = text(
    "UPDATE chat_attempts SET state = 'executing', claimed_at = now() "
    "WHERE id = :id AND run_id = :run_id AND state = 'authorized' "
    "AND deadline_at > now() RETURNING claimed_at"
)
_ATTEMPT_STATE: Final = text("SELECT state FROM chat_attempts WHERE id = :id")
# Never claimed, so no provider request can have been made: closable at any
# time, also after its deadline (the claim could no longer succeed).
_FINISH_UNCLAIMED: Final = text(
    "UPDATE chat_attempts SET state = 'finished', outcome = :outcome, "
    "finished_at = now() WHERE id = :id AND state = 'authorized' RETURNING id"
)
_INSERT_ASSISTANT: Final = text(
    "INSERT INTO chat_messages (id, conversation_id, run_id, role, status, "
    "position, content) VALUES (:id, :conversation_id, :run_id, 'assistant', "
    ":status, :position, :content) RETURNING created_at"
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


async def mark_streaming(session: AsyncSession, run_id: uuid.UUID) -> None:
    """``admitted`` → ``streaming`` with the first heartbeat; otherwise a no-op."""
    await session.execute(_MARK_STREAMING, {"id": run_id})


async def touch_heartbeat(session: AsyncSession, run_id: uuid.UUID) -> None:
    await session.execute(_HEARTBEAT, {"id": run_id})


async def cancel_requested(session: AsyncSession, run_id: uuid.UUID) -> bool:
    """One read of the cancel flag; the caller closes the session at once."""
    return bool((await session.execute(_CANCEL_REQUESTED, {"id": run_id})).scalar())


async def finish_run(
    session: AsyncSession,
    run_id: uuid.UUID,
    *,
    status: str,
    terminal_code: str | None,
) -> bool:
    """The conditional terminal transition; False if another writer won it."""
    result = await session.execute(
        _FINISH_RUN,
        {"id": run_id, "status": status, "terminal_code": terminal_code},
    )
    return result.scalar_one_or_none() is not None


async def insert_assistant_message(
    session: AsyncSession,
    *,
    conversation_id: uuid.UUID,
    run_id: uuid.UUID,
    position: int,
    status: str,
    content: str,
) -> tuple[uuid.UUID, datetime]:
    """The run's assistant message (``complete`` or ``incomplete``)."""
    message_id = uuid.uuid4()
    created_at: datetime = (
        await session.execute(
            _INSERT_ASSISTANT,
            {
                "id": message_id,
                "conversation_id": conversation_id,
                "run_id": run_id,
                "status": status,
                "position": position,
                "content": content,
            },
        )
    ).scalar_one()
    return message_id, created_at


async def claim_attempt_for_run(
    session: AsyncSession, run_id: uuid.UUID, attempt_id: uuid.UUID
) -> datetime | None:
    """Claim an attempt for its own, still active run; None if not claimable.

    A terminal run, another run's attempt, an attempt that is not authorized and
    an expired one are all refused without any change.
    """
    status = (await session.execute(_LOCK_RUN, {"id": run_id})).scalar_one_or_none()
    if status not in ("admitted", "streaming"):
        return None
    claimed: datetime | None = (
        await session.execute(_CLAIM_FOR_RUN, {"id": attempt_id, "run_id": run_id})
    ).scalar_one_or_none()
    return claimed


async def attempt_state(session: AsyncSession, attempt_id: uuid.UUID) -> str | None:
    """The durable state of an attempt; None if its row does not exist."""
    value = (
        await session.execute(_ATTEMPT_STATE, {"id": attempt_id})
    ).scalar_one_or_none()
    return None if value is None else str(value)


async def finish_unclaimed(
    session: AsyncSession, attempt_id: uuid.UUID, *, outcome: str
) -> bool:
    """``authorized`` → ``finished``; False if the attempt was claimed or closed."""
    result = await session.execute(
        _FINISH_UNCLAIMED, {"id": attempt_id, "outcome": outcome}
    )
    return result.scalar_one_or_none() is not None


async def stale_run_ids(
    session: AsyncSession,
    *,
    grace_seconds: int,
    heartbeat_seconds: int,
    limit: int,
    run_id: uuid.UUID | None = None,
    conversation_id: uuid.UUID | None = None,
) -> list[uuid.UUID]:
    """Up to ``limit`` candidate runs, oldest deadline first (no locks taken)."""
    rows = await session.execute(
        _STALE_CANDIDATES,
        {
            "grace": grace_seconds,
            "heartbeat": heartbeat_seconds,
            "limit": limit,
            "run_id": run_id,
            "conversation_id": conversation_id,
        },
    )
    return [row[0] for row in rows]


async def lock_stale_run(
    session: AsyncSession,
    run_id: uuid.UUID,
    *,
    grace_seconds: int,
    heartbeat_seconds: int,
) -> bool:
    """Lock the run if it is still stale; False if not, or if another holds it."""
    row = await session.execute(
        _LOCK_STALE,
        {"id": run_id, "grace": grace_seconds, "heartbeat": heartbeat_seconds},
    )
    return row.first() is not None


async def lock_open_run(session: AsyncSession, run_id: uuid.UUID) -> str:
    """Lock the run; ``open``, ``terminal``, ``expired`` or ``missing``.

    The deadline is judged at the actual time after the lock is held, never at
    the start of the transaction, so a wait for the lock cannot hide an expiry.
    """
    if (await session.execute(_LOCK_RUN_ROW, {"id": run_id})).first() is None:
        return "missing"
    row = (await session.execute(_RUN_OPEN, {"id": run_id})).one()
    if not row[0]:
        return "terminal"
    return "open" if row[1] else "expired"


@dataclass(frozen=True, slots=True)
class RunRecord:
    id: uuid.UUID
    conversation_id: uuid.UUID
    status: str
    terminal_code: str | None
    selection_mode: str
    requested_model_key: str | None
    requested_policy: str | None
    admitted_at: datetime
    finished_at: datetime | None
    cancel_requested_at: datetime | None


@dataclass(frozen=True, slots=True)
class DecisionRecord:
    mode: str | None
    requested_model_key: str | None
    policy: str | None
    reason: str | None
    model_key: str


@dataclass(frozen=True, slots=True)
class AssistantRecord:
    id: uuid.UUID
    status: str
    position: int
    content: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class AttemptUsageRecord:
    attempt_number: int
    usage_basis: str | None
    input_tokens: int | None
    cached_input_tokens: int | None
    output_tokens: int | None
    reasoning_tokens: int | None
    exceeded_reservation: bool | None


@dataclass(frozen=True, slots=True)
class RunSnapshot:
    run: RunRecord
    decision: DecisionRecord | None
    assistant: AssistantRecord | None
    attempts: list[AttemptUsageRecord]


async def run_of_owner(
    session: AsyncSession, run_id: uuid.UUID, owner: Owner
) -> RunRecord | None:
    """The run if its conversation belongs to ``owner``; unknown and foreign alike
    are None."""
    row = (
        await session.execute(
            _RUN_OF_OWNER,
            {"id": run_id, "owner_kind": owner.kind, "owner_id": owner.id},
        )
    ).first()
    return None if row is None else RunRecord(*row)


async def run_snapshot(
    session: AsyncSession, run_id: uuid.UUID, owner: Owner
) -> RunSnapshot | None:
    """The run with its decision, assistant message and attempt usage.

    The caller reads inside one ``REPEATABLE READ`` transaction, so the parts
    are one coherent persisted state.
    """
    run = await run_of_owner(session, run_id, owner)
    if run is None:
        return None
    decision_row = (await session.execute(_RUN_DECISION, {"id": run_id})).first()
    assistant_row = (await session.execute(_RUN_ASSISTANT, {"id": run_id})).first()
    usage_rows = await session.execute(_RUN_USAGE, {"id": run_id})
    return RunSnapshot(
        run=run,
        decision=(
            None
            if decision_row is None
            else DecisionRecord(
                mode=decision_row[0],
                requested_model_key=decision_row[1],
                policy=decision_row[2],
                reason=decision_row[3],
                model_key=decision_row[4],
            )
        ),
        assistant=None if assistant_row is None else AssistantRecord(*assistant_row),
        attempts=[AttemptUsageRecord(*row) for row in usage_rows],
    )


async def request_cancel(
    session: AsyncSession, run_id: uuid.UUID, owner: Owner
) -> bool:
    """Set ``cancel_requested_at`` once on an active, owned run.

    True only for the call that set it. A terminal run, a repeated request and
    a foreign or unknown run change nothing.
    """
    result = await session.execute(
        _REQUEST_CANCEL,
        {"id": run_id, "owner_kind": owner.kind, "owner_id": owner.id},
    )
    return bool(result.rowcount)  # type: ignore[attr-defined]
