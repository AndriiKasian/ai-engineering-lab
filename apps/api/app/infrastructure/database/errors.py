"""Secret-safe HTTP boundary for database failures.

SQLAlchemy and psycopg exception messages can contain the host, port, user name,
database name, SQL text and values echoed by PostgreSQL. Without a handler, such
an exception reaches Starlette's server error middleware: Uvicorn logs it with
its traceback, and in debug mode the traceback is returned to the client.

``database_error_handler`` is registered for ``DATABASE_ERRORS`` on the API
application. Starlette's exception middleware calls it after the request's
dependencies have exited, so the session has already been closed and anything
uncommitted rolled back. It logs a fixed message with safe diagnostics only
(exception class names, SQLSTATE, whether the connection was invalidated),
never the exception message, its arguments, its cause or its traceback, and
returns the same plain ``500 Internal Server Error`` that Starlette returns for
any unhandled exception. It neither retries nor commits.

Not covered (the exception escapes this handler and is logged unchanged):

- a database exception raised after the response has started, for example while
  a ``StreamingResponse`` body or a background task runs (Starlette then raises a
  ``RuntimeError`` chained to it);
- a database exception wrapped in another exception: a different exception
  raised while handling it (``__context__``/``__cause__``) or an
  ``ExceptionGroup``;
- database work outside an HTTP request: the lifespan, scripts and the future
  worker process, which need their own boundary (``describe_database_error``);
- loggers that are configured explicitly to emit ``sqlalchemy`` or ``psycopg``
  debug output.
"""

import logging
import re
from typing import Final

import psycopg
from fastapi import Request
from fastapi.responses import PlainTextResponse, Response
from sqlalchemy.exc import DBAPIError, SQLAlchemyError

logger = logging.getLogger(__name__)

DATABASE_ERRORS: Final[tuple[type[Exception], ...]] = (SQLAlchemyError, psycopg.Error)
"""Exception types handled as database failures at the HTTP boundary."""

_SQLSTATE: Final = re.compile(r"[0-9A-Z]{5}")


def _class_name(error: BaseException) -> str:
    error_type = type(error)
    return f"{error_type.__module__}.{error_type.__qualname__}"


def describe_database_error(error: BaseException) -> str:
    """Describe a database exception without its message, arguments or SQL.

    Only class names, the SQLSTATE code and the invalidation flag are used; they
    are defined by SQLAlchemy, psycopg and PostgreSQL, not by configuration or
    data.
    """
    parts = [_class_name(error)]
    driver_error = error.orig if isinstance(error, DBAPIError) else error
    if driver_error is not error and isinstance(driver_error, BaseException):
        parts.append(f"driver={_class_name(driver_error)}")
    sqlstate = getattr(driver_error, "sqlstate", None)
    if isinstance(sqlstate, str) and _SQLSTATE.fullmatch(sqlstate):
        parts.append(f"sqlstate={sqlstate}")
    if isinstance(error, DBAPIError) and error.connection_invalidated:
        parts.append("connection_invalidated=True")
    return " ".join(parts)


async def database_error_handler(request: Request, error: Exception) -> Response:
    """Log a database failure safely and return a generic 500 response."""
    logger.error(
        "Database failure while handling a request: %s",
        describe_database_error(error),
    )
    return PlainTextResponse("Internal Server Error", status_code=500)
