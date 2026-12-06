"""Unit tests for the database engine and session factory (no database needed).

Creating an engine opens no connection, so these tests need no PostgreSQL. All
credentials are synthetic.
"""

import json
from collections.abc import AsyncIterator
from typing import Any

import pytest
import pytest_asyncio
from pydantic import SecretStr
from sqlalchemy.engine import Engine
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import AsyncAdaptedQueuePool

from app.config import Settings
from app.infrastructure.database import (
    Database,
    DatabaseConfigurationError,
    create_database,
    parse_database_url,
)

MARKER = "Synthetic-Secret-7f3a9c"
VALID_URL = f"postgresql+psycopg://aiel_app:{MARKER}@localhost:5432/aiel"
ENGINE_FACTORY = "app.infrastructure.database.engine.create_async_engine"
SESSION_FACTORY = "app.infrastructure.database.engine.async_sessionmaker"


def _assert_safe(error: BaseException) -> None:
    """The error is fixed text without the marker and without an exception chain."""
    for rendering in (str(error), repr(error), json.dumps(error.args)):
        assert MARKER not in rendering
    assert error.__cause__ is None
    assert error.__context__ is None


@pytest_asyncio.fixture
async def database() -> AsyncIterator[Database]:
    database = create_database(SecretStr(VALID_URL))
    yield database
    await database.dispose()


# --- engine, pool and session factory -----------------------------------------


@pytest.mark.asyncio
async def test_engine_uses_the_async_psycopg_dialect(database: Database) -> None:
    engine = database.engine

    assert isinstance(engine, AsyncEngine)
    assert engine.dialect.name == "postgresql"
    assert engine.dialect.driver == "psycopg"
    assert engine.dialect.is_async is True


@pytest.mark.asyncio
async def test_engine_settings(database: Database) -> None:
    engine = database.engine

    assert engine.echo is False
    assert engine.sync_engine.hide_parameters is True
    assert isinstance(engine.pool, AsyncAdaptedQueuePool)
    assert engine.pool.size() == 5
    assert engine.pool.checkedout() == 0  # creating the engine opened nothing


@pytest.mark.asyncio
async def test_engine_receives_centralized_pool_and_timeout_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, Any]] = []

    def recording_create(url: Any, **kwargs: Any) -> AsyncEngine:
        calls.append(kwargs)
        return create_async_engine(url, **kwargs)

    monkeypatch.setattr(ENGINE_FACTORY, recording_create)

    database = create_database(SecretStr(VALID_URL))
    await database.dispose()

    (kwargs,) = calls
    assert kwargs["pool_size"] == 5
    assert kwargs["max_overflow"] == 5
    assert kwargs["pool_timeout"] == 30
    assert kwargs["pool_pre_ping"] is True
    assert kwargs["echo"] is False
    assert kwargs["echo_pool"] is False
    assert kwargs["hide_parameters"] is True
    assert kwargs["connect_args"] == {
        "hostaddr": "",
        "connect_timeout": 10,
        "options": "-c statement_timeout=30000",
    }


@pytest.mark.asyncio
async def test_session_factory_configuration(database: Database) -> None:
    factory = database.session_factory

    assert factory.class_ is AsyncSession
    assert factory.kw["bind"] is database.engine
    assert factory.kw["expire_on_commit"] is False
    # Default autobegin; a session never commits by itself.
    assert factory.kw.get("autobegin", True) is True


@pytest.mark.asyncio
async def test_sessions_are_independent(database: Database) -> None:
    async with (
        database.session_factory() as first,
        database.session_factory() as second,
    ):
        assert first is not second
        assert first.bind is second.bind is database.engine


@pytest.mark.asyncio
async def test_each_call_creates_an_independent_engine() -> None:
    first = create_database(SecretStr(VALID_URL))
    second = create_database(SecretStr(VALID_URL))
    try:
        assert first.engine is not second.engine
        assert first.engine.pool is not second.engine.pool
        assert first.session_factory is not second.session_factory
    finally:
        await first.dispose()
        await second.dispose()


