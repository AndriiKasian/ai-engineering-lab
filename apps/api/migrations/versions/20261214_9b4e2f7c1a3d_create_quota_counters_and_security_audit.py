"""create quota counters and security audit events

Revision ID: 9b4e2f7c1a3d
Revises: 5d83dc2409b1
Create Date: 2026-12-14 15:00:00.000000+00:00

Block 2.6: two restricted tables.

- ``quota_counters`` (identity module, ``app.modules.identity.infrastructure.
  models.QuotaCounter``): fixed-window quota counters. The runtime role keeps
  ``SELECT``, ``INSERT`` and ``UPDATE`` from its default privileges, because the
  conditional upsert needs all three; this revision revokes ``DELETE``. Old
  windows are kept until a retention policy exists (Stage 10).
- ``security_audit_events`` (shared telemetry, ``app.infrastructure.telemetry.
  audit.SecurityAuditEvent``): durable security audit records. This revision
  restricts the runtime role to ``INSERT`` only (ADR-0008 D7): it cannot read,
  update, delete or truncate records (``TRUNCATE`` is not part of the default
  privileges, ADR-0007). Reading is an operator task (Stage 9 review).

Dropping the tables also drops their privileges.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# Revision identifiers, used by Alembic.
revision: str = "9b4e2f7c1a3d"
down_revision: str | Sequence[str] | None = "5d83dc2409b1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_AUDIT_CODE = r"^[a-z][a-z0-9_]*([.][a-z][a-z0-9_]*)*$"
_SHARED_SUBJECT = "00000000-0000-0000-0000-000000000000"


def upgrade() -> None:
    op.create_table(
        "quota_counters",
        sa.Column("scope", sa.String(length=16), nullable=False),
        sa.Column("subject", sa.Uuid(), nullable=False),
        sa.Column("action", sa.String(length=48), nullable=False),
        sa.Column("window_seconds", sa.Integer(), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used", sa.Integer(), nullable=False),
        sa.Column("rejected", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "scope IN ('private_user', 'demo_session', 'demo_global', 'demo_issuance')",
            name=op.f("ck_quota_counters_scope_known"),
        ),
        sa.CheckConstraint(
            "(scope IN ('demo_global', 'demo_issuance')) = "
            f"(subject = '{_SHARED_SUBJECT}')",
            name=op.f("ck_quota_counters_shared_subject"),
        ),
        sa.CheckConstraint(
            "action ~ '^[a-z][a-z0-9_]*$'",
            name=op.f("ck_quota_counters_action_format"),
        ),
        sa.CheckConstraint(
            "window_seconds BETWEEN 1 AND 2678400",
            name=op.f("ck_quota_counters_window_seconds_range"),
        ),
        sa.CheckConstraint(
            "used >= 0", name=op.f("ck_quota_counters_used_not_negative")
        ),
        sa.CheckConstraint(
            "rejected >= 0", name=op.f("ck_quota_counters_rejected_not_negative")
        ),
        sa.PrimaryKeyConstraint(
            "scope",
            "subject",
            "action",
            "window_seconds",
            "window_start",
            name=op.f("pk_quota_counters"),
        ),
    )
    op.execute("REVOKE DELETE ON quota_counters FROM aiel_app")

    op.create_table(
        "security_audit_events",
        sa.Column(
            "id",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("reason_code", sa.String(length=64), nullable=False),
        sa.Column("subject_kind", sa.String(length=16), nullable=False),
        sa.Column("subject_id", sa.Uuid(), nullable=True),
        sa.CheckConstraint(
            f"event_type ~ '{_AUDIT_CODE}'",
            name=op.f("ck_security_audit_events_event_type_format"),
        ),
        sa.CheckConstraint(
            f"reason_code ~ '{_AUDIT_CODE}'",
            name=op.f("ck_security_audit_events_reason_code_format"),
        ),
        sa.CheckConstraint(
            "subject_kind IN ('private_user', 'demo_session', 'anonymous')",
            name=op.f("ck_security_audit_events_subject_kind_known"),
        ),
        sa.CheckConstraint(
            "(subject_kind = 'anonymous') = (subject_id IS NULL)",
            name=op.f("ck_security_audit_events_subject_id_matches_kind"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_security_audit_events")),
    )
    op.execute("REVOKE SELECT, UPDATE, DELETE ON security_audit_events FROM aiel_app")


def downgrade() -> None:
    op.drop_table("security_audit_events")
    op.drop_table("quota_counters")
