"""create the durable jobs table and the worker role's grants

Revision ID: f6c9e4b2d857
Revises: e5b8d3a1c746
Create Date: 2026-12-25 10:00:00.000000+00:00

Block 4.3 (ADR-0010 D3). One table, ``jobs``, owned by shared infrastructure:
kinds ``ingest_version``, ``cleanup_version`` and ``cleanup_orphans``; status,
attempts, due time, lease, fencing token. The database enforces that a lease
exists exactly while a job runs, that attempts stay within their maximum, that a
terminal job is finished and a failed one has a reason, one job per
``(kind, subject_id)`` and at most one active job without a subject.

Privileges replace the default table-wide ones:

- ``aiel_app``: ``jobs``: ``SELECT``; ``INSERT`` of ``id``, ``kind`` and
  ``subject_id`` only (everything else takes its default); ``UPDATE`` of
  ``status``, ``attempts``, ``run_after``, ``failure_code`` and ``finished_at``
  only. **No privilege on ``lease_expires_at``, ``heartbeat_at`` or
  ``fencing_token``**, so the application can neither forge nor clear a lease.
  ``document_versions``: ``SELECT`` and ``UPDATE`` of ``status`` and
  ``failure_code`` (manual retry of a failed version).
- ``aiel_worker`` (provisioned beforehand, see infra/README.md): ``jobs``:
  ``SELECT`` and ``UPDATE`` of the lifecycle columns including the lease and the
  fencing token; ``collections`` and ``documents``: ``SELECT``;
  ``document_versions``: ``SELECT`` and ``UPDATE`` of ``status``,
  ``failure_code``, ``page_count``, ``parsed_at``, ``chunking_config`` and
  ``object_removed_at`` (the only cleanup column); ``chunks``: ``SELECT``,
  ``INSERT`` and ``DELETE``. Nothing on identity, conversation, usage, budget,
  quota or audit tables; no ``TRUNCATE``, no DDL.

The migration fails with a clear message when the ``aiel_worker`` role does not
exist yet. Downgrade drops ``jobs`` and revokes the worker's and the application's
new grants on the knowledge tables, which discards the jobs.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# Revision identifiers, used by Alembic.
revision: str = "f6c9e4b2d857"
down_revision: str | Sequence[str] | None = "e5b8d3a1c746"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_KINDS = "'ingest_version', 'cleanup_version', 'cleanup_orphans'"
_STATUSES = "'queued', 'running', 'succeeded', 'failed', 'cancelled'"
_NOW = sa.text("now()")


def upgrade() -> None:
    op.execute(
        "DO $$ BEGIN IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles "
        "WHERE rolname = 'aiel_worker') THEN RAISE EXCEPTION "
        "'the aiel_worker role does not exist: run the role provisioning first "
        "(infra/README.md, Provision roles)'; END IF; END $$"
    )
    op.create_table(
        "jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("subject_id", sa.Uuid(), nullable=True),
        sa.Column(
            "status", sa.String(length=16), server_default="queued", nullable=False
        ),
        sa.Column("attempts", sa.SmallInteger(), server_default="0", nullable=False),
        sa.Column(
            "max_attempts", sa.SmallInteger(), server_default="3", nullable=False
        ),
        sa.Column(
            "run_after", sa.DateTime(timezone=True), server_default=_NOW, nullable=False
        ),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("fencing_token", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("failure_code", sa.String(length=48), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=_NOW,
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(f"kind IN ({_KINDS})", name=op.f("ck_jobs_kind_known")),
        sa.CheckConstraint(
            f"status IN ({_STATUSES})", name=op.f("ck_jobs_status_known")
        ),
        sa.CheckConstraint(
            "(kind = 'cleanup_orphans') = (subject_id IS NULL)",
            name=op.f("ck_jobs_subject_matches_kind"),
        ),
        sa.CheckConstraint("attempts >= 0", name=op.f("ck_jobs_attempts_not_negative")),
        sa.CheckConstraint(
            "max_attempts BETWEEN 1 AND 10", name=op.f("ck_jobs_max_attempts_range")
        ),
        sa.CheckConstraint(
            "attempts <= max_attempts", name=op.f("ck_jobs_attempts_within_max")
        ),
        sa.CheckConstraint(
            "fencing_token >= 0", name=op.f("ck_jobs_fencing_not_negative")
        ),
        sa.CheckConstraint(
            "(status = 'running') = (lease_expires_at IS NOT NULL)",
            name=op.f("ck_jobs_lease_iff_running"),
        ),
        sa.CheckConstraint(
            "status <> 'running' OR attempts >= 1",
            name=op.f("ck_jobs_running_has_attempt"),
        ),
        sa.CheckConstraint(
            "status = 'running' OR heartbeat_at IS NULL",
            name=op.f("ck_jobs_heartbeat_only_when_running"),
        ),
        sa.CheckConstraint(
            "(status IN ('succeeded', 'failed', 'cancelled')) "
            "= (finished_at IS NOT NULL)",
            name=op.f("ck_jobs_finished_iff_terminal"),
        ),
        sa.CheckConstraint(
            "status <> 'failed' OR failure_code IS NOT NULL",
            name=op.f("ck_jobs_failed_has_reason"),
        ),
        sa.CheckConstraint(
            "failure_code IS NULL OR failure_code ~ '^[a-z][a-z0-9_]*$'",
            name=op.f("ck_jobs_failure_code_format"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_jobs")),
    )
    op.create_index(
        "uq_jobs_kind_subject",
        "jobs",
        ["kind", "subject_id"],
        unique=True,
        postgresql_where=sa.text("subject_id IS NOT NULL"),
    )
    op.create_index(
        "uq_jobs_one_active_without_subject",
        "jobs",
        ["kind"],
        unique=True,
        postgresql_where=sa.text(
            "subject_id IS NULL AND status IN ('queued', 'running')"
        ),
    )
    op.create_index(
        "ix_jobs_claimable",
        "jobs",
        ["run_after", "created_at", "id"],
        unique=False,
        postgresql_where=sa.text("status = 'queued'"),
    )
    op.create_index(
        "ix_jobs_lease_expiry",
        "jobs",
        ["lease_expires_at"],
        unique=False,
        postgresql_where=sa.text("status = 'running'"),
    )
    op.execute("REVOKE ALL ON jobs FROM aiel_app")
    op.execute("GRANT SELECT ON jobs TO aiel_app")
    op.execute("GRANT INSERT (id, kind, subject_id) ON jobs TO aiel_app")
    op.execute(
        "GRANT UPDATE (status, attempts, run_after, failure_code, finished_at) "
        "ON jobs TO aiel_app"
    )
    op.execute("GRANT SELECT ON document_versions TO aiel_app")
    op.execute("GRANT UPDATE (status, failure_code) ON document_versions TO aiel_app")
    op.execute("GRANT SELECT ON jobs TO aiel_worker")
    op.execute(
        "GRANT UPDATE (status, attempts, run_after, lease_expires_at, heartbeat_at, "
        "fencing_token, failure_code, finished_at) ON jobs TO aiel_worker"
    )
    op.execute("GRANT SELECT ON collections, documents TO aiel_worker")
    op.execute("GRANT SELECT ON document_versions TO aiel_worker")
    op.execute(
        "GRANT UPDATE (status, failure_code, page_count, parsed_at, chunking_config, "
        "object_removed_at) ON document_versions TO aiel_worker"
    )
    op.execute("GRANT SELECT, INSERT, DELETE ON chunks TO aiel_worker")


def downgrade() -> None:
    op.execute("REVOKE ALL ON chunks FROM aiel_worker")
    op.execute("REVOKE ALL ON document_versions FROM aiel_worker")
    op.execute("REVOKE ALL ON collections, documents FROM aiel_worker")
    op.execute("REVOKE ALL ON document_versions FROM aiel_app")
    op.drop_index(
        "ix_jobs_lease_expiry",
        table_name="jobs",
        postgresql_where=sa.text("status = 'running'"),
    )
    op.drop_index(
        "ix_jobs_claimable",
        table_name="jobs",
        postgresql_where=sa.text("status = 'queued'"),
    )
    op.drop_index(
        "uq_jobs_one_active_without_subject",
        table_name="jobs",
        postgresql_where=sa.text(
            "subject_id IS NULL AND status IN ('queued', 'running')"
        ),
    )
    op.drop_index(
        "uq_jobs_kind_subject",
        table_name="jobs",
        postgresql_where=sa.text("subject_id IS NOT NULL"),
    )
    op.drop_table("jobs")