@pytest.mark.asyncio
async def test_engine_and_url_renderings_mask_the_password(database: Database) -> None:
    engine = database.engine

    # repr(AsyncEngine) shows no URL; the sync engine and the URL mask the password.
    assert MARKER not in repr(engine)
    for rendering in (repr(engine.sync_engine), str(engine.url), repr(engine.url)):
        assert MARKER not in rendering
        assert "aiel_app:***@localhost" in rendering


# --- URL validation against SQLAlchemy's parser --------------------------------


@pytest.mark.parametrize(
    "url",
    [
        VALID_URL,
        "postgresql+psycopg://localhost/aiel",
        "postgresql+psycopg://aiel_app@db.internal:6543/aiel",
        f"postgresql+psycopg://aiel_app:{MARKER}%40%2F%3A%3F@127.0.0.1/aiel",
        f"postgresql+psycopg://aiel_app:{MARKER}@[::1]:5432/aiel",
        f"postgresql+psycopg://aiel_app:{MARKER}@DB.Example/aiel?sslmode=require",
        f"postgresql+psycopg://aiel_app:{MARKER}%20%23%3F@localhost/ai%20el",
        f"postgresql+psycopg://[2001:db8::1]:5432/aiel?application_name={MARKER}",
    ],
)
def test_valid_urls_are_parsed_without_rewriting(url: str) -> None:
    # Every URL here is also accepted by Settings.
    settings = Settings(database_url=SecretStr(url))
    assert settings.database_url is not None

    parsed = parse_database_url(settings.database_url)

    assert parsed.drivername == "postgresql+psycopg"
    assert parsed.host is not None
    assert parsed.database is not None


def test_parsed_url_components_are_decoded_once() -> None:
    parsed = parse_database_url(
        SecretStr("postgresql+psycopg://us%3Aer:p%40ss%2Fw@localhost:6543/ai%20el")
    )

    components = (parsed.username, parsed.password, parsed.port, parsed.database)
    assert components == ("us:er", "p@ss/w", 6543, "ai el")


@pytest.mark.parametrize(
    ("url", "reason"),
    [
        # Unencoded '@' in the password: SQLAlchemy moves part of it into the host.
        (f"postgresql+psycopg://aiel_app:x@{MARKER}@localhost/aiel", "inconsistent"),
        (f"postgresql+psycopg://aiel_app:{MARKER}@x@localhost/aiel", "inconsistent"),
        # Empty query values are dropped by SQLAlchemy.
        (f"postgresql+psycopg://u:{MARKER}@localhost/aiel?sslmode=", "inconsistent"),
        # Query parameters that would override the target, credentials or timeouts.
        (f"postgresql+psycopg://u:{MARKER}@localhost/aiel?host=evil", "reserved"),
        (
            f"postgresql+psycopg://u:{MARKER}@localhost/aiel?hostaddr=10.0.0.1",
            "reserved",
        ),
        (f"postgresql+psycopg://u:{MARKER}@localhost/aiel?port=1", "reserved"),
        (f"postgresql+psycopg://u:{MARKER}@localhost/aiel?user=postgres", "reserved"),
        (f"postgresql+psycopg://u@localhost/aiel?password={MARKER}", "reserved"),
        (f"postgresql+psycopg://u:{MARKER}@localhost/aiel?dbname=other", "reserved"),
        (f"postgresql+psycopg://u:{MARKER}@localhost/aiel?service=x", "reserved"),
        (f"postgresql+psycopg://u:{MARKER}@localhost/aiel?passfile=x", "reserved"),
        (
            f"postgresql+psycopg://u:{MARKER}@localhost/aiel?connect_timeout=0",
            "reserved",
        ),
        (
            f"postgresql+psycopg://u:{MARKER}@localhost/aiel?options=-c%20x%3D1",
            "reserved",
        ),
        (f"postgresql+psycopg://u:{MARKER}@localhost/aiel?HOST=evil", "reserved"),
    ],
)
def test_ambiguous_or_overriding_urls_are_rejected_without_disclosure(
    url: str, reason: str
) -> None:
    # Settings accept these URLs: the problem is only visible to SQLAlchemy.
    settings = Settings(database_url=SecretStr(url))
    assert settings.database_url is not None

    with pytest.raises(DatabaseConfigurationError) as exc_info:
        create_database(settings.database_url)

    message = str(exc_info.value)
    assert message.startswith("AIEL_DATABASE_URL ")
    if reason == "inconsistent":
        assert "not parsed consistently" in message
    else:
        assert "must not set the query parameters" in message
    _assert_safe(exc_info.value)


