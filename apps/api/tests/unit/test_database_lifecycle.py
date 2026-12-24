"""Database lifecycle in the API: lifespan, application state and session dependency.

No database is needed: the engine connects lazily and these tests never execute a
statement. The configured URL points at a loopback port nothing listens on.
"""

import asyncio
import socket
from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager
from typing import Any, ClassVar, cast

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.pool import QueuePool

from app.config import Settings
from app.infrastructure.database import (
    Database,
    DatabaseConfigurationError,
    DatabaseSession,
    create_database,
    get_database,
)
from app.main_api import create_app
from app.modules.conversations import (
    CHAT_RUNTIME_STATE_ATTRIBUTE,
    ChatExecutor,
    ChatRuntime,
    RunRecoveryReport,
)
from tests.support.identity import AUTH_SETTINGS

MARKER = "Synthetic-Secret-7f3a9c"

# Every API path (Tasks 1.2.3, 2.3.3, Block 2.5 and Tasks 3.8.1, 3.8.3).
API_PATHS = {
    "/health",
    "/api/v1/me",
    "/api/v1/auth/demo-sessions",
    "/api/v1/auth/demo-sessions/current",
    "/api/v1/collections",
    "/api/v1/collections/{collection_id}",
    "/api/v1/conversations",
    "/api/v1/conversations/{conversation_id}",
    "/api/v1/conversations/{conversation_id}/runs",
    "/api/v1/chat/runs/{run_id}",
    "/api/v1/chat/runs/{run_id}/cancel",
    "/api/v1/models",
}


def _unused_loopback_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
    return port


def _url() -> str:
    return f"postgresql+psycopg://aiel_app:{MARKER}@127.0.0.1:{_unused_loopback_port()}/aiel"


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


async def _request(
    application: FastAPI, method: str, path: str, *, raise_errors: bool = True
) -> httpx.Response:
    transport = httpx.ASGITransport(app=application, raise_app_exceptions=raise_errors)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as client:
        return await client.request(method, path)


def _pool(database: Database) -> QueuePool:
    pool = database.engine.pool
    assert isinstance(pool, QueuePool)
    return pool


def _state_database(application: FastAPI) -> Database | None:
    database = getattr(application.state, "database", None)
    assert database is None or isinstance(database, Database)
    return database


# --- lifespan -----------------------------------------------------------------


def test_building_the_application_creates_no_database() -> None:
    application = create_app(_settings())

    assert _state_database(application) is None
    assert set(application.openapi()["paths"]) == API_PATHS


def test_application_and_openapi_build_without_database_url() -> None:
    application = create_app(Settings(environment="test"))

    assert _state_database(application) is None
    assert set(application.openapi()["paths"]) == API_PATHS


@pytest.mark.asyncio
async def test_lifespan_requires_database_url() -> None:
    application = create_app(Settings(environment="test"))

    with pytest.raises(DatabaseConfigurationError, match="AIEL_DATABASE_URL") as e:
        async with _lifespan(application):
            pass  # pragma: no cover - startup fails before this

    assert e.value.__cause__ is None
    assert e.value.__context__ is None
    assert _state_database(application) is None


@pytest.mark.asyncio
async def test_lifespan_rejects_ambiguous_url_without_disclosure() -> None:
    url = f"postgresql+psycopg://aiel_app:x@{MARKER}@localhost/aiel"
    application = create_app(_settings(database_url=SecretStr(url)))

    with pytest.raises(DatabaseConfigurationError) as exc_info:
        async with _lifespan(application):
            pass  # pragma: no cover - startup fails before this

    assert MARKER not in str(exc_info.value)
    assert MARKER not in repr(exc_info.value)
    assert exc_info.value.__context__ is None
    assert _state_database(application) is None


