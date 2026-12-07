"""baseline

Revision ID: 73f479f7159c
Revises:
Create Date: 2026-12-07 07:55:04.638955+00:00

Empty baseline (Task 1.3.4): the root of the migration history. Applying it
creates only Alembic's ``alembic_version`` table; it defines no application
tables. The ``vector`` extension is not managed here: the local stack creates it
at first initialization (``infra/postgres/initdb``), and extension management in
migrations is decided with the first vector table (Stage 5).
"""

from collections.abc import Sequence

# Revision identifiers, used by Alembic.
revision: str = "73f479f7159c"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
