"""Secret-safe HTTP boundary for database exceptions (no database needed).

The endpoints raise synthetic SQLAlchemy and psycopg exceptions whose messages,
SQL text and parameters contain a marker. Echoes from a real PostgreSQL are
covered by ``tests/integration/test_database_errors.py``.
"""

import logging
import socket
from collections.abc import Callable, Iterator
from contextlib import AbstractAsyncContextManager
from pathlib import Path
from typing import Any, ClassVar

import httpx
import psycopg
import pytest
from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy.exc import DBAPIError, SQLAlchemyError, StatementError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.infrastructure.database import DatabaseSession, describe_database_error
from app.main_api import create_app
from tests.support.identity import AUTH_ENVIRONMENT, AUTH_SETTINGS
from tests.support.uvicorn_runner import serve_database_error_app

MARKER = "Synthetic-Secret-7f3a9c"
UNRELATED_MARKER = "Unrelated-Marker-5b21e8"
ERRORS_LOGGER = "app.infrastructure.database.errors"
LOG_PREFIX = "Database failure while handling a request: "
DATA_ERROR = (
    "sqlalchemy.exc.DataError driver=psycopg.errors.InvalidTextRepresentation "
    "sqlstate=22P02"
)


def _unused_loopback_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
    return port


def _url() -> str:
    port = _unused_loopback_port()
    return f"postgresql+psycopg://aiel_app:{MARKER}@127.0.0.1:{port}/aiel"


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "environment": "test",
        "database_url": SecretStr(_url()),
        **AUTH_SETTINGS,
    }
    values.update(overrides)
    return Settings(**values)


def _lifespan(application: FastAPI) -> AbstractAsyncContextManager[Any]:
    return application.router.lifespan_context(application)


async def _get(
    application: FastAPI, path: str, *, raise_errors: bool = True
) -> httpx.Response:
    transport = httpx.ASGITransport(app=application, raise_app_exceptions=raise_errors)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as client:
        return await client.get(path)


def _data_error() -> StatementError:
    """What SQLAlchemy raises when PostgreSQL rejects a value, with the marker."""
    driver_error = psycopg.errors.InvalidTextRepresentation(
        f'invalid input syntax for type integer: "{MARKER}"'
    )
    return DBAPIError.instance(
        f"SELECT CAST('{MARKER}' AS integer)",
        {"value": MARKER},
        driver_error,
        psycopg.Error,
    )


def _invalidated_connection_error() -> StatementError:
    return DBAPIError.instance(
        "SELECT 1",
        {},
        psycopg.OperationalError(f"server closed the connection to {MARKER}"),
        psycopg.Error,
        connection_invalidated=True,
    )


class _LogRecorder(logging.Handler):
    """Records each message and the sessions closed when it was logged."""

    def __init__(self, closed: list[int]) -> None:
        super().__init__(level=logging.DEBUG)
        self.closed = closed
        self.entries: list[tuple[logging.LogRecord, list[int]]] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.entries.append((record, list(self.closed)))


# The sessions the active ``closed_sessions`` fixture records into. Startup
# recovery (Task 3.8.4) uses sessions of its own; ``_serve_failure`` forgets them
# once the application is up, so only the request's sessions are counted.
_RECORDING: list[list[int]] = []


@pytest.fixture
def closed_sessions(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[int]]:
    closed: list[int] = []
    _RECORDING.append(closed)
    real_close = AsyncSession.close

    async def recording_close(self: AsyncSession) -> None:
        closed.append(id(self))
        await real_close(self)

    monkeypatch.setattr(AsyncSession, "close", recording_close)
    try:
        yield closed
    finally:
        _RECORDING.remove(closed)


@pytest.fixture
def error_log(closed_sessions: list[int]) -> Iterator[_LogRecorder]:
    recorder = _LogRecorder(closed_sessions)
    logger = logging.getLogger(ERRORS_LOGGER)
    logger.addHandler(recorder)
    try:
        yield recorder
    finally:
        logger.removeHandler(recorder)


async def _serve_failure(
    error: Exception, *, debug: bool = False, raise_errors: bool = True
) -> tuple[httpx.Response, list[int]]:
    """Request an endpoint that receives a session and then raises ``error``."""
    application = create_app(_settings(debug=debug))
    seen: list[int] = []

    async def failing(session: DatabaseSession) -> None:
        seen.append(id(session))
        raise error

    application.add_api_route("/failing", failing, methods=["GET"])
    async with _lifespan(application):
        # Not the startup recovery sweep's sessions: the request's cleanup is
        # what these tests measure.
        for recorded in _RECORDING:
            recorded.clear()
        response = await _get(application, "/failing", raise_errors=raise_errors)
    return response, seen