@pytest.mark.asyncio
async def test_lifespan_creates_and_disposes_the_database(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    disposed: list[Database] = []
    real_dispose = Database.dispose

    async def recording_dispose(self: Database) -> None:
        disposed.append(self)
        await real_dispose(self)

    monkeypatch.setattr(Database, "dispose", recording_dispose)
    application = create_app(_settings())

    async with _lifespan(application):
        database = _state_database(application)
        assert database is not None
        # Startup does not connect: a database that is down does not block it.
        assert _pool(database).checkedout() == 0
        assert _pool(database).checkedin() == 0

    assert disposed == [database]
    assert _state_database(application) is None


@pytest.mark.asyncio
async def test_lifespan_owns_the_chat_runtime_and_starts_no_background_work() -> None:
    application = create_app(_settings())
    before = set(asyncio.all_tasks())

    async with _lifespan(application):
        runtime = getattr(application.state, CHAT_RUNTIME_STATE_ATTRIBUTE, None)
        assert isinstance(runtime, ChatRuntime)
        # Startup makes one bounded recovery attempt (a database that is down is
        # tolerated, so nothing is held) and starts no task (D14: no background
        # platform); executions live and die inside the requests that start them.
        database = _state_database(application)
        assert database is not None
        assert _pool(database).checkedout() == 0
        assert _pool(database).checkedin() == 0
        assert set(asyncio.all_tasks()) - before == set()

    assert getattr(application.state, CHAT_RUNTIME_STATE_ATTRIBUTE, None) is None
    async with _lifespan(application):
        again = getattr(application.state, CHAT_RUNTIME_STATE_ATTRIBUTE)
        assert again is not runtime  # a restart builds a new one


@pytest.mark.asyncio
async def test_failure_while_running_disposes_the_database(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    disposed: list[Database] = []

    async def recording_dispose(self: Database) -> None:
        disposed.append(self)
        await self.engine.dispose()

    monkeypatch.setattr(Database, "dispose", recording_dispose)
    application = create_app(_settings())

    running: list[Database | None] = []

    async def run_and_fail() -> None:
        async with _lifespan(application):
            running.append(_state_database(application))
            raise RuntimeError("simulated failure")

    with pytest.raises(RuntimeError, match="simulated failure"):
        await run_and_fail()

    assert disposed == running
    assert disposed[0] is not None
    assert _state_database(application) is None


class _RejectingState:
    """Application state that refuses to store (or to remove) attributes."""

    reject_set: bool

    def __init__(self, *, reject_set: bool) -> None:
        object.__setattr__(self, "reject_set", reject_set)

    def __setattr__(self, name: str, value: Any) -> None:
        if self.reject_set:
            raise RuntimeError("state rejected the attribute")
        object.__setattr__(self, name, value)

    def __delattr__(self, name: str) -> None:
        raise RuntimeError("state rejected the removal")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("reject_set", "message"),
    [(True, "rejected the attribute"), (False, "rejected the removal")],
)
async def test_state_registration_failures_dispose_the_database(
    monkeypatch: pytest.MonkeyPatch, reject_set: bool, message: str
) -> None:
    created: list[Database] = []
    disposed: list[Database] = []
    real_create = create_database

    def recording_create(database_url: SecretStr | None) -> Database:
        database = real_create(database_url)
        created.append(database)
        return database

    async def recording_dispose(self: Database) -> None:
        disposed.append(self)
        await self.engine.dispose()

    monkeypatch.setattr("app.main_api.create_database", recording_create)
    monkeypatch.setattr(Database, "dispose", recording_dispose)
    application = create_app(_settings())
    application.state = _RejectingState(reject_set=reject_set)  # type: ignore[assignment]

    with pytest.raises(RuntimeError, match=message):
        async with _lifespan(application):
            pass

    assert len(created) == 1
    assert disposed == created


@pytest.mark.asyncio
async def test_lifespan_can_restart_with_a_new_engine() -> None:
    application = create_app(_settings())

    async with _lifespan(application):
        first = _state_database(application)
    async with _lifespan(application):
        second = _state_database(application)

    assert first is not None
    assert second is not None
    assert first is not second
    assert first.engine is not second.engine


@pytest.mark.asyncio
async def test_application_instances_have_independent_databases() -> None:
    first_app = create_app(_settings())
    second_app = create_app(_settings())

    async with _lifespan(first_app), _lifespan(second_app):
        first = _state_database(first_app)
        second = _state_database(second_app)
        assert first is not None
        assert second is not None
        assert first is not second
        assert first.engine is not second.engine
        assert first.session_factory is not second.session_factory

    assert _state_database(first_app) is None
    assert _state_database(second_app) is None


@pytest.mark.asyncio
async def test_health_does_not_use_the_database() -> None:
    application = create_app(_settings())

    async with _lifespan(application):
        response = await _request(application, "GET", "/health")
        database = _state_database(application)
        assert database is not None
        # The configured database does not exist; no connection was attempted.
        assert _pool(database).checkedin() == 0
        assert _pool(database).checkedout() == 0

    assert response.status_code == 200
    assert response.content == b'{"status":"ok"}'


@pytest.mark.asyncio
async def test_health_and_openapi_are_unchanged_by_database_configuration() -> None:
    application = create_app(
        _settings(environment="development", api_docs_enabled=True)
    )

    async with _lifespan(application):
        openapi = await _request(application, "GET", "/openapi.json")

    assert openapi.status_code == 200
    assert set(openapi.json()["paths"]) == API_PATHS
    assert MARKER not in openapi.text


# --- session dependency -------------------------------------------------------


class _RecordingSession(AsyncSession):
    """Records lifecycle calls; no statement is executed, so nothing connects."""

    events: ClassVar[list[tuple[str, int]]] = []

    async def commit(self) -> None:
        type(self).events.append(("commit", id(self)))
        await super().commit()

    async def rollback(self) -> None:
        type(self).events.append(("rollback", id(self)))
        await super().rollback()

    async def close(self) -> None:
        type(self).events.append(("close", id(self)))
        await super().close()


@pytest_asyncio.fixture
async def recording_app() -> AsyncIterator[tuple[FastAPI, list[int]]]:
    """An application whose session factory produces ``_RecordingSession``.

    Exposes ``GET /session`` (returns normally), ``GET /failing`` (raises after
    receiving the session) and ``GET /streaming`` (reports in its streamed body
    whether the session was already closed). The ids of the sessions the
    endpoints received are collected in the returned list.
    """
    _RecordingSession.events = []
    seen: list[int] = []
    application = create_app(_settings())

    async def use_session(session: DatabaseSession) -> dict[str, bool]:
        seen.append(id(session))
        return {"active": session.is_active}

    async def fail_with_session(session: DatabaseSession) -> None:
        seen.append(id(session))
        raise RuntimeError("simulated use-case failure")

    application.add_api_route("/session", use_session, methods=["GET"])

    async def stream_with_session(session: DatabaseSession) -> StreamingResponse:
        seen.append(id(session))
        session_id = id(session)

        async def body() -> AsyncIterator[bytes]:
            closed = ("close", session_id) in _RecordingSession.events
            yield b"closed" if closed else b"open"

        return StreamingResponse(body())

    application.add_api_route("/failing", fail_with_session, methods=["GET"])
    application.add_api_route("/streaming", stream_with_session, methods=["GET"])

    async with _lifespan(application):
        database = _state_database(application)
        assert database is not None
        factory = cast(
            async_sessionmaker[AsyncSession],
            async_sessionmaker(
                database.engine, class_=_RecordingSession, expire_on_commit=False
            ),
        )
        application.state.database = Database(database.engine, factory)
        yield application, seen
        application.state.database = database


@pytest.mark.asyncio
async def test_each_request_gets_a_new_session_that_is_closed(
    recording_app: tuple[FastAPI, list[int]],
) -> None:
    application, seen = recording_app

    first = await _request(application, "GET", "/session")
    second = await _request(application, "GET", "/session")

    assert first.status_code == second.status_code == 200
    assert len(seen) == 2
    assert seen[0] != seen[1]
    assert _RecordingSession.events == [("close", seen[0]), ("close", seen[1])]


@pytest.mark.asyncio
async def test_dependency_never_commits_and_closes_on_failure(
    recording_app: tuple[FastAPI, list[int]],
) -> None:
    application, seen = recording_app

    response = await _request(application, "GET", "/failing", raise_errors=False)

    assert response.status_code == 500
    assert response.text == "Internal Server Error"
    (session_id,) = seen
    assert _RecordingSession.events == [("close", session_id)]
    assert not any(event == "commit" for event, _ in _RecordingSession.events)


@pytest.mark.asyncio
async def test_session_is_closed_before_a_streamed_body_is_sent(
    recording_app: tuple[FastAPI, list[int]],
) -> None:
    application, _ = recording_app

    response = await _request(application, "GET", "/streaming")

    assert response.status_code == 200
    assert response.content == b"closed"


@pytest.mark.asyncio
async def test_session_dependency_requires_the_running_lifespan() -> None:
    application = create_app(_settings())

    async def use_session(session: DatabaseSession) -> None:
        raise AssertionError("not reached")  # pragma: no cover

    application.add_api_route("/session", use_session, methods=["GET"])

    with pytest.raises(RuntimeError, match="lifespan is not running"):
        await _request(application, "GET", "/session")


@pytest.mark.asyncio
async def test_get_database_returns_the_application_database() -> None:
    application = create_app(_settings())
    seen: list[Database] = []

    async def handler(request: Request) -> None:
        seen.append(get_database(request))

    application.add_api_route("/db", handler, methods=["GET"])

    async with _lifespan(application):
        response = await _request(application, "GET", "/db")
        assert seen == [_state_database(application)]

    assert response.status_code == 200


# --- the startup recovery sweep (Task 3.8.4) ------------------


@pytest.mark.asyncio
async def test_startup_runs_one_bounded_sweep(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []

    async def recording(self: Any, **kwargs: Any) -> RunRecoveryReport:
        calls.append(kwargs)
        return RunRecoveryReport(runs=0, released=0, recovered=0)

    monkeypatch.setattr(ChatExecutor, "recover_runs", recording)
    application = create_app(_settings())

    async with _lifespan(application):
        await asyncio.sleep(0.05)
        assert calls == [{"limit": 50}]  # once, at most 50 runs, never repeated

    assert calls == [{"limit": 50}]


@pytest.mark.asyncio
async def test_a_hung_sweep_cannot_hold_startup_beyond_its_bound(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def hanging(self: Any, **kwargs: Any) -> RunRecoveryReport:
        await asyncio.sleep(3_600)
        raise AssertionError("unreachable")

    monkeypatch.setattr(ChatExecutor, "recover_runs", hanging)
    monkeypatch.setattr("app.main_api.STARTUP_SWEEP_SECONDS", 0.2)
    application = create_app(_settings())
    started = asyncio.get_running_loop().time()

    async with _lifespan(application):
        elapsed = asyncio.get_running_loop().time() - started
        assert elapsed < 2.0  # the bound, not the hang
        assert _state_database(application) is not None


def test_the_sweep_bounds_are_the_adr_values() -> None:
    from app import main_api

    assert main_api.STARTUP_SWEEP_RUNS == 50
    assert main_api.STARTUP_SWEEP_SECONDS == 5.0


@pytest.mark.asyncio
async def test_an_unreachable_database_does_not_stop_startup_or_health() -> None:
    application = create_app(_settings())  # a loopback port nothing listens on

    async with _lifespan(application):
        response = await _request(application, "GET", "/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
