"""create budget ledger, chat attempts and LLM usage records

Revision ID: 3c7d9e1f5a20
Revises: 9b4e2f7c1a3d
Create Date: 2026-12-16 12:00:00.000000+00:00

Block 3.6 (ADR-0009 D1, D6-D7, D14-D15). Five tables, each with the runtime
role's privileges narrowed from its default privileges (ADR-0007):

- ``budget_windows`` (identity): ``SELECT``, ``INSERT``, ``UPDATE`` (the
  conditional upsert needs all three); ``DELETE`` revoked.
- ``budget_reservations`` (identity): ``SELECT``, ``INSERT``, ``UPDATE`` for the
  state-conditional transitions; ``DELETE`` revoked.
- ``budget_reservation_scopes`` (identity): ``SELECT`` and ``INSERT`` only; the
  windows a reservation was taken from never change.
- ``chat_attempts`` (conversations): ``SELECT``, ``INSERT``, ``UPDATE`` for the
  claim and finish transitions; ``DELETE`` revoked.
- ``llm_usage_records`` (telemetry): ``INSERT`` only, like the security audit.

Dropping the tables also drops their privileges.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# Revision identifiers, used by Alembic.
revision: str = "3c7d9e1f5a20"
down_revision: str | Sequence[str] | None = "9b4e2f7c1a3d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SHARED = "00000000-0000-0000-0000-000000000000"
_CODE = "^[a-z][a-z0-9_]*$"


def upgrade() -> None:
    op.create_table(
        "budget_windows",
        sa.Column("scope", sa.String(length=16), nullable=False),
        sa.Column("scope_key", sa.Uuid(), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reserved_micro_usd", sa.BigInteger(), nullable=False),
        sa.Column("settled_micro_usd", sa.BigInteger(), nullable=False),
        sa.Column("overrun_micro_usd", sa.BigInteger(), nullable=False),
        sa.Column("rejected", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "scope IN ('project_global', 'demo_global', 'private_user', "
            "'demo_session')",
            name=op.f("ck_budget_windows_scope_known"),
        ),
        sa.CheckConstraint(
            f"(scope IN ('project_global', 'demo_global')) = (scope_key = '{_SHARED}')",
            name=op.f("ck_budget_windows_shared_key"),
        ),
        sa.CheckConstraint(
            "reserved_micro_usd >= 0",
            name=op.f("ck_budget_windows_reserved_not_negative"),
        ),
        sa.CheckConstraint(
            "settled_micro_usd >= 0",
            name=op.f("ck_budget_windows_settled_not_negative"),
        ),
        sa.CheckConstraint(
            "overrun_micro_usd >= 0",
            name=op.f("ck_budget_windows_overrun_not_negative"),
        ),
        sa.CheckConstraint(
            "rejected >= 0", name=op.f("ck_budget_windows_rejected_not_negative")
        ),
        sa.PrimaryKeyConstraint(
            "scope", "scope_key", "window_start", name=op.f("pk_budget_windows")
        ),
    )
    op.execute("REVOKE DELETE ON budget_windows FROM aiel_app")

    op.create_table(
        "budget_reservations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("attempt_id", sa.Uuid(), nullable=False),
        sa.Column("principal_kind", sa.String(length=16), nullable=False),
        sa.Column("principal_id", sa.Uuid(), nullable=False),
        sa.Column("state", sa.String(length=24), nullable=False),
        sa.Column("reserved_micro_usd", sa.BigInteger(), nullable=False),
        sa.Column("settled_micro_usd", sa.BigInteger(), nullable=True),
        sa.Column("previous_settled_micro_usd", sa.BigInteger(), nullable=True),
        sa.Column("basis", sa.String(length=24), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("settled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "state IN ('reserved', 'settled', 'settled_estimated', 'released')",
            name=op.f("ck_budget_reservations_state_known"),
        ),
        sa.CheckConstraint(
            "basis IS NULL OR basis IN ('provider_reported', 'estimated_unconfirmed')",
            name=op.f("ck_budget_reservations_basis_known"),
        ),
        sa.CheckConstraint(
            "reserved_micro_usd >= 0",
            name=op.f("ck_budget_reservations_reserved_not_negative"),
        ),
        sa.CheckConstraint(
            "settled_micro_usd IS NULL OR settled_micro_usd >= 0",
            name=op.f("ck_budget_reservations_settled_not_negative"),
        ),
        sa.CheckConstraint(
            "(state IN ('settled', 'settled_estimated')) = "
            "(settled_micro_usd IS NOT NULL AND basis IS NOT NULL "
            "AND settled_at IS NOT NULL)",
            name=op.f("ck_budget_reservations_settlement_complete"),
        ),
        sa.CheckConstraint(
            "basis IS NULL OR (state = 'settled') = (basis = 'provider_reported')",
            name=op.f("ck_budget_reservations_basis_matches_state"),
        ),
        sa.CheckConstraint(
            "(state = 'released') = (released_at IS NOT NULL)",
            name=op.f("ck_budget_reservations_release_complete"),
        ),
        sa.CheckConstraint(
            "principal_kind IN ('private', 'demo')",
            name=op.f("ck_budget_reservations_principal_kind_known"),
        ),
        sa.CheckConstraint(
            "expires_at > created_at",
            name=op.f("ck_budget_reservations_expires_after_creation"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_budget_reservations")),
        sa.UniqueConstraint(
            "attempt_id", name=op.f("uq_budget_reservations_attempt_id")
        ),
    )
    op.execute("REVOKE DELETE ON budget_reservations FROM aiel_app")

    op.create_table(
        "budget_reservation_scopes",
        sa.Column("reservation_id", sa.Uuid(), nullable=False),
        sa.Column("scope", sa.String(length=16), nullable=False),
        sa.Column("scope_key", sa.Uuid(), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["reservation_id"],
            ["budget_reservations.id"],
            name=op.f("fk_budget_reservation_scopes_reservation"),
        ),
        sa.ForeignKeyConstraint(
            ["scope", "scope_key", "window_start"],
            [
                "budget_windows.scope",
                "budget_windows.scope_key",
                "budget_windows.window_start",
            ],
            name=op.f("fk_budget_reservation_scopes_window"),
        ),
        sa.PrimaryKeyConstraint(
            "reservation_id", "scope", name=op.f("pk_budget_reservation_scopes")
        ),
    )
    op.execute("REVOKE UPDATE, DELETE ON budget_reservation_scopes FROM aiel_app")

    op.create_table(
        "chat_attempts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("attempt_number", sa.SmallInteger(), nullable=False),
        sa.Column("principal_kind", sa.String(length=16), nullable=False),
        sa.Column("principal_id", sa.Uuid(), nullable=False),
        sa.Column("model_key", sa.String(length=96), nullable=False),
        sa.Column("registry_version", sa.String(length=64), nullable=False),
        sa.Column("pricing_version", sa.String(length=128), nullable=False),
        sa.Column("reservation_id", sa.Uuid(), nullable=False),
        sa.Column("reserved_micro_usd", sa.BigInteger(), nullable=False),
        sa.Column("estimated_input_tokens", sa.Integer(), nullable=False),
        sa.Column("max_output_tokens", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("outcome", sa.String(length=32), nullable=True),
        sa.Column("error_code", sa.String(length=48), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("deadline_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "state IN ('authorized', 'executing', 'finished')",
            name=op.f("ck_chat_attempts_state_known"),
        ),
        sa.CheckConstraint(
            "attempt_number BETWEEN 1 AND 3",
            name=op.f("ck_chat_attempts_attempt_number_range"),
        ),
        sa.CheckConstraint(
            "principal_kind IN ('private', 'demo')",
            name=op.f("ck_chat_attempts_principal_kind_known"),
        ),
        sa.CheckConstraint(
            "(state = 'authorized') = (claimed_at IS NULL) OR "
            "(state = 'finished' AND claimed_at IS NULL)",
            name=op.f("ck_chat_attempts_claim_matches_state"),
        ),
        sa.CheckConstraint(
            "(state = 'finished') = (finished_at IS NOT NULL AND outcome IS NOT NULL)",
            name=op.f("ck_chat_attempts_finish_complete"),
        ),
        sa.CheckConstraint(
            "outcome IS NULL OR outcome ~ '^[a-z][a-z_]*$'",
            name=op.f("ck_chat_attempts_outcome_format"),
        ),
        sa.CheckConstraint(
            f"error_code IS NULL OR error_code ~ '{_CODE}'",
            name=op.f("ck_chat_attempts_error_code_format"),
        ),
        sa.CheckConstraint(
            "reserved_micro_usd >= 0",
            name=op.f("ck_chat_attempts_reserved_not_negative"),
        ),
        sa.CheckConstraint(
            "deadline_at > created_at",
            name=op.f("ck_chat_attempts_deadline_after_creation"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_chat_attempts")),
        sa.UniqueConstraint(
            "run_id",
            "attempt_number",
            name=op.f("uq_chat_attempts_run_id_attempt_number"),
        ),
        sa.UniqueConstraint(
            "reservation_id", name=op.f("uq_chat_attempts_reservation_id")
        ),
    )
    op.execute("REVOKE DELETE ON chat_attempts FROM aiel_app")

    op.create_table(
        "llm_usage_records",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "recorded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("attempt_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("attempt_number", sa.SmallInteger(), nullable=False),
        sa.Column("reservation_id", sa.Uuid(), nullable=False),
        sa.Column("principal_kind", sa.String(length=16), nullable=False),
        sa.Column("model_key", sa.String(length=96), nullable=False),
        sa.Column("registry_version", sa.String(length=64), nullable=False),
        sa.Column("pricing_version", sa.String(length=128), nullable=False),
        sa.Column("outcome", sa.String(length=32), nullable=False),
        sa.Column("execution", sa.String(length=24), nullable=False),
        sa.Column("error_code", sa.String(length=48), nullable=True),
        sa.Column("usage_basis", sa.String(length=24), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("cached_input_tokens", sa.Integer(), nullable=True),
        sa.Column("cache_write_tokens", sa.Integer(), nullable=True),
        sa.Column("cache_write_extended_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("reasoning_tokens", sa.Integer(), nullable=True),
        sa.Column(
            "usage_flags", postgresql.ARRAY(sa.String(length=48)), nullable=False
        ),
        sa.Column(
            "unknown_usage_fields",
            postgresql.ARRAY(sa.String(length=128)),
            nullable=False,
        ),
        sa.Column("estimated_input_tokens", sa.Integer(), nullable=False),
        sa.Column("max_output_tokens", sa.Integer(), nullable=False),
        sa.Column("reserved_micro_usd", sa.BigInteger(), nullable=False),
        sa.Column("calculated_micro_usd", sa.BigInteger(), nullable=True),
        sa.Column("observed_micro_usd", sa.BigInteger(), nullable=True),
        sa.Column("charge_micro_usd", sa.BigInteger(), nullable=False),
        sa.Column("cost_basis", sa.String(length=24), nullable=False),
        sa.Column(
            "accounting_flags", postgresql.ARRAY(sa.String(length=48)), nullable=False
        ),
        sa.Column("provider_request_id", sa.String(length=128), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("first_delta_ms", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "source IN ('finalization', 'reconciliation', 'recovery')",
            name=op.f("ck_llm_usage_records_source_known"),
        ),
        sa.CheckConstraint(
            "principal_kind IN ('private', 'demo')",
            name=op.f("ck_llm_usage_records_principal_kind_known"),
        ),
        sa.CheckConstraint(
            "usage_basis IN ('provider_reported', 'partial', 'missing')",
            name=op.f("ck_llm_usage_records_usage_basis_known"),
        ),
        sa.CheckConstraint(
            "cost_basis IN ('provider_reported', 'estimated_unconfirmed', "
            "'not_executed')",
            name=op.f("ck_llm_usage_records_cost_basis_known"),
        ),
        sa.CheckConstraint(
            f"outcome ~ '{_CODE}'", name=op.f("ck_llm_usage_records_outcome_format")
        ),
        sa.CheckConstraint(
            f"error_code IS NULL OR error_code ~ '{_CODE}'",
            name=op.f("ck_llm_usage_records_error_code_format"),
        ),
        sa.CheckConstraint(
            "attempt_number BETWEEN 1 AND 3",
            name=op.f("ck_llm_usage_records_attempt_number_range"),
        ),
        sa.CheckConstraint(
            "charge_micro_usd >= 0 AND reserved_micro_usd >= 0",
            name=op.f("ck_llm_usage_records_amounts_not_negative"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_llm_usage_records")),
        sa.UniqueConstraint(
            "attempt_id", "source", name=op.f("uq_llm_usage_records_attempt_id_source")
        ),
    )
    op.execute("REVOKE SELECT, UPDATE, DELETE ON llm_usage_records FROM aiel_app")


def downgrade() -> None:
    op.drop_table("llm_usage_records")
    op.drop_table("chat_attempts")
    op.drop_table("budget_reservation_scopes")
    op.drop_table("budget_reservations")
    op.drop_table("budget_windows")