def test_non_psycopg_dialect_is_rejected() -> None:
    # Settings reject this scheme already; the engine checks it independently.
    url = f"postgresql+asyncpg://aiel_app:{MARKER}@localhost/aiel"

    with pytest.raises(DatabaseConfigurationError, match="postgresql\\+psycopg") as e:
        parse_database_url(SecretStr(url))

    _assert_safe(e.value)


def test_unparsable_url_is_rejected_without_disclosure() -> None:
    with pytest.raises(DatabaseConfigurationError, match="could not be parsed") as e:
        parse_database_url(SecretStr(f"not a url {MARKER}"))

    _assert_safe(e.value)


def test_missing_url_is_rejected() -> None:
    with pytest.raises(
        DatabaseConfigurationError, match="AIEL_DATABASE_URL is required"
    ):
        create_database(None)


def test_engine_creation_failure_is_reported_by_type_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def failing_create(url: Any, **kwargs: Any) -> AsyncEngine:
        raise ValueError(f"cannot use {url.render_as_string(hide_password=False)}")

    monkeypatch.setattr(ENGINE_FACTORY, failing_create)

    with pytest.raises(DatabaseConfigurationError) as exc_info:
        create_database(SecretStr(VALID_URL))

    assert str(exc_info.value).endswith(": ValueError")
    _assert_safe(exc_info.value)


@pytest.mark.parametrize(
    "url",
    [
        # libpq would take the missing user from PGUSER, a service file or the
        # operating-system user, and the missing port from PGPORT or a service file.
        f"postgresql+psycopg://aiel_app:{MARKER}@localhost/aiel",
        "postgresql+psycopg://localhost:5432/aiel",
        f"postgresql+psycopg://:{MARKER}@localhost:5432/aiel",
    ],
)
def test_urls_without_explicit_user_or_port_are_rejected(url: str) -> None:
    # Valid for Settings and unambiguous for SQLAlchemy.
    settings = Settings(database_url=SecretStr(url))
    assert settings.database_url is not None
    parse_database_url(settings.database_url)

    with pytest.raises(DatabaseConfigurationError) as exc_info:
        create_database(settings.database_url)

    assert "must specify the user name and port explicitly" in str(exc_info.value)
    _assert_safe(exc_info.value)


def test_session_factory_failure_disposes_the_engine(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    created: list[AsyncEngine] = []
    disposed: list[Engine] = []
    real_dispose = Engine.dispose

    def recording_create(url: Any, **kwargs: Any) -> AsyncEngine:
        engine = create_async_engine(url, **kwargs)
        created.append(engine)
        return engine

    def recording_dispose(self: Engine, close: bool = True) -> None:
        disposed.append(self)
        real_dispose(self, close)

    def failing_session_factory(*args: Any, **kwargs: Any) -> Any:
        raise ValueError(f"cannot bind {MARKER}")

    monkeypatch.setattr(ENGINE_FACTORY, recording_create)
    monkeypatch.setattr(Engine, "dispose", recording_dispose)
    monkeypatch.setattr(SESSION_FACTORY, failing_session_factory)

    with pytest.raises(DatabaseConfigurationError) as exc_info:
        create_database(SecretStr(VALID_URL))

    assert str(exc_info.value).endswith(": ValueError")
    _assert_safe(exc_info.value)
    (engine,) = created
    assert disposed == [engine.sync_engine]
