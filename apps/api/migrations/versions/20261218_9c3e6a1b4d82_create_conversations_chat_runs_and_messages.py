"""create conversations, chat runs and messages

Revision ID: 9c3e6a1b4d82
Revises: 8b2d5f0a3c71
Create Date: 2026-12-17 23:29:11.019570+00:00

Block 3.8, Task 3.8.1 (ADR-0009 D14; implementation record C1-C4). Three tables
owned by the conversations module:

- ``conversations``: the owner (``owner_kind``, ``owner_id``) stated once.
- ``chat_runs``: one row per logical run, linked to its conversation; at most
  one active run per conversation (partial unique index); a client request ID
  is unique per conversation (idempotency).
- ``chat_messages``: insert-only messages; the composite foreign key
  ``(run_id, conversation_id)`` keeps a message in its run's conversation.

``chat_attempts.run_id`` deliberately gets no foreign key: the attempts made
before runs existed (Block 3.6 inference verification) stay as they are, and
the application enforces the link for new attempts. No existing row changes.

Runtime privileges (``aiel_app``) replace the default table-wide privileges:

- ``conversations``: ``SELECT``; ``INSERT`` of ``id``, ``owner_kind``,
  ``owner_id`` (``created_at`` is server-set).
- ``chat_runs``: ``SELECT``; ``INSERT`` without ``status`` (always
  ``admitted``), timestamps set by the server or by later transitions, and
  ``terminal_code``; ``UPDATE`` of ``status``, ``terminal_code``,
  ``cancel_requested_at``, ``heartbeat_at`` and ``finished_at`` only.
- ``chat_messages``: ``SELECT``; ``INSERT`` without ``created_at``.

No ``DELETE`` or ``TRUNCATE`` on any of them; retention and deletion are
Stage 10.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# Revision identifiers, used by Alembic.
revision: str = "9c3e6a1b4d82"
down_revision: str | Sequence[str] | None = "8b2d5f0a3c71"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "conversations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_kind", sa.String(length=16), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "owner_kind IN ('private', 'demo')",
            name=op.f("ck_conversations_owner_kind_known"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_conversations")),
    )
    op.create_index(
        "ix_conversations_owner_created",
        "conversations",
        ["owner_kind", "owner_id", "created_at", "id"],
        unique=False,
    )
    op.create_table(
        "chat_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("client_request_id", sa.Uuid(), nullable=False),
        sa.Column("request_fingerprint", sa.LargeBinary(), nullable=False),
        sa.Column("selection_mode", sa.String(length=16), nullable=False),
        sa.Column("requested_model_key", sa.String(length=96), nullable=True),
        sa.Column("requested_policy", sa.String(length=32), nullable=True),
        sa.Column("prompt_version", sa.String(length=64), nullable=False),
        sa.Column("context_through_position", sa.Integer(), nullable=False),
        sa.Column(
            "status", sa.String(length=16), server_default="admitted", nullable=False
        ),
        sa.Column("terminal_code", sa.String(length=48), nullable=True),
        sa.Column(
            "admitted_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("deadline_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("cancel_requested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(selection_mode = 'manual' AND requested_model_key IS NOT NULL "
            "AND requested_policy IS NULL) OR (selection_mode = 'automatic' "
            "AND requested_model_key IS NULL AND requested_policy IN "
            "('rule.cost_first', 'rule.balanced', 'budget.aware'))",
            name=op.f("ck_chat_runs_selection_shape"),
        ),
        sa.CheckConstraint(
            "(status IN ('admitted', 'streaming')) = (finished_at IS NULL) "
            "AND (status IN ('admitted', 'streaming', 'completed')) "
            "= (terminal_code IS NULL)",
            name=op.f("ck_chat_runs_terminal_complete"),
        ),
        sa.CheckConstraint(
            "status IN ('admitted', 'streaming', 'completed', 'cancelled', 'failed')",
            name=op.f("ck_chat_runs_status_known"),
        ),
        sa.CheckConstraint(
            "terminal_code IS NULL OR (terminal_code ~ '^[a-z][a-z0-9_]*$' "
            "AND (status <> 'cancelled' OR terminal_code IN "
            "('cancel_requested', 'client_disconnected')))",
            name=op.f("ck_chat_runs_terminal_code_format"),
        ),
        sa.CheckConstraint(
            "context_through_position >= 0",
            name=op.f("ck_chat_runs_context_position_not_negative"),
        ),
        sa.CheckConstraint(
            "deadline_at > admitted_at",
            name=op.f("ck_chat_runs_deadline_after_admission"),
        ),
        sa.CheckConstraint(
            "octet_length(request_fingerprint) = 32",
            name=op.f("ck_chat_runs_fingerprint_length"),
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["conversations.id"],
            name=op.f("fk_chat_runs_conversation_id_conversations"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_chat_runs")),
        sa.UniqueConstraint(
            "conversation_id",
            "client_request_id",
            name=op.f("uq_chat_runs_conversation_id_client_request_id"),
        ),
        sa.UniqueConstraint(
            "id", "conversation_id", name=op.f("uq_chat_runs_id_conversation_id")
        ),
    )
    op.create_index(
        "uq_chat_runs_one_active_per_conversation",
        "chat_runs",
        ["conversation_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('admitted', 'streaming')"),
    )
    op.create_table(
        "chat_messages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "role = 'assistant' OR status = 'complete'",
            name=op.f("ck_chat_messages_user_message_complete"),
        ),
        sa.CheckConstraint(
            "role IN ('user', 'assistant')", name=op.f("ck_chat_messages_role_known")
        ),
        sa.CheckConstraint(
            "status IN ('complete', 'incomplete')",
            name=op.f("ck_chat_messages_status_known"),
        ),
        sa.CheckConstraint(
            "octet_length(content) BETWEEN 1 AND 262144",
            name=op.f("ck_chat_messages_content_length"),
        ),
        sa.CheckConstraint(
            "position >= 1", name=op.f("ck_chat_messages_position_positive")
        ),
        sa.ForeignKeyConstraint(
            ["run_id", "conversation_id"],
            ["chat_runs.id", "chat_runs.conversation_id"],
            name=op.f("fk_chat_messages_run_id_conversation_id_chat_runs"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_chat_messages")),
        sa.UniqueConstraint(
            "conversation_id",
            "position",
            name=op.f("uq_chat_messages_conversation_id_position"),
        ),
        sa.UniqueConstraint(
            "run_id", "role", name=op.f("uq_chat_messages_run_id_role")
        ),
    )
    for table in ("conversations", "chat_runs", "chat_messages"):
        op.execute(f"REVOKE ALL ON {table} FROM aiel_app")
        op.execute(f"GRANT SELECT ON {table} TO aiel_app")
    op.execute("GRANT INSERT (id, owner_kind, owner_id) ON conversations TO aiel_app")
    op.execute(
        "GRANT INSERT (id, conversation_id, client_request_id, request_fingerprint, "
        "selection_mode, requested_model_key, requested_policy, prompt_version, "
        "context_through_position, deadline_at) ON chat_runs TO aiel_app"
    )
    op.execute(
        "GRANT UPDATE (status, terminal_code, cancel_requested_at, heartbeat_at, "
        "finished_at) ON chat_runs TO aiel_app"
    )
    op.execute(
        "GRANT INSERT (id, conversation_id, run_id, role, status, position, content) "
        "ON chat_messages TO aiel_app"
    )


def downgrade() -> None:
    op.drop_table("chat_messages")
    op.drop_index(
        "uq_chat_runs_one_active_per_conversation",
        table_name="chat_runs",
        postgresql_where=sa.text("status IN ('admitted', 'streaming')"),
    )
    op.drop_table("chat_runs")
    op.drop_index("ix_conversations_owner_created", table_name="conversations")
    op.drop_table("conversations")