# --- in-process --------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("debug", [False, True])
async def test_database_error_is_answered_and_logged_without_its_message(
    debug: bool,
    error_log: _LogRecorder,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)

    response, seen = await _serve_failure(_data_error(), debug=debug)

    # The same response Starlette gives any unhandled exception without debug.
    assert response.status_code == 500
    assert response.text == "Internal Server Error"
    assert response.headers["content-type"].startswith("text/plain")
    ((record, closed_when_logged),) = error_log.entries
    assert record.levelno == logging.ERROR
    assert record.getMessage() == LOG_PREFIX + DATA_ERROR
    # No traceback, cause or context is attached to the log record.
    assert record.exc_info is None
    assert record.exc_text is None
    # The session was closed (rolling back) before the failure was handled.
    assert closed_when_logged == seen
    # Nothing at any level from any logger contains the marker.
    assert MARKER not in caplog.text
    for captured in caplog.records:
        assert MARKER not in captured.getMessage()
        assert captured.exc_info is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("make_error", "description"),
    [
        (_data_error, DATA_ERROR),
        (
            _invalidated_connection_error,
            "sqlalchemy.exc.OperationalError driver=psycopg.OperationalError "
            "connection_invalidated=True",
        ),
        (
            lambda: psycopg.OperationalError(f"connection to {MARKER} failed"),
            "psycopg.OperationalError",
        ),
        (
            lambda: PoolTimeoutError(f"QueuePool limit reached for {MARKER}"),
            "sqlalchemy.exc.TimeoutError",
        ),
        (
            lambda: SQLAlchemyError(f"generic failure {MARKER}"),
            "sqlalchemy.exc.SQLAlchemyError",
        ),
    ],
)
async def test_each_database_error_type_is_handled(
    make_error: Callable[[], Exception],
    description: str,
    error_log: _LogRecorder,
) -> None:
    response, _ = await _serve_failure(make_error())

    assert response.status_code == 500
    assert response.text == "Internal Server Error"
    ((record, _),) = error_log.entries
    assert record.getMessage() == LOG_PREFIX + description


@pytest.mark.asyncio
async def test_unrelated_exception_is_not_handled_as_a_database_failure(
    error_log: _LogRecorder, closed_sessions: list[int]
) -> None:
    with pytest.raises(RuntimeError, match=UNRELATED_MARKER):
        await _serve_failure(RuntimeError(f"use-case failure {UNRELATED_MARKER}"))

    assert error_log.entries == []
    assert len(closed_sessions) == 1


@pytest.mark.asyncio
async def test_database_error_wrapped_in_another_exception_is_not_handled(
    error_log: _LogRecorder,
) -> None:
    """Documented limitation: only the raised exception's own type is checked."""
    try:
        raise _data_error()
    except DBAPIError as database_error:
        wrapper = RuntimeError("use case failed")
        wrapper.__cause__ = database_error

    with pytest.raises(RuntimeError, match="use case failed") as exc_info:
        await _serve_failure(wrapper)

    assert error_log.entries == []
    assert isinstance(exc_info.value.__cause__, DBAPIError)


class _OddSqlstateError(psycopg.Error):
    sqlstate: ClassVar[str | None] = MARKER  # type: ignore[misc]


def test_description_uses_only_class_names_and_valid_sqlstate() -> None:
    assert describe_database_error(_data_error()) == DATA_ERROR
    assert describe_database_error(_OddSqlstateError(MARKER)) == (
        f"{__name__}._OddSqlstateError"
    )
    assert MARKER not in describe_database_error(_invalidated_connection_error())


# --- real Uvicorn --------------------------------------------------------------


@pytest.mark.parametrize("debug", [False, True])
def test_uvicorn_logs_and_responses_do_not_contain_database_error_messages(
    tmp_path: Path, debug: bool
) -> None:
    run = serve_database_error_app(
        tmp_path,
        {
            "AIEL_ENVIRONMENT": "development",
            "AIEL_DEBUG": "true" if debug else "false",
            "AIEL_DATABASE_URL": _url(),
            **AUTH_ENVIRONMENT,
            "DATABASE_ERROR_APP_MARKER": MARKER,
            "UNRELATED_ERROR_APP_MARKER": UNRELATED_MARKER,
        },
        ["/synthetic-database-error", "/unrelated-error"],
    )

    database_response = run.responses["/synthetic-database-error"]
    unrelated_response = run.responses["/unrelated-error"]
    assert run.returncode == 0, run.log
    assert database_response.status_code == 500
    assert database_response.text == "Internal Server Error"
    assert LOG_PREFIX + DATA_ERROR in run.log
    assert MARKER not in run.log
    assert "Application shutdown complete" in run.log
    # Control: an unrelated exception still takes the normal unhandled path, so
    # the log (and, in debug mode, the response) would show a leaked marker.
    assert unrelated_response.status_code == 500
    assert "Exception in ASGI application" in run.log
    assert UNRELATED_MARKER in run.log
    assert (UNRELATED_MARKER in unrelated_response.text) is debug
