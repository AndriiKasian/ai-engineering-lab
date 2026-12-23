"""add conversation title and logical deletion

Revision ID: d4a7c2e91b35
Revises: f8de71c2b409
Create Date: 2026-12-23 09:00:00.000000+00:00

Workspace conversation management (ADR-0009, conversation management record).

- ``conversations.title``: nullable, 1-100 characters; ``NULL`` keeps the
  default label, so existing rows are unchanged.
- ``conversations.deleted_at``: nullable; set by the logical deletion. No row is
  removed and nothing else changes (messages, runs, attempts, usage records,
  reservations and quota counters stay as they are).

Runtime privileges (``aiel_app``): ``UPDATE`` of ``title`` and ``deleted_at``
only. The table's other grants (``SELECT``, column ``INSERT``) are untouched, and
there is still no ``DELETE``. The new columns are readable through the existing
table-level ``SELECT``.

Downgrade drops both columns (and with them their column privileges), which
discards titles and deletion marks; deleted conversations become visible again.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# Revision identifiers, used by Alembic.
revision: str = "d4a7c2e91b35"
down_revision: str | Sequence[str] | None = "f8de71c2b409"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "conversations", sa.Column("title", sa.String(length=100), nullable=True)
    )
    op.add_column(
        "conversations",
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_check_constraint(
        op.f("ck_conversations_title_length"),
        "conversations",
        "title IS NULL OR char_length(title) BETWEEN 1 AND 100",
    )
    op.execute("GRANT UPDATE (title, deleted_at) ON conversations TO aiel_app")


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_conversations_title_length"), "conversations", type_="check"
    )
    op.drop_column("conversations", "deleted_at")
    op.drop_column("conversations", "title")
