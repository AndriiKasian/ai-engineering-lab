"""add the chat run usage read projection

Revision ID: f8de71c2b409
Revises: 9c3e6a1b4d82
Create Date: 2026-12-21 12:00:00.000000+00:00

Block 3.8, Task 3.8.4 (ADR-0009 I11 and C10). The run status endpoint reports the
usage of a run's attempts, but I11 keeps ``llm_usage_records`` unreadable for the
runtime role. This migration adds one narrowly scoped, read-only view,
``chat_run_usage``, instead of any grant on the history table:

- **Only actual chat runs:** an attempt appears only if a ``chat_runs`` row with
  its ``run_id`` exists, so the standalone attempts of the Block 3.6 inference
  verification are excluded.
- **One effective record per attempt:** the history may hold several sources for
  an attempt; the view picks exactly one, deterministically: ``reconciliation``
  (authoritative usage that arrived late) over ``finalization`` over ``recovery``.
  Rows are never summed.
- **Only safe fields:** attribution (attempt, run, number, principal kind, model),
  the usage basis, the token counts (null when the provider reported none: never
  zero) and ``exceeded_reservation`` (the charge is above the reservation). No
  amounts, estimates, versions, provider request IDs or routing internals.

The view runs with its owner's privileges (no ``SECURITY DEFINER`` function). The
runtime role gets ``SELECT`` on the view only; ``llm_usage_records`` stays
unreadable to it and nothing is writable through the view. Rows are scoped to an
owner by the application's queries, which join the run to its conversation.
"""

from collections.abc import Sequence

from alembic import op

# Revision identifiers, used by Alembic.
revision: str = "f8de71c2b409"
down_revision: str | Sequence[str] | None = "9c3e6a1b4d82"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_VIEW = (
    "CREATE VIEW chat_run_usage AS "
    "SELECT a.id AS attempt_id, a.run_id, a.attempt_number, a.principal_kind, "
    "a.model_key, u.usage_basis, u.input_tokens, u.cached_input_tokens, "
    "u.cache_write_tokens, u.cache_write_extended_tokens, u.output_tokens, "
    "u.reasoning_tokens, (u.charge_micro_usd > u.reserved_micro_usd) "
    "AS exceeded_reservation "
    "FROM chat_attempts a "
    "JOIN chat_runs r ON r.id = a.run_id "
    "JOIN LATERAL (SELECT x.* FROM llm_usage_records x WHERE x.attempt_id = a.id "
    "ORDER BY CASE x.source WHEN 'reconciliation' THEN 0 "
    "WHEN 'finalization' THEN 1 ELSE 2 END, x.recorded_at DESC LIMIT 1) u ON true"
)


def upgrade() -> None:
    op.execute(_VIEW)
    op.execute("REVOKE ALL ON chat_run_usage FROM PUBLIC")
    op.execute("REVOKE ALL ON chat_run_usage FROM aiel_app")
    op.execute("GRANT SELECT ON chat_run_usage TO aiel_app")


def downgrade() -> None:
    op.execute("DROP VIEW chat_run_usage")
