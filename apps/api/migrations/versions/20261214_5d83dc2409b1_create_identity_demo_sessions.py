"""create identity demo sessions

Revision ID: 5d83dc2409b1
Revises: c80d1a7929f1
Create Date: 2026-12-14 10:30:00.000000+00:00

Block 2.5: the identity module's ``demo_sessions`` table
(``app.modules.identity.infrastructure.models``, ADR-0008 D6). A row is an
anonymous public demo session: a random UUID, the SHA-256 hash of its token (the
token itself is never stored), its creation time and a fixed expiry.

Privileges (ADR-0007): the table receives the runtime role's default privileges
when it is created, and this revision restricts them to ``SELECT`` and
``INSERT``. Sessions are never updated; expired rows are rejected by every
lookup, and their cleanup and retention follow in Stage 10 with an explicitly
granted deletion path. Dropping the table also drops its privileges.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# Revision identifiers, used by Alembic.
revision: str = "5d83dc2409b1"
down_revision: str | Sequence[str] | None = "c80d1a7929f1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "demo_sessions",
        sa.Column(
            "id",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("token_hash", sa.LargeBinary(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "octet_length(token_hash) = 32",
            name=op.f("ck_demo_sessions_token_hash_length"),
        ),
        sa.CheckConstraint(
            "expires_at > created_at",
            name=op.f("ck_demo_sessions_expires_after_creation"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_demo_sessions")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_demo_sessions_token_hash")),
    )
    op.execute("REVOKE UPDATE, DELETE ON demo_sessions FROM aiel_app")


def downgrade() -> None:
    op.drop_table("demo_sessions")
