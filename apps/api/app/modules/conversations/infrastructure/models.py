"""Tables owned by the conversations module (Block 3.6; ADR-0009 D1, D9-D10).

``chat_attempts`` holds one row per provider attempt. The attempt is the unit
of single-use execution: ``authorized`` → ``executing`` (the claim, before any
provider request) → ``finished``. Its row records the absolute deadline shared
by the claim and the gateway, the reservation it holds and the attribution a
usage record needs, but no prompt or response content.

``run_id`` identifies the logical run. Runs, conversations and messages are
Block 3.8; until then ``run_id`` has no foreign key. The reservation lives in
the identity module (``budget_reservations.attempt_id`` is unique); there is no
foreign key across modules. The runtime role may read and insert rows, update
only the lifecycle columns (``state``, ``outcome``, ``error_code``,
``claimed_at``, ``finished_at``; Block 3.7) and not delete them, so the
attribution and routing metadata of an attempt cannot be rewritten.

Routing metadata (Block 3.7): the routing decision the attempt was admitted
with, shared by all attempts of a run. Rows from Block 3.6 have
``routing_status = 'unavailable'``; every new row must be ``recorded``.
"""

import uuid
from datetime import datetime
from typing import Final

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.base import Base
from app.infrastructure.telemetry import routing_shape_sql

ATTEMPT_STATES: Final = ("authorized", "executing", "finished")
MAX_ATTEMPTS_PER_RUN: Final = 3


