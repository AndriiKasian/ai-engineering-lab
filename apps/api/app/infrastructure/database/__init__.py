"""Shared database infrastructure: engine, session factory and sessions (ADR-0005)."""

from app.infrastructure.database.engine import (
    Database,
    DatabaseConfigurationError,
    create_database,
    parse_database_url,
)
from app.infrastructure.database.errors import (
    DATABASE_ERRORS,
    database_error_handler,
    describe_database_error,
)
from app.infrastructure.database.session import (
    DatabaseSession,
    get_database,
    get_session,
)

__all__ = [
    "DATABASE_ERRORS",
    "Database",
    "DatabaseConfigurationError",
    "DatabaseSession",
    "create_database",
    "database_error_handler",
    "describe_database_error",
    "get_database",
    "get_session",
    "parse_database_url",
]
