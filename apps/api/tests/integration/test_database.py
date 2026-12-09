"""Integration tests for the async engine, pool and sessions on real PostgreSQL."""

import asyncio
import secrets
import traceback
from collections.abc import Awaitable, Callable

import httpx
import pytest
from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy import Table, func, insert, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.pool import QueuePool

from app.config import Settings
from app.infrastructure.database import Database, DatabaseSession, create_database
from app.main_api import create_app
from tests.support.identity import AUTH_SETTINGS

MARKER = "Synthetic-Secret-7f3a9c"


def _pool(database: Database) -> QueuePool:
    pool = database.engine.pool
    assert isinstance(pool, QueuePool)
    return pool


def _with_url_changes(admin_url: SecretStr, **changes: object) -> SecretStr:
    """Derive a test URL; ``query`` entries are added to the query string."""
    url = make_url(admin_url.get_secret_value())
    query = changes.pop("query", None)
    url = url.set(**changes)  # type: ignore[arg-type]
    if isinstance(query, dict):
        url = url.update_query_dict(query)
    return SecretStr(url.render_as_string(hide_password=False))


async def _count(database: Database, table: Table) -> int:
    async with database.session_factory() as session:
        result = await session.execute(select(func.count()).select_from(table))
        return result.scalar_one()


async def _connections_named(database: Database, application_name: str) -> int:
    async with database.session_factory() as session:
        result = await session.execute(
            text(
                "SELECT count(*) FROM pg_stat_activity "
                "WHERE application_name = :name AND pid <> pg_backend_pid()"
            ),
            {"name": application_name},
        )
        return int(result.scalar_one())


async def _eventually(check: Callable[[], Awaitable[bool]]) -> bool:
    """Poll a server-side condition that settles asynchronously (max 5 s)."""
    for _ in range(50):
        if await check():
            return True
        await asyncio.sleep(0.1)
    return False


async def _get_health_status(application: FastAPI) -> int:
    transport = httpx.ASGITransport(app=application)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as client:
        return (await client.get("/health")).status_code


def _rendered_chain(error: BaseException) -> str:
    return "".join(traceback.format_exception(error)) + repr(error.args)


# --- connection and server settings -------------------------------------------


@pytest.mark.asyncio
async def test_select_one(database: Database) -> None:
    async with database.session_factory() as session:
        result = await session.execute(text("SELECT 1"))

        assert result.scalar_one() == 1


@pytest.mark.asyncio
async def test_connection_uses_async_psycopg_and_statement_timeout(
    database: Database,
) -> None:
    async with database.engine.connect() as connection:
        raw = await connection.get_raw_connection()
        driver_type = type(raw.driver_connection)
        timeout = await connection.scalar(text("SHOW statement_timeout"))

    assert driver_type.__name__ == "AsyncConnection"
    assert driver_type.__module__.startswith("psycopg")
    assert timeout == "30s"


@pytest.mark.asyncio
async def test_statement_timeout_cancels_long_statements(database: Database) -> None:
    async with database.session_factory() as session, session.begin():
        await session.execute(text("SET LOCAL statement_timeout = 100"))
        with pytest.raises(OperationalError, match="statement timeout"):
            await session.execute(text("SELECT pg_sleep(5)"))


# --- independent sessions -----------------------------------------------------


@pytest.mark.asyncio
async def test_concurrent_sessions_use_separate_connections(
    database: Database,
) -> None:
    async def backend_pid() -> int:
        async with database.session_factory() as session, session.begin():
            pid = (await session.execute(text("SELECT pg_backend_pid()"))).scalar_one()
            await asyncio.sleep(0.2)  # hold the connection while the other runs
            return int(pid)

    first, second = await asyncio.gather(backend_pid(), backend_pid())

    assert first != second
    assert _pool(database).checkedout() == 0


@pytest.mark.asyncio
async def test_uncommitted_changes_are_invisible_to_other_sessions(
    database: Database, items: Table
) -> None:
    async with database.session_factory() as writer:
        async with writer.begin():
            await writer.execute(insert(items).values(id=1, label="pending"))
            assert await _count(database, items) == 0  # other session
            in_transaction = await writer.execute(
                select(func.count()).select_from(items)
            )
            assert in_transaction.scalar_one() == 1  # own transaction
        assert await _count(database, items) == 1  # committed by ``begin()``


# --- explicit transactions ----------------------------------------------------


@pytest.mark.asyncio
async def test_explicit_commit_persists(database: Database, items: Table) -> None:
    async with database.session_factory() as session, session.begin():
        await session.execute(insert(items).values(id=1, label="committed"))

    assert await _count(database, items) == 1


