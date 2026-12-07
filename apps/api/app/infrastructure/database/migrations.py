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
from sqlalchemy import Connection, Engine, create_engine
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
