"""create identity users

Revision ID: c80d1a7929f1
Revises: 73f479f7159c
Create Date: 2026-12-09 16:48:14.614882+00:00

Block 2.3.1: the identity module's ``users`` table
(``app.modules.identity.infrastructure.models``). The internal identifier is a
random UUID; the external identity (issuer, subject) is unique.

Privileges (ADR-0007): the table receives the runtime role's default privileges
when it is created, and this revision restricts them to ``SELECT`` and
``INSERT``. The runtime never updates or deletes users; a later revision that
needs it grants the privilege explicitly. Dropping the table also drops its
privileges.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# Revision identifiers, used by Alembic.
revision: str = "c80d1a7929f1"
down_revision: str | Sequence[str] | None = "73f479f7159c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column(
            "id",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("issuer", sa.String(length=262, collation="C"), nullable=False),
        sa.Column("subject", sa.String(length=255, collation="C"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("issuer <> ''", name=op.f("ck_users_issuer_not_empty")),
        sa.CheckConstraint("subject <> ''", name=op.f("ck_users_subject_not_empty")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
        sa.UniqueConstraint("issuer", "subject", name=op.f("uq_users_issuer_subject")),
    )
    op.execute("REVOKE UPDATE, DELETE ON users FROM aiel_app")


def downgrade() -> None:
    op.drop_table("users")
