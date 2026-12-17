"""restrict runtime inserts on chat attempts and LLM usage records

Revision ID: 8b2d5f0a3c71
Revises: 7a1c4e9b2d60
Create Date: 2026-12-17 16:00:00.000000+00:00

Block 3.7 (ADR-0009 implementation record R7). Revision ``7a1c4e9b2d60`` requires
``routing_status = 'recorded'`` for every row created after its cutoff, judged by
the server-set creation timestamp (``chat_attempts.created_at``,
``llm_usage_records.recorded_at``). With table-wide ``INSERT`` the runtime role
could supply an older timestamp explicitly and so insert an unrouted row.

This revision replaces the runtime role's table-wide ``INSERT`` on both tables
with column-level ``INSERT`` on exactly the columns the application writes. The
creation timestamps are not among them, so they always come from the server
default:

- ``chat_attempts``: the attempt's attribution, reservation, estimate, initial
  ``state``, ``deadline_at`` and the routing columns. Not ``created_at``, and not
  the lifecycle results (``outcome``, ``error_code``, ``claimed_at``,
  ``finished_at``), which only the conditional transitions set.
- ``llm_usage_records``: every column except ``recorded_at``.

``SELECT`` on ``chat_attempts`` and the column-level ``UPDATE`` from
``7a1c4e9b2d60`` are unchanged; ``llm_usage_records`` stays insert-only. A later
revision that adds a column the application writes must grant ``INSERT`` on it.
"""

from collections.abc import Sequence

from alembic import op

# Revision identifiers, used by Alembic.
revision: str = "8b2d5f0a3c71"
down_revision: str | Sequence[str] | None = "7a1c4e9b2d60"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ROUTING = (
    "routing_status, routing_mode, routing_requested_model_key, routing_policy, "
    "routing_reason, routing_candidate_count, routing_eligible_count, "
    "routing_estimated_micro_usd, routing_budget_snapshot_micro_usd, "
    "routing_policy_version"
)
_INSERTABLE = {
    "chat_attempts": (
        "id, run_id, attempt_number, principal_kind, principal_id, model_key, "
        "registry_version, pricing_version, reservation_id, reserved_micro_usd, "
        "estimated_input_tokens, max_output_tokens, state, deadline_at, " + _ROUTING
    ),
    "llm_usage_records": (
        "id, source, attempt_id, run_id, attempt_number, reservation_id, "
        "principal_kind, model_key, registry_version, pricing_version, outcome, "
        "execution, error_code, usage_basis, input_tokens, cached_input_tokens, "
        "cache_write_tokens, cache_write_extended_tokens, output_tokens, "
        "reasoning_tokens, usage_flags, unknown_usage_fields, "
        "estimated_input_tokens, max_output_tokens, reserved_micro_usd, "
        "calculated_micro_usd, observed_micro_usd, charge_micro_usd, cost_basis, "
        "accounting_flags, provider_request_id, latency_ms, first_delta_ms, " + _ROUTING
    ),
}


def upgrade() -> None:
    for table, columns in _INSERTABLE.items():
        op.execute(f"REVOKE INSERT ON {table} FROM aiel_app")
        op.execute(f"GRANT INSERT ({columns}) ON {table} TO aiel_app")


def downgrade() -> None:
    for table, columns in _INSERTABLE.items():
        op.execute(f"REVOKE INSERT ({columns}) ON {table} FROM aiel_app")
        op.execute(f"GRANT INSERT ON {table} TO aiel_app")
