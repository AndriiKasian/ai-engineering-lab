"""Database error boundary against values echoed by a real PostgreSQL."""

import logging
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError, OperationalError

from app.config import Settings
from app.infrastructure.database import Database, DatabaseSession, create_database
from app.main_api import create_app
from tests.support.identity import AUTH_ENVIRONMENT, AUTH_SETTINGS
from tests.support.uvicorn_runner import serve_database_error_app

MARKER = "Synthetic-Secret-7f3a9c"
UNRELATED_MARKER = "Unrelated-Marker-5b21e8"
LOG_PREFIX = "Database failure while handling a request: "
DATA_ERROR = (
    "sqlalchemy.exc.DataError driver=psycopg.errors.InvalidTextRepresentation "
    "sqlstate=22P02"
)
# Lowercase: an unquoted identifier is echoed by PostgreSQL in lower case.
MISSING_DATABASE = "synthetic_missing_db_7f3a9c"


def _with_database(admin_url: SecretStr, name: str) -> SecretStr:
    url = make_url(admin_url.get_secret_value()).set(database=name)
    return SecretStr(url.render_as_string(hide_password=False))


@pytest.mark.asyncio
async def test_postgresql_echoes_the_synthetic_values(
    database: Database, admin_url: SecretStr
) -> None:
    """Control: without the boundary, both values reach exception messages."""
    with pytest.raises(DBAPIError) as statement_error:
        async with database.session_factory() as session:
            await session.execute(
                text("SELECT CAST(:value AS integer)"), {"value": MARKER}
            )
    assert MARKER in str(statement_error.value)

    missing = create_database(_with_database(admin_url, MISSING_DATABASE))
    try:
        with pytest.raises(OperationalError) as connection_error:
            async with missing.engine.connect():
                pass  # pragma: no cover
    finally:
        await missing.dispose()
    assert MISSING_DATABASE in str(connection_error.value)


@pytest.mark.asyncio
async def test_echoed_value_is_not_logged_or_returned_in_process(
    admin_url: SecretStr, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    application = create_app(
        Settings(
            environment="development",
            debug=True,
            database_url=admin_url,
            **AUTH_SETTINGS,
        )
    )

    async def echo(session: DatabaseSession) -> None:
        async with session.begin():
            await session.execute(
                text("SELECT CAST(:value AS integer)"), {"value": MARKER}
            )

    application.add_api_route("/echo", echo, methods=["GET"])
    async with application.router.lifespan_context(application):
        transport = httpx.ASGITransport(app=application)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            response = await client.get("/echo")

    assert response.status_code == 500
    assert response.text == "Internal Server Error"
    assert LOG_PREFIX + DATA_ERROR in caplog.text
    assert MARKER not in caplog.text
    assert all(record.exc_info is None for record in caplog.records)


@pytest.mark.parametrize("debug", [False, True])
def test_uvicorn_does_not_log_or_return_values_echoed_by_postgresql(
    tmp_path: Path, admin_url: SecretStr, debug: bool
) -> None:
    run = serve_database_error_app(
        tmp_path,
        {
            "AIEL_ENVIRONMENT": "development",
            "AIEL_DEBUG": "true" if debug else "false",
            **AUTH_ENVIRONMENT,
            "AIEL_DATABASE_URL": admin_url.get_secret_value(),
            "DATABASE_ERROR_APP_MARKER": MARKER,
            "UNRELATED_ERROR_APP_MARKER": UNRELATED_MARKER,
        },
        ["/echoed-database-error", "/unrelated-error"],
    )

    response = run.responses["/echoed-database-error"]
    assert run.returncode == 0, run.log
    assert response.status_code == 500
    assert response.text == "Internal Server Error"
    assert LOG_PREFIX + DATA_ERROR in run.log
    assert MARKER not in run.log
    assert "Application shutdown complete" in run.log
    # Control: an unrelated exception is still logged with its traceback.
    assert "Exception in ASGI application" in run.log
    assert UNRELATED_MARKER in run.log
    assert (UNRELATED_MARKER in run.responses["/unrelated-error"].text) is debug


@pytest.mark.parametrize("debug", [False, True])
def test_uvicorn_does_not_log_or_return_connection_errors_echoed_by_postgresql(
    tmp_path: Path, admin_url: SecretStr, debug: bool
) -> None:
    run = serve_database_error_app(
        tmp_path,
        {
            "AIEL_ENVIRONMENT": "development",
            "AIEL_DEBUG": "true" if debug else "false",
            **AUTH_ENVIRONMENT,
            "AIEL_DATABASE_URL": _with_database(
                admin_url, MISSING_DATABASE
            ).get_secret_value(),
            "DATABASE_ERROR_APP_MARKER": MARKER,
            "UNRELATED_ERROR_APP_MARKER": UNRELATED_MARKER,
        },
        ["/echoed-database-error"],
    )

    response = run.responses["/echoed-database-error"]
    assert run.returncode == 0, run.log
    assert response.status_code == 500
    assert response.text == "Internal Server Error"
    assert (
        LOG_PREFIX + "sqlalchemy.exc.OperationalError driver=psycopg.OperationalError"
    ) in run.log
    assert MISSING_DATABASE not in run.log
    assert MARKER not in run.log
    assert "Traceback" not in run.log