@pytest.mark.asyncio
async def test_exception_in_transaction_rolls_back(
    database: Database, items: Table
) -> None:
    async def failing_use_case() -> None:
        async with database.session_factory() as session, session.begin():
            await session.execute(insert(items).values(id=1, label="lost"))
            raise RuntimeError("simulated use-case failure")

    with pytest.raises(RuntimeError, match="simulated use-case failure"):
        await failing_use_case()

    assert await _count(database, items) == 0
    assert _pool(database).checkedout() == 0


@pytest.mark.asyncio
async def test_explicit_rollback(database: Database, items: Table) -> None:
    async with database.session_factory() as session:
        await session.execute(insert(items).values(id=1, label="rolled back"))
        await session.rollback()
        await session.execute(insert(items).values(id=2, label="kept"))
        await session.commit()

    async with database.session_factory() as session:
        labels = (await session.execute(select(items.c.label))).scalars().all()

    assert labels == ["kept"]


@pytest.mark.asyncio
async def test_closing_a_session_never_commits(
    database: Database, items: Table
) -> None:
    async with database.session_factory() as session:
        await session.execute(insert(items).values(id=1, label="not committed"))
        assert session.in_transaction()

    assert await _count(database, items) == 0
    assert _pool(database).checkedout() == 0


# --- FastAPI session dependency -----------------------------------------------


@pytest.mark.asyncio
async def test_request_sessions_commit_only_when_the_use_case_does(
    admin_url: SecretStr, database: Database, items: Table
) -> None:
    application = create_app(
        Settings(environment="test", **AUTH_SETTINGS, database_url=admin_url)
    )

    async def uncommitted(session: DatabaseSession) -> None:
        await session.execute(insert(items).values(id=1, label="uncommitted"))

    async def committed(session: DatabaseSession) -> None:
        async with session.begin():
            await session.execute(insert(items).values(id=2, label="committed"))

    async def failing(session: DatabaseSession) -> None:
        async with session.begin():
            await session.execute(insert(items).values(id=3, label="failed"))
            raise RuntimeError("simulated use-case failure")

    for path, endpoint in (
        ("/uncommitted", uncommitted),
        ("/committed", committed),
        ("/failing", failing),
    ):
        application.add_api_route(path, endpoint, methods=["POST"])

    async with application.router.lifespan_context(application):
        transport = httpx.ASGITransport(app=application, raise_app_exceptions=False)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            statuses = [
                (await client.post(path)).status_code
                for path in ("/uncommitted", "/committed", "/failing")
            ]
        app_database = application.state.database
        assert isinstance(app_database, Database)
        assert _pool(app_database).checkedout() == 0  # every session was closed
        health = await _get_health_status(application)

    assert statuses == [200, 200, 500]
    assert health == 200
    async with database.session_factory() as session:
        rows = await session.execute(select(items.c.label).order_by(items.c.id))
        assert rows.scalars().all() == ["committed"]


# --- resource cleanup ---------------------------------------------------------


@pytest.mark.asyncio
async def test_sessions_return_connections_and_dispose_closes_them(
    admin_url: SecretStr, database: Database
) -> None:
    name = f"aiel-it-{secrets.token_hex(4)}"
    tracked = create_database(
        _with_url_changes(admin_url, query={"application_name": name})
    )
    try:
        sessions = [tracked.session_factory() for _ in range(3)]
        for session in sessions:
            await session.execute(text("SELECT 1"))
        assert _pool(tracked).checkedout() == 3
        for session in sessions:
            await session.close()

        assert _pool(tracked).checkedout() == 0
        assert _pool(tracked).checkedin() == 3  # pooled for reuse
        assert await _connections_named(database, name) == 3
    finally:
        await tracked.dispose()

    async def all_closed() -> bool:
        return await _connections_named(database, name) == 0

    assert await _eventually(all_closed)


