"""add routing metadata to chat attempts and LLM usage records

Revision ID: 7a1c4e9b2d60
Revises: 3c7d9e1f5a20
Create Date: 2026-12-17 12:00:00.000000+00:00

Block 3.7 (ADR-0009 D12-D13, implementation record R6-R8). Both tables gain the
routing decision behind each attempt: status, selection mode, requested model
or policy, reason, candidate and eligible counts, the advisory estimate, the
``budget.aware`` snapshot and the routing-policy version. The selected model and
the registry version are the existing ``model_key`` and ``registry_version``.

Existing rows (Block 3.6) are preserved and marked ``routing_status =
'unavailable'`` with every routing column NULL: no historical metadata is
invented. Three constraints per table:

- ``routing_status_known``: ``recorded`` or ``unavailable``.
- ``routing_shape``: an unavailable row has no routing columns; a recorded row
  has a complete, consistent decision (checked for every row).
- ``routing_recorded``: ``routing_status = 'recorded'`` for every row created
  after this migration, i.e. ``created_at`` (attempts) or ``recorded_at``
  (usage records) later than the migration's transaction time, which is fixed
  into the constraint as a literal. Both timestamps are server defaults that
  the application never sets. (A ``NOT VALID`` constraint was rejected: its
  reflection breaks ``alembic check``.)

The upgrade refuses to run while any attempt is not finished: an in-flight
Block 3.6 attempt would later need a usage record without routing metadata,
which ``routing_recorded`` forbids.

Runtime privileges on ``chat_attempts`` are narrowed: ``UPDATE`` only on the
lifecycle columns the conditional transitions write (``state``, ``outcome``,
``error_code``, ``claimed_at``, ``finished_at``), so the runtime role cannot
rewrite an attempt's attribution or routing metadata. ``llm_usage_records``
stays insert-only.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# Revision identifiers, used by Alembic.
revision: str = "7a1c4e9b2d60"
down_revision: str | Sequence[str] | None = "3c7d9e1f5a20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLES = ("chat_attempts", "llm_usage_records")
# The server-set creation timestamp of each table's rows.
_CREATED = {"chat_attempts": "created_at", "llm_usage_records": "recorded_at"}
_LIFECYCLE_COLUMNS = "state, outcome, error_code, claimed_at, finished_at"
_ROUTING_COLUMNS = (
    "routing_mode",
    "routing_requested_model_key",
    "routing_policy",
    "routing_reason",
    "routing_candidate_count",
    "routing_eligible_count",
    "routing_estimated_micro_usd",
    "routing_budget_snapshot_micro_usd",
    "routing_policy_version",
)
# A frozen copy of the shape rule at this revision (``routing_shape_sql`` in
# ``app.infrastructure.telemetry.usage``); revisions never import application
# code that may change later.
_EMPTY = " AND ".join(f"{column} IS NULL" for column in _ROUTING_COLUMNS)
_SHAPE = (
    f"(routing_status = 'unavailable' AND {_EMPTY}) OR "
    "(routing_status = 'recorded' "
    "AND routing_reason IS NOT NULL AND routing_reason ~ '^[a-z][a-z_]*$' "
    "AND routing_policy_version IS NOT NULL "
    "AND routing_candidate_count >= 1 "
    "AND routing_eligible_count BETWEEN 1 AND routing_candidate_count "
    "AND routing_estimated_micro_usd >= 0 AND ("
    "(routing_mode = 'manual' AND routing_requested_model_key = model_key "
    "AND routing_policy IS NULL AND routing_reason = 'manual_selection' "
    "AND routing_budget_snapshot_micro_usd IS NULL) OR "
    "(routing_mode = 'automatic' AND routing_requested_model_key IS NULL "
    "AND routing_policy IN ('rule.cost_first', 'rule.balanced', 'budget.aware') "
    "AND routing_reason <> 'manual_selection' "
    "AND (routing_policy = 'budget.aware') = "
    "(routing_budget_snapshot_micro_usd IS NOT NULL))))"
)


def _columns() -> list[sa.Column[object]]:
    return [
        sa.Column("routing_mode", sa.String(length=16), nullable=True),
        sa.Column("routing_requested_model_key", sa.String(length=96), nullable=True),
        sa.Column("routing_policy", sa.String(length=32), nullable=True),
        sa.Column("routing_reason", sa.String(length=48), nullable=True),
        sa.Column("routing_candidate_count", sa.SmallInteger(), nullable=True),
        sa.Column("routing_eligible_count", sa.SmallInteger(), nullable=True),
        sa.Column("routing_estimated_micro_usd", sa.BigInteger(), nullable=True),
        sa.Column("routing_budget_snapshot_micro_usd", sa.BigInteger(), nullable=True),
        sa.Column("routing_policy_version", sa.String(length=64), nullable=True),
    ]


def upgrade() -> None:
    # Precondition: no attempt in flight (see the module docstring).
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT 1 FROM chat_attempts WHERE state <> 'finished') THEN "
        "RAISE EXCEPTION 'routing metadata migration requires no attempt in "
        "flight'; END IF; END $$"
    )
    for table in _TABLES:
        # Existing rows become 'unavailable'; the default is then dropped, so
        # every new row states its routing status explicitly.
        op.add_column(
            table,
            sa.Column(
                "routing_status",
                sa.String(length=16),
                nullable=False,
                server_default="unavailable",
            ),
        )
        op.alter_column(table, "routing_status", server_default=None)
        for column in _columns():
            op.add_column(table, column)
        op.create_check_constraint(
            op.f(f"ck_{table}_routing_status_known"),
            table,
            "routing_status IN ('recorded', 'unavailable')",
        )
        op.create_check_constraint(op.f(f"ck_{table}_routing_shape"), table, _SHAPE)
        # Every row created after this migration must be recorded; rows created
        # before it are exempt. The cutoff is the migration's own transaction
        # time, fixed into the constraint as a literal.
        created = _CREATED[table]
        op.execute(
            "DO $$ BEGIN EXECUTE format("
            "'ALTER TABLE %I ADD CONSTRAINT %I CHECK "
            "(routing_status = %L OR %I <= %L)', "
            f"'{table}', 'ck_{table}_routing_recorded', 'recorded', "
            f"'{created}', now()); END $$"
        )
    op.execute("REVOKE UPDATE ON chat_attempts FROM aiel_app")
    op.execute(f"GRANT UPDATE ({_LIFECYCLE_COLUMNS}) ON chat_attempts TO aiel_app")


def downgrade() -> None:
    op.execute(f"REVOKE UPDATE ({_LIFECYCLE_COLUMNS}) ON chat_attempts FROM aiel_app")
    op.execute("GRANT UPDATE ON chat_attempts TO aiel_app")
    for table in reversed(_TABLES):
        for name in ("routing_recorded", "routing_shape", "routing_status_known"):
            op.drop_constraint(op.f(f"ck_{table}_{name}"), table, type_="check")
        for column in reversed(_ROUTING_COLUMNS):
            op.drop_column(table, column)
        op.drop_column(table, "routing_status")
