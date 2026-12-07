"""Migration engine and execution support for Alembic (ADR-0005, Task 1.3.4).

Migrations run as a separate command (``uv run --locked alembic ...`` from
``apps/api``), never inside the API or worker process. ``migrations/env.py`` is
the migration composition root; it uses this module to:

- load ``AIEL_MIGRATION_DATABASE_URL`` from the settings sources. The command
  requires it whenever it connects to the database and never falls back to
  ``AIEL_DATABASE_URL``. The URL is never read from the Alembic configuration
  (``reject_configured_url``);
- create a short-lived synchronous engine with the same psycopg 3 driver, URL
  validation and connection arguments as the runtime engine, but without a
  connection pool (``NullPool``): the one connection is closed when the command
  ends and the engine is disposed on every exit;
- report failures with fixed messages only. Configuration errors keep their
  sanitized message; database errors are reduced to class names, SQLSTATE and
  the invalidation flag (``describe_database_error``). ``MigrationError`` is an
  Alembic ``CommandError``, so the Alembic command line prints ``FAILED:`` with
  the message and exits with a non-zero status instead of a traceback. It is
  raised outside any ``except`` block, so it carries neither a cause nor a
  context.

Schemas (Task 1.3.5): application objects live in ``APPLICATION_SCHEMA``, the
Alembic version table in ``VERSION_SCHEMA``. Both are created by the database
provisioning (``infra/postgres/initdb/02-provision-roles.sql``) and owned by the
migration role; migrations never create them. Unqualified names resolve through
the role's ``search_path``; ``require_application_schema`` refuses to migrate
when the current schema is not ``APPLICATION_SCHEMA``.

Not covered: ``alembic current --verbose`` prints the connection URL with the
password masked (user name, host, port, database and query parameters remain
visible); traceback locals and process memory; logging explicitly configured to
emit ``sqlalchemy`` or ``psycopg`` debug output.
"""

from collections.abc import Callable
from typing import Final

from alembic.config import Config
from alembic.util import CommandError
from pydantic import SecretStr, ValidationError
from pydantic_settings import SettingsError
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.pool import NullPool

from app.config import load_settings
from app.infrastructure.database.engine import (
    DatabaseConfigurationError,
    connection_arguments,
    parse_explicit_target_url,
)
from app.infrastructure.database.errors import (
    DATABASE_ERRORS,
    describe_database_error,
)

MIGRATION_DATABASE_URL_SETTING: Final = "AIEL_MIGRATION_DATABASE_URL"

# Dialect used to render SQL in offline mode (``--sql``), which needs no URL.
MIGRATION_DIALECT: Final = "postgresql"

# Schema of the application tables; the first entry of the migration and runtime
# roles' search_path.
APPLICATION_SCHEMA: Final = "aiel"

# Schema of the Alembic version table. The runtime role has no access to it.
VERSION_SCHEMA: Final = "aiel_migrations"

# Alembic configuration key that this project never uses for credentials.
_URL_OPTION: Final = "sqlalchemy.url"

_MISSING_URL_MESSAGE: Final = (
    f"{MIGRATION_DATABASE_URL_SETTING} is required by migration commands that "
    "connect to the database; AIEL_DATABASE_URL is never used for migrations"
)


class MigrationError(CommandError):
    """A migration command failed; the message contains no URL or database message."""


def reject_configured_url(config: Config) -> None:
    """Refuse a database URL in the Alembic configuration.

    Credentials belong in ``AIEL_MIGRATION_DATABASE_URL`` only. The option's value
    is never read: configparser interpolation errors would quote it.
    """
    if config.file_config.has_option(config.config_ini_section, _URL_OPTION):
        raise MigrationError(
            f"{_URL_OPTION} must not be set in the Alembic configuration; "
            f"set {MIGRATION_DATABASE_URL_SETTING} instead"
        )


def require_application_schema(connection: Connection) -> None:
    """Refuse to migrate unless unqualified names resolve to the application schema.

    Without the provisioned ``search_path`` new tables would land in another
    schema (or fail there for lack of privileges). The check runs in its own
    transaction, so that Alembic begins and commits the migration transaction
    itself: on a connection already inside an (autobegun) transaction, Alembic
    would leave committing to the caller and the migrations would be rolled back
    when the connection closes.
    """
    with connection.begin():
        current = connection.execute(text("SELECT current_schema()")).scalar()
    if current != APPLICATION_SCHEMA:
        raise MigrationError(
            f"The current schema of {MIGRATION_DATABASE_URL_SETTING} must be "
            f"{APPLICATION_SCHEMA}; provision the database roles first "
            "(infra/README.md)"
        )


def create_migration_engine(migration_database_url: SecretStr | None) -> Engine:
    """Create a synchronous engine without a pool and without connecting.

    The URL must name the user name and port explicitly, like the runtime URL.
    """
    if migration_database_url is None:
        raise DatabaseConfigurationError(_MISSING_URL_MESSAGE)
    url = parse_explicit_target_url(
        migration_database_url, MIGRATION_DATABASE_URL_SETTING
    )
    failure = ""
    try:
        return create_engine(
            url,
            echo=False,
            echo_pool=False,
            # Keep SQL parameters out of SQLAlchemy's exception messages and logs.
            hide_parameters=True,
            # One connection per command, closed when it is returned.
            poolclass=NullPool,
            connect_args=connection_arguments(),
        )
    except Exception as error:
        failure = type(error).__name__
    raise DatabaseConfigurationError(
        "Could not create the migration engine from "
        f"{MIGRATION_DATABASE_URL_SETTING}: {failure}"
    )


def _create_engine_from_settings() -> Engine:
    message = ""
    try:
        settings = load_settings()
        return create_migration_engine(settings.migration_database_url)
    except (ValidationError, SettingsError, DatabaseConfigurationError) as error:
        # These messages are sanitized: they name settings and rules, not values.
        message = str(error)
    raise MigrationError(message)


def run_online_migrations(run: Callable[[Connection], None]) -> None:
    """Connect with ``AIEL_MIGRATION_DATABASE_URL``, call ``run``, then clean up.

    ``run`` configures the Alembic context with the connection and runs the
    migrations. The connection is closed and the engine disposed whether ``run``
    succeeds or fails; a database error is replaced by a ``MigrationError``.
    """
    engine = _create_engine_from_settings()
    failure = ""
    try:
        try:
            with engine.connect() as connection:
                run(connection)
        finally:
            engine.dispose()
    except DATABASE_ERRORS as error:
        failure = describe_database_error(error)
    if failure:
        raise MigrationError(f"Migration failed with a database error: {failure}")