class ChatAttempt(Base):
    """One provider attempt of a run."""

    __tablename__ = "chat_attempts"
    __table_args__ = (
        UniqueConstraint("run_id", "attempt_number"),
        UniqueConstraint("reservation_id"),
        CheckConstraint(
            "state IN ('authorized', 'executing', 'finished')", name="state_known"
        ),
        CheckConstraint(
            f"attempt_number BETWEEN 1 AND {MAX_ATTEMPTS_PER_RUN}",
            name="attempt_number_range",
        ),
        CheckConstraint(
            "principal_kind IN ('private', 'demo')", name="principal_kind_known"
        ),
        CheckConstraint(
            "(state = 'authorized') = (claimed_at IS NULL) OR "
            "(state = 'finished' AND claimed_at IS NULL)",
            name="claim_matches_state",
        ),
        CheckConstraint(
            "(state = 'finished') = (finished_at IS NOT NULL AND outcome IS NOT NULL)",
            name="finish_complete",
        ),
        CheckConstraint(
            "outcome IS NULL OR outcome ~ '^[a-z][a-z_]*$'", name="outcome_format"
        ),
        CheckConstraint(
            "error_code IS NULL OR error_code ~ '^[a-z][a-z0-9_]*$'",
            name="error_code_format",
        ),
        CheckConstraint("reserved_micro_usd >= 0", name="reserved_not_negative"),
        CheckConstraint("deadline_at > created_at", name="deadline_after_creation"),
        CheckConstraint(
            "routing_status IN ('recorded', 'unavailable')",
            name="routing_status_known",
        ),
        CheckConstraint(routing_shape_sql(), name="routing_shape"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    run_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    attempt_number: Mapped[int] = mapped_column(SmallInteger)
    principal_kind: Mapped[str] = mapped_column(String(16))
    principal_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    model_key: Mapped[str] = mapped_column(String(96))
    registry_version: Mapped[str] = mapped_column(String(64))
    pricing_version: Mapped[str] = mapped_column(String(128))
    reservation_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    reserved_micro_usd: Mapped[int] = mapped_column(BigInteger)
    estimated_input_tokens: Mapped[int] = mapped_column(Integer)
    max_output_tokens: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(16))
    outcome: Mapped[str | None] = mapped_column(String(32))
    error_code: Mapped[str | None] = mapped_column(String(48))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    deadline_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    routing_status: Mapped[str] = mapped_column(String(16))
    routing_mode: Mapped[str | None] = mapped_column(String(16))
    routing_requested_model_key: Mapped[str | None] = mapped_column(String(96))
    routing_policy: Mapped[str | None] = mapped_column(String(32))
    routing_reason: Mapped[str | None] = mapped_column(String(48))
    routing_candidate_count: Mapped[int | None] = mapped_column(SmallInteger)
    routing_eligible_count: Mapped[int | None] = mapped_column(SmallInteger)
    routing_estimated_micro_usd: Mapped[int | None] = mapped_column(BigInteger)
    routing_budget_snapshot_micro_usd: Mapped[int | None] = mapped_column(BigInteger)
    routing_policy_version: Mapped[str | None] = mapped_column(String(64))


# --- conversations, runs and messages (Block 3.8) --------------------------------

OWNER_KINDS: Final = ("private", "demo")
RUN_STATUSES: Final = ("admitted", "streaming", "completed", "cancelled", "failed")
ACTIVE_RUN_STATUSES: Final = ("admitted", "streaming")
# Cancelled runs: ``cancel_requested`` or ``client_disconnected``; failed runs:
# the safe provider, gateway or admission code, or ``interrupted`` (recovery).
RUN_CANCEL_CODES: Final = ("cancel_requested", "client_disconnected")
MESSAGE_ROLES: Final = ("user", "assistant")
MESSAGE_STATUSES: Final = ("complete", "incomplete")
# A stored message is bounded independently of the request limits (16 KiB per
# user message at most; assistant text is bounded by the output caps).
MAX_MESSAGE_BYTES: Final = 262_144
MAX_TITLE_LENGTH: Final = 100
ROUTING_POLICIES: Final = ("rule.cost_first", "rule.balanced", "budget.aware")


def _quoted(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{value}'" for value in values)


class Conversation(Base):
    """A conversation, owned by one principal (private user or demo session).

    Ownership is stated once, here; runs and messages reach it through their
    conversation. ``owner_id`` is the private user's ID or the demo session's ID;
    there is no foreign key across modules (identity owns those tables).
    Runtime privileges: ``SELECT``; ``INSERT`` of ``id``, ``owner_kind`` and
    ``owner_id`` only (``created_at`` is server-set); ``UPDATE`` of ``title`` and
    ``deleted_at`` only; no ``DELETE``.

    ``title`` is the owner's optional name (at most 100 characters; ``NULL`` shows
    the default label). ``deleted_at`` marks a logical deletion: the conversation
    leaves every user-facing operation, and nothing is physically removed
    (retention and erasure are Stage 10; ADR-0009 conversation management).
    """

    __tablename__ = "conversations"
    __table_args__ = (
        CheckConstraint(
            f"owner_kind IN ({_quoted(OWNER_KINDS)})", name="owner_kind_known"
        ),
        CheckConstraint(
            f"title IS NULL OR char_length(title) BETWEEN 1 AND {MAX_TITLE_LENGTH}",
            name="title_length",
        ),
        Index(
            "ix_conversations_owner_created",
            "owner_kind",
            "owner_id",
            "created_at",
            "id",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    owner_kind: Mapped[str] = mapped_column(String(16))
    owner_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    title: Mapped[str | None] = mapped_column(String(MAX_TITLE_LENGTH))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ChatRun(Base):
    """One logical run: a user message, its routing selection and its outcome.

    The routing decision is recorded on the run's attempts (``chat_attempts``,
    the same record for every attempt of a run), not repeated here. The link
    ``chat_attempts.run_id`` has no foreign key: it is enforced by the
    application, so that the attempts made before runs existed (Block 3.6
    inference verification) stay as they are.

    Status changes only through conditional updates (ADR-0009 D9):
    ``admitted`` → ``streaming`` → ``completed`` | ``cancelled`` | ``failed``.
    A new run is always ``admitted`` (the column default; the runtime role
    cannot insert ``status``). At most one run per conversation is active.
    """

    __tablename__ = "chat_runs"
    __table_args__ = (
        UniqueConstraint("conversation_id", "client_request_id"),
        # Target of the messages' composite foreign key (run in conversation).
        UniqueConstraint("id", "conversation_id"),
        CheckConstraint(f"status IN ({_quoted(RUN_STATUSES)})", name="status_known"),
        CheckConstraint(
            "terminal_code IS NULL OR (terminal_code ~ '^[a-z][a-z0-9_]*$' "
            "AND (status <> 'cancelled' OR terminal_code IN "
            f"({_quoted(RUN_CANCEL_CODES)})))",
            name="terminal_code_format",
        ),
        CheckConstraint(
            "(status IN ('admitted', 'streaming')) = (finished_at IS NULL) "
            "AND (status IN ('admitted', 'streaming', 'completed')) "
            "= (terminal_code IS NULL)",
            name="terminal_complete",
        ),
        CheckConstraint(
            "(selection_mode = 'manual' AND requested_model_key IS NOT NULL "
            "AND requested_policy IS NULL) OR (selection_mode = 'automatic' "
            "AND requested_model_key IS NULL "
            f"AND requested_policy IN ({_quoted(ROUTING_POLICIES)}))",
            name="selection_shape",
        ),
        CheckConstraint(
            "octet_length(request_fingerprint) = 32", name="fingerprint_length"
        ),
        CheckConstraint(
            "context_through_position >= 0", name="context_position_not_negative"
        ),
        CheckConstraint("deadline_at > admitted_at", name="deadline_after_admission"),
        Index(
            "uq_chat_runs_one_active_per_conversation",
            "conversation_id",
            unique=True,
            postgresql_where=text(f"status IN ({_quoted(ACTIVE_RUN_STATUSES)})"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("conversations.id")
    )
    client_request_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    request_fingerprint: Mapped[bytes] = mapped_column(LargeBinary)
    selection_mode: Mapped[str] = mapped_column(String(16))
    requested_model_key: Mapped[str | None] = mapped_column(String(96))
    requested_policy: Mapped[str | None] = mapped_column(String(32))
    prompt_version: Mapped[str] = mapped_column(String(64))
    # The highest message position the run's context was assembled from; the
    # admission transaction checks it is still the conversation's latest.
    context_through_position: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), server_default="admitted")
    terminal_code: Mapped[str | None] = mapped_column(String(48))
    admitted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    deadline_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    cancel_requested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ChatMessage(Base):
    """A user or assistant message of a run (insert-only for the runtime role).

    The composite foreign key ``(run_id, conversation_id)`` makes a message
    belong to the same conversation as its run. Each run has one user message
    and at most one assistant message; ``position`` orders the conversation.
    Content is stored in plaintext (Block 3.8, development scope): integrity is
    protected by privileges, confidentiality by database access control only;
    retention, deletion and backup protection are Stage 10.
    """

    __tablename__ = "chat_messages"
    __table_args__ = (
        UniqueConstraint("conversation_id", "position"),
        UniqueConstraint("run_id", "role"),
        ForeignKeyConstraint(
            ["run_id", "conversation_id"],
            ["chat_runs.id", "chat_runs.conversation_id"],
        ),
        CheckConstraint(f"role IN ({_quoted(MESSAGE_ROLES)})", name="role_known"),
        CheckConstraint(
            f"status IN ({_quoted(MESSAGE_STATUSES)})", name="status_known"
        ),
        CheckConstraint(
            "role = 'assistant' OR status = 'complete'", name="user_message_complete"
        ),
        CheckConstraint("position >= 1", name="position_positive"),
        CheckConstraint(
            f"octet_length(content) BETWEEN 1 AND {MAX_MESSAGE_BYTES}",
            name="content_length",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    conversation_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    run_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    role: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16))
    position: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
