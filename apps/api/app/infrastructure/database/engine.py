"""Async engine and session factory for one process (ADR-0005).

A process composition root calls ``create_database`` once, inside its event loop,
and disposes the result at shutdown. Creating the engine opens no connection:
connections are made on first use, so a database that is unavailable at startup
does not prevent the process from starting.

The configured URL is validated against SQLAlchemy's own parser and passed to the
engine unchanged; it is never rewritten. All failures raise
``DatabaseConfigurationError`` with a fixed message (at most an exception type
name), raised outside any ``except`` block so that it carries neither a cause nor
a context that could hold the URL. This does not protect against inspection of
traceback locals or process memory.

It does not cover errors raised later, while connecting or executing statements.
Those come from psycopg and PostgreSQL. In the tested cases they did not contain
the password, but they can contain the host, port, user name, database name,
query-parameter values and values echoed by the server (``hide_parameters`` only
keeps SQLAlchemy from rendering bound parameters). The API handles them at its
HTTP boundary (``app.infrastructure.database.errors``).

libpq and psycopg fill every connection parameter that is not set explicitly from
``PG*`` environment variables and, when ``PGSERVICE`` names one, a service file.
So that they cannot change the connection target or the timeouts:

- the URL must name the user and port explicitly (the host and database are
  required by ``Settings``), and the query must not set the parameters in
  ``RESERVED_QUERY_PARAMETERS``;
- ``hostaddr`` is passed explicitly as empty: psycopg then resolves the URL host
  itself and connects to that address, ignoring ``PGHOSTADDR``;
- ``connect_timeout`` and ``options`` are passed explicitly, which overrides
  ``PGCONNECT_TIMEOUT``, ``PGOPTIONS`` and service-file values.

Parameters that are not set this way still follow the environment and a service
file, by design: TLS settings (``PGSSLMODE``, ``PGSSLROOTCERT``, ...), the
password when the URL has none (``PGPASSWORD``, ``PGPASSFILE``) and session
defaults such as ``PGAPPNAME`` or ``PGCLIENTENCODING``.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final
from urllib.parse import parse_qsl, unquote, urlsplit

from pydantic import SecretStr
from sqlalchemy.engine import URL, make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.config.settings import DATABASE_URL_SCHEME

# Connection pool, one per process. The pool bounds concurrent database work of the
# process at POOL_SIZE + MAX_OVERFLOW connections.
POOL_SIZE: Final = 5
MAX_OVERFLOW: Final = 5
POOL_TIMEOUT_SECONDS: Final = 30
POOL_PRE_PING: Final = True

# Explicit timeouts (ADR-0005, Engineering Standards §3.4): establishing a
# connection, and each statement on the server. A use case that needs a longer
# statement sets ``SET LOCAL statement_timeout`` inside its own transaction.
CONNECT_TIMEOUT_SECONDS: Final = 10
STATEMENT_TIMEOUT_MILLISECONDS: Final = 30_000

# libpq connection parameters that may not come from the URL query: they would
# override the host, port, credentials or database parsed from the URL, or the
# timeouts set above. SQLAlchemy passes query parameters to the driver as
# connection parameters, and ``connect_args`` silently override them.
RESERVED_QUERY_PARAMETERS: Final = frozenset(
    {
        "host",
        "hostaddr",
        "port",
        "user",
        "password",
        "passfile",
        "dbname",
        "service",
        "connect_timeout",
        "options",
    }
)

_MESSAGES: Final = {
    "missing": "AIEL_DATABASE_URL is required by a process that uses the database",
    "unparsable": "AIEL_DATABASE_URL could not be parsed by SQLAlchemy",
    "inconsistent": (
        "AIEL_DATABASE_URL is not parsed consistently by SQLAlchemy; "
        "percent-encode reserved characters (for example '@', ':', '/', '?') in "
        "the user name, password and database name, and do not use empty query "
        "values"
    ),
    "driver": f"AIEL_DATABASE_URL must use the {DATABASE_URL_SCHEME} dialect",
    "reserved_query": (
        "AIEL_DATABASE_URL must not set the query parameters "
        + ", ".join(sorted(RESERVED_QUERY_PARAMETERS))
    ),
    "implicit_target": (
        "AIEL_DATABASE_URL must specify the user name and port explicitly, so "
        "that libpq environment variables and service files cannot select them"
    ),
}


class DatabaseConfigurationError(Exception):
    """The database could not be configured; the message never contains the URL."""


@dataclass(frozen=True, slots=True)
class Database:
    """The engine and session factory owned by one process composition root."""

    engine: AsyncEngine
    session_factory: async_sessionmaker[AsyncSession]

    async def dispose(self) -> None:
        """Close all pooled connections; sessions must not be used afterwards."""
        await self.engine.dispose()


def _query_lists(pairs: Sequence[tuple[str, str]]) -> dict[str, list[str]]:
    query: dict[str, list[str]] = {}
    for key, value in pairs:
        query.setdefault(key, []).append(value)
    return query


def _sqlalchemy_query_lists(
    query: Mapping[str, str | Sequence[str]],
) -> dict[str, list[str]]:
    return {
        key: [value] if isinstance(value, str) else list(value)
        for key, value in query.items()
    }


def _problem(raw: str, url: URL) -> str | None:
    """Return the message key of the first problem with the parsed URL, if any.

    ``Settings`` validates the URL shape with ``urllib.parse``. SQLAlchemy uses its
    own parser, which splits some URLs differently (for example an unencoded '@'
    in the password moves part of the password into the host) and drops empty
    query values. Each component SQLAlchemy will use must equal the component
    ``urllib.parse`` sees; host names are compared case-insensitively.
    """
    if url.drivername != DATABASE_URL_SCHEME:
        return "driver"
    try:
        parts = urlsplit(raw)
        port = parts.port
    except ValueError:
        return "inconsistent"
    expected = (
        None if parts.username is None else unquote(parts.username),
        None if parts.password is None else unquote(parts.password),
        parts.hostname,
        port,
        unquote(parts.path.removeprefix("/")),
        _query_lists(parse_qsl(parts.query, keep_blank_values=True)),
    )
    actual = (
        url.username,
        url.password,
        None if url.host is None else url.host.lower(),
        url.port,
        url.database,
        _sqlalchemy_query_lists(url.query),
    )
    if expected != actual:
        return "inconsistent"
    if RESERVED_QUERY_PARAMETERS & {key.lower() for key in url.query}:
        return "reserved_query"
    return None


def parse_database_url(database_url: SecretStr) -> URL:
    """Parse the configured URL with SQLAlchemy and check it is unambiguous."""
    raw = database_url.get_secret_value()
    problem: str | None = None
    try:
        url = make_url(raw)
    except Exception:
        problem = "unparsable"
    else:
        problem = _problem(raw, url)
    if problem is not None:
        raise DatabaseConfigurationError(_MESSAGES[problem])
    return url


def create_database(database_url: SecretStr | None) -> Database:
    """Create the process's engine and session factory without connecting.

    The URL must also name the user and port explicitly (see the module
    docstring). If creating the session factory fails, the engine is disposed.

    Sessions from the factory do not expire objects on commit, autobegin a
    transaction on first use and never commit on their own: the use case owns
    each transaction (Architecture §4.7).
    """
    if database_url is None:
        raise DatabaseConfigurationError(_MESSAGES["missing"])
    url = parse_database_url(database_url)
    if not url.username or url.port is None:
        raise DatabaseConfigurationError(_MESSAGES["implicit_target"])
    failure = ""
    engine: AsyncEngine | None = None
    try:
        engine = create_async_engine(
            url,
            echo=False,
            echo_pool=False,
            # Keep SQL parameters out of SQLAlchemy's exception messages and logs.
            # Server and driver messages may still quote values.
            hide_parameters=True,
            pool_size=POOL_SIZE,
            max_overflow=MAX_OVERFLOW,
            pool_timeout=POOL_TIMEOUT_SECONDS,
            pool_pre_ping=POOL_PRE_PING,
            connect_args={
                # Empty, not absent: psycopg resolves the URL host into the
                # address libpq connects to instead of reading PGHOSTADDR.
                "hostaddr": "",
                "connect_timeout": CONNECT_TIMEOUT_SECONDS,
                "options": f"-c statement_timeout={STATEMENT_TIMEOUT_MILLISECONDS}",
            },
        )
        session_factory = async_sessionmaker(engine, expire_on_commit=False)
        return Database(engine=engine, session_factory=session_factory)
    except Exception as error:
        failure = type(error).__name__
    if engine is not None:
        # No connection has been opened yet, so disposing the empty pool needs no
        # event loop.
        engine.sync_engine.dispose()
    raise DatabaseConfigurationError(
        f"Could not create the database engine from AIEL_DATABASE_URL: {failure}"
    )
