"""Alembic environment: the migration composition root (Task 1.3.4).

Runs only through the ``alembic`` command (or ``alembic.command``), never inside
the API or worker process.

- **Online** commands (``upgrade``, ``downgrade``, ``current``, ``check``,
  ``revision --autogenerate``, ...) connect with ``AIEL_MIGRATION_DATABASE_URL``
  through a short-lived engine without a pool
  (``app.infrastructure.database.migrations``). ``AIEL_DATABASE_URL`` is never
  used here.
- **Offline** commands (``--sql``) render SQL for the PostgreSQL dialect and need
  no URL and no database.

Tables are created in the application schema ``aiel`` (the migration role's
``search_path``); the version table is ``aiel_migrations.alembic_version``, which
the runtime role cannot access. Both schemas come from the database provisioning
(Task 1.3.5), not from migrations.

Target metadata: ``app.infrastructure.database.base.metadata``. Each module's
model package is imported below, so that autogeneration and ``alembic check``
see its tables.
"""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import Connection

import app.infrastructure.jobs.models

# Model packages of the modules: importing them registers their tables.
import app.infrastructure.telemetry.audit
import app.infrastructure.telemetry.usage
import app.modules.conversations.infrastructure.models
import app.modules.identity.infrastructure.models
import app.modules.knowledge.infrastructure.models  # noqa: F401
from app.infrastructure.database.base import metadata
from app.infrastructure.database.migrations import (
    MIGRATION_DIALECT,
    VERSION_SCHEMA,
    reject_configured_url,
    require_application_schema,
    run_online_migrations,
)

config = context.config
reject_configured_url(config)

# ``configure_logging`` lets in-process callers (tests) keep their own logging.
if config.config_file_name is not None and config.attributes.get(
    "configure_logging", True
):
    fileConfig(config.config_file_name, disable_existing_loggers=False)


def run_migrations_offline() -> None:
    """Render the migrations as SQL without connecting to a database."""
    context.configure(
        dialect_name=MIGRATION_DIALECT,
        target_metadata=metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        version_table_schema=VERSION_SCHEMA,
    )
    with context.begin_transaction():
        context.run_migrations()


def _run_with_connection(connection: Connection) -> None:
    require_application_schema(connection)
    context.configure(
        connection=connection,
        target_metadata=metadata,
        version_table_schema=VERSION_SCHEMA,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run the migrations with the migration credentials."""
    run_online_migrations(_run_with_connection)


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
