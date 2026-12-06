"""Uvicorn factory for the database error boundary tests (not collected by pytest).

The real API application plus three test-only endpoints. The synthetic sensitive
values come from ``DATABASE_ERROR_APP_MARKER`` and ``UNRELATED_ERROR_APP_MARKER``
in the environment, never from the request, so they cannot reach the access log
through the URL.

- ``/synthetic-database-error``: raises a SQLAlchemy-wrapped psycopg error whose
  message, SQL text and parameters contain the marker; needs no database.
- ``/echoed-database-error``: sends the marker to PostgreSQL as a value it cannot
  convert, so the server echoes it in its error message; needs a database.
- ``/unrelated-error``: raises an ordinary exception containing the second
  marker, which must still reach the normal unhandled-exception path.
"""

import os

import psycopg
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.infrastructure.database import DatabaseSession
from app.main_api import create_app as create_api_app


def _marker() -> str:
    return os.environ["DATABASE_ERROR_APP_MARKER"]


def _unrelated_marker() -> str:
    return os.environ["UNRELATED_ERROR_APP_MARKER"]


async def synthetic_database_error(session: DatabaseSession) -> None:
    marker = _marker()
    driver_error = psycopg.errors.InvalidTextRepresentation(
        f'invalid input syntax for type integer: "{marker}"'
    )
    raise DBAPIError.instance(
        f"SELECT CAST('{marker}' AS integer)",
        {"value": marker},
        driver_error,
        psycopg.Error,
    )


async def echoed_database_error(session: DatabaseSession) -> None:
    async with session.begin():
        statement = text("SELECT CAST(:value AS integer)")
        await session.execute(statement, {"value": _marker()})


async def unrelated_error() -> None:
    raise RuntimeError(f"unrelated failure {_unrelated_marker()}")


def create_app() -> FastAPI:
    application = create_api_app()
    application.add_api_route(
        "/synthetic-database-error", synthetic_database_error, methods=["GET"]
    )
    application.add_api_route(
        "/echoed-database-error", echoed_database_error, methods=["GET"]
    )
    application.add_api_route("/unrelated-error", unrelated_error, methods=["GET"])
    return application
