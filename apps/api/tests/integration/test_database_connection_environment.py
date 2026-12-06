"""libpq environment variables and service files against the connection policy.

Each test sets ``PG*`` variables in the test process only (restored afterwards),
then connects through ``create_database`` to the disposable PostgreSQL. The
application itself never reads or changes these variables.
"""

from pathlib import Path

import pytest
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError

from app.infrastructure.database import create_database

# Unresolvable by definition (RFC 2606): only an address from elsewhere could
# make a connection to it succeed.
UNRESOLVABLE_HOST = "db.invalid"


def _with_url_changes(database_url: SecretStr, **changes: object) -> SecretStr:
    url = make_url(database_url.get_secret_value()).set(**changes)  # type: ignore[arg-type]
    return SecretStr(url.render_as_string(hide_password=False))


async def _connection_facts(database_url: SecretStr) -> dict[str, str]:
    database = create_database(database_url)
    try:
        async with database.engine.connect() as connection:
            row = (
                await connection.execute(
                    text(
                        "SELECT current_setting('statement_timeout'), current_user, "
                        "current_database()"
                    )
                )
            ).one()
            raw = await connection.get_raw_connection()
            info = raw.driver_connection.info  # type: ignore[union-attr]
            return {
                "statement_timeout": row[0],
                "user": row[1],
                "database": row[2],
                "host": info.host,
                "hostaddr": info.hostaddr,
                "port": str(info.port),
                "connect_timeout": info.get_parameters().get("connect_timeout", ""),
            }
    finally:
        await database.dispose()


def _expected(database_url: SecretStr) -> dict[str, str]:
    url = make_url(database_url.get_secret_value())
    return {
        "statement_timeout": "30s",
        "user": str(url.username),
        "database": str(url.database),
        "host": str(url.host),
        "port": str(url.port),
        "connect_timeout": "10",
    }


@pytest.mark.asyncio
async def test_pghostaddr_cannot_redirect_the_connection(
    database_url: SecretStr, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without the explicit empty ``hostaddr`` this connects to PGHOSTADDR."""
    real_address = make_url(database_url.get_secret_value()).host
    assert real_address is not None
    monkeypatch.setenv("PGHOSTADDR", real_address)
    redirected = _with_url_changes(database_url, host=UNRESOLVABLE_HOST)

    with pytest.raises(OperationalError, match="failed to resolve host"):
        await _connection_facts(redirected)


@pytest.mark.asyncio
async def test_environment_and_service_file_cannot_change_target_or_timeouts(
    database_url: SecretStr, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    service_file = tmp_path / "pg_service.conf"
    service_file.write_text(
        "[aiel_test]\n"
        "host=192.0.2.1\n"
        "hostaddr=192.0.2.1\n"
        "port=1\n"
        "user=postgres\n"
        "dbname=postgres\n"
        "connect_timeout=1\n"
        "options=-c statement_timeout=0\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("PGSERVICEFILE", str(service_file))
    monkeypatch.setenv("PGSERVICE", "aiel_test")
    monkeypatch.setenv("PGHOST", "192.0.2.1")
    monkeypatch.setenv("PGPORT", "1")
    monkeypatch.setenv("PGUSER", "postgres")
    monkeypatch.setenv("PGDATABASE", "postgres")
    monkeypatch.setenv("PGOPTIONS", "-c statement_timeout=0")
    monkeypatch.setenv("PGCONNECT_TIMEOUT", "1")

    facts = await _connection_facts(database_url)

    expected = _expected(database_url)
    assert {key: facts[key] for key in expected} == expected
    assert facts["hostaddr"] == expected["host"]


@pytest.mark.asyncio
async def test_tls_settings_from_the_environment_are_preserved(
    database_url: SecretStr, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The disposable server has no TLS, so requiring it must fail."""
    monkeypatch.setenv("PGSSLMODE", "require")

    with pytest.raises(OperationalError, match="server does not support SSL"):
        await _connection_facts(database_url)


@pytest.mark.asyncio
async def test_password_file_is_used_when_the_url_has_no_password(
    database_url: SecretStr, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    url = make_url(database_url.get_secret_value())
    password_file = tmp_path / "pgpass"
    password_file.write_text(
        f"{url.host}:{url.port}:{url.database}:{url.username}:{url.password}\n",
        encoding="utf-8",
    )
    password_file.chmod(0o600)
    monkeypatch.setenv("PGPASSFILE", str(password_file))
    without_password = _with_url_changes(database_url, password=None)

    facts = await _connection_facts(without_password)

    assert facts["user"] == url.username
    assert facts["statement_timeout"] == "30s"