@pytest.mark.asyncio
async def test_cancellation_closes_the_session_and_stops_the_query(
    admin_url: SecretStr, database: Database
) -> None:
    name = f"aiel-it-{secrets.token_hex(4)}"
    tracked = create_database(
        _with_url_changes(admin_url, query={"application_name": name})
    )
    started = asyncio.Event()
    try:

        async def long_query() -> None:
            async with tracked.session_factory() as session:
                await session.execute(text("SELECT 1"))
                started.set()
                await session.execute(text("SELECT pg_sleep(20)"))

        task = asyncio.create_task(long_query())
        await asyncio.wait_for(started.wait(), timeout=10)
        await asyncio.sleep(0.2)  # let pg_sleep start on the server
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

        assert _pool(tracked).checkedout() == 0

        async def no_active_query() -> bool:
            async with database.session_factory() as session:
                result = await session.execute(
                    text(
                        "SELECT count(*) FROM pg_stat_activity "
                        "WHERE application_name = :name AND state = 'active'"
                    ),
                    {"name": name},
                )
                return int(result.scalar_one()) == 0

        assert await _eventually(no_active_query)
    finally:
        await tracked.dispose()


@pytest.mark.asyncio
async def test_pre_ping_replaces_a_terminated_connection(database: Database) -> None:
    async with database.session_factory() as session:
        first_pid = (
            await session.execute(text("SELECT pg_backend_pid()"))
        ).scalar_one()
    assert _pool(database).checkedin() == 1

    admin = create_database(
        SecretStr(database.engine.url.render_as_string(hide_password=False))
    )
    try:
        async with admin.engine.connect() as connection:
            terminated = await connection.scalar(
                text("SELECT pg_terminate_backend(:pid)"), {"pid": first_pid}
            )
        assert terminated is True
    finally:
        await admin.dispose()

    async with database.session_factory() as session:
        second_pid = (
            await session.execute(text("SELECT pg_backend_pid()"))
        ).scalar_one()

    assert second_pid != first_pid


# --- failures without secret disclosure ---------------------------------------


@pytest.mark.asyncio
async def test_authentication_failure_does_not_disclose_the_password(
    admin_url: SecretStr,
) -> None:
    wrong = create_database(_with_url_changes(admin_url, password=MARKER))
    try:
        with pytest.raises(OperationalError) as exc_info:
            async with wrong.session_factory() as session:
                await session.execute(text("SELECT 1"))
    finally:
        await wrong.dispose()

    assert "password authentication failed" in str(exc_info.value)
    assert MARKER not in _rendered_chain(exc_info.value)


@pytest.mark.asyncio
async def test_unreachable_server_does_not_disclose_the_password(
    admin_url: SecretStr,
) -> None:
    # Port 1 on loopback: nothing listens there, the connection is refused.
    unreachable = create_database(
        _with_url_changes(admin_url, password=MARKER, host="127.0.0.1", port=1)
    )
    try:
        with pytest.raises(OperationalError) as exc_info:
            async with unreachable.session_factory() as session:
                await session.execute(text("SELECT 1"))
    finally:
        await unreachable.dispose()

    assert MARKER not in _rendered_chain(exc_info.value)


@pytest.mark.asyncio
async def test_connection_failure_in_a_request_returns_a_generic_error(
    admin_url: SecretStr,
) -> None:
    settings = Settings(
        environment="test",
        **AUTH_SETTINGS,
        database_url=_with_url_changes(admin_url, password=MARKER),
    )
    application = create_app(settings)

    async def select_one(session: DatabaseSession) -> None:
        await session.execute(text("SELECT 1"))

    application.add_api_route("/select", select_one, methods=["GET"])

    async with application.router.lifespan_context(application):
        transport = httpx.ASGITransport(app=application, raise_app_exceptions=False)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            response = await client.get("/select")

    assert response.status_code == 500
    assert response.text == "Internal Server Error"


@pytest.mark.asyncio
async def test_hide_parameters_hides_sqlalchemy_rendering_only(
    database: Database,
) -> None:
    """``hide_parameters`` is not a guarantee: the server may quote the value."""
    with pytest.raises(DBAPIError) as exc_info:
        async with database.session_factory() as session:
            await session.execute(
                text("SELECT CAST(:value AS integer)"), {"value": MARKER}
            )

    message = str(exc_info.value)
    assert "[SQL parameters hidden due to hide_parameters=True]" in message
    assert "'value'" not in message  # SQLAlchemy does not render the parameters
    # Characterization of the limitation: PostgreSQL echoes the invalid input.
    assert MARKER in message
    assert isinstance(exc_info.value.orig, Exception)


@pytest.mark.asyncio
async def test_session_is_usable_after_a_failed_statement(database: Database) -> None:
    async with database.session_factory() as session:
        with pytest.raises(DBAPIError):
            await session.execute(text("SELECT 1/0"))
        await session.rollback()
        result = await session.execute(text("SELECT 1"))
        assert result.scalar_one() == 1
    assert isinstance(session, AsyncSession)
    assert _pool(database).checkedout() == 0
