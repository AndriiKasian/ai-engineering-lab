"""The test-only role and the mandatory guard (Task 1.6.2, SE-01 narrowing).

``aiel_test_admin`` exists only in disposable test projects. These tests show what
it may do (its own schemas and databases, catalog reads) and that administrative
capabilities are denied. The last tests run ``pytest`` in a subprocess to show
that a direct invocation cannot bypass the guard.
"""

import os
import secrets
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError, OperationalError

from app.infrastructure.database import describe_database_error
from app.infrastructure.database.migrations import create_migration_engine
from tests.support.disposable_postgres import IntegrationTargets

TEST_ADMIN = "aiel_test_admin"
INSUFFICIENT_PRIVILEGE = "42501"
API_ROOT = Path(__file__).resolve().parents[2]


def _rows(url: SecretStr, sql: str) -> list[tuple[object, ...]]:
    engine = create_migration_engine(url)
    try:
        with engine.connect() as connection:
            return [tuple(row) for row in connection.execute(text(sql))]
    finally:
        engine.dispose()


def _autocommit(url: SecretStr, *statements: str) -> None:
    engine = create_migration_engine(url).execution_options(
        isolation_level="AUTOCOMMIT"
    )
    try:
        with engine.connect() as connection:
            for statement in statements:
                connection.execute(text(statement))
    finally:
        engine.dispose()


def _assert_denied(url: SecretStr, statement: str) -> None:
    with pytest.raises(DBAPIError) as caught:
        _autocommit(url, statement)
    sqlstate = getattr(caught.value.orig, "sqlstate", None)
    assert sqlstate == INSUFFICIENT_PRIVILEGE, describe_database_error(caught.value)


def _with_database(url: SecretStr, name: str) -> SecretStr:
    parsed = make_url(url.get_secret_value()).set(database=name)
    return SecretStr(parsed.render_as_string(hide_password=False))


# --- intended privileges ------------------------------------------------------------


def test_test_role_has_only_createdb(admin_url: SecretStr) -> None:
    rows = _rows(
        admin_url,
        "SELECT current_user, rolsuper, rolcreaterole, rolcreatedb, rolreplication, "
        "rolbypassrls, rolinherit, current_setting('is_superuser') "
        "FROM pg_roles WHERE rolname = current_user",
    )

    assert rows == [(TEST_ADMIN, False, False, True, False, False, False, "off")]


def test_test_role_has_no_memberships(admin_url: SecretStr) -> None:
    rows = _rows(
        admin_url,
        "SELECT roleid::regrole::text, member::regrole::text FROM pg_auth_members "
        "WHERE member = current_user::regrole OR roleid = current_user::regrole",
    )

    assert rows == []


def test_test_role_privileges_are_limited_to_the_test_database(
    admin_url: SecretStr,
) -> None:
    row = _rows(
        admin_url,
        "SELECT has_database_privilege(current_database(), 'CONNECT'), "
        "has_database_privilege(current_database(), 'CREATE'), "
        "has_database_privilege(current_database(), 'TEMPORARY'), "
        "has_database_privilege('postgres', 'CONNECT'), "
        "has_schema_privilege('public', 'CREATE'), "
        "has_schema_privilege('aiel', 'USAGE'), "
        "has_schema_privilege('aiel_migrations', 'USAGE')",
    )[0]

    assert row == (True, True, False, False, False, False, False)


def test_test_role_manages_its_own_schema_and_database(admin_url: SecretStr) -> None:
    schema = f"aiel_it_{secrets.token_hex(6)}"
    database = f"aiel_it_mig_{secrets.token_hex(6)}"

    _autocommit(
        admin_url,
        f'CREATE SCHEMA "{schema}"',
        f'CREATE TABLE "{schema}".t (id int)',
        f'DROP SCHEMA "{schema}" CASCADE',
        f'CREATE DATABASE "{database}"',
    )
    try:
        owner = _rows(
            _with_database(admin_url, database),
            "SELECT datdba::regrole::text FROM pg_database "
            "WHERE datname = current_database()",
        )
    finally:
        _autocommit(admin_url, f'DROP DATABASE IF EXISTS "{database}" WITH (FORCE)')

    assert owner == [(TEST_ADMIN,)]
    engine = create_migration_engine(admin_url)
    try:
        with engine.connect() as connection:
            remaining = connection.execute(
                text(
                    "SELECT 1 FROM pg_database WHERE datname = :database "
                    "UNION ALL SELECT 1 FROM pg_namespace WHERE nspname = :schema"
                ),
                {"database": database, "schema": schema},
            ).all()
    finally:
        engine.dispose()
    assert remaining == []


# --- denied administrative capabilities -------------------------------------------


@pytest.mark.parametrize(
    "statement",
    [
        pytest.param("CREATE ROLE aiel_it_denied_role", id="create-role"),
        pytest.param("ALTER ROLE aiel_app NOLOGIN", id="alter-app-role"),
        pytest.param("SET ROLE aiel_app", id="set-role-app"),
        pytest.param("SET ROLE aiel_migrator", id="set-role-migrator"),
        pytest.param("ALTER SYSTEM SET work_mem = '1MB'", id="alter-system"),
        pytest.param("SELECT rolpassword FROM pg_authid", id="read-pg-authid"),
        pytest.param("SELECT pg_read_file('postgresql.conf')", id="read-server-file"),
        pytest.param("COPY (SELECT 1) TO PROGRAM 'true'", id="copy-to-program"),
        pytest.param("CREATE TABLE aiel.aiel_it_denied (id int)", id="create-in-aiel"),
        pytest.param(
            "SELECT * FROM aiel_migrations.alembic_version", id="read-version-table"
        ),
        pytest.param("CREATE TABLE public.aiel_it_denied (id int)", id="create-public"),
        pytest.param("DROP DATABASE postgres", id="drop-foreign-database"),
    ],
)
def test_test_role_is_denied_administrative_operations(
    admin_url: SecretStr, statement: str
) -> None:
    _assert_denied(admin_url, statement)


def test_test_role_cannot_assume_the_bootstrap_role(admin_url: SecretStr) -> None:
    owner = _rows(
        admin_url,
        "SELECT datdba::regrole::text FROM pg_database "
        "WHERE datname = current_database()",
    )[0][0]

    _assert_denied(admin_url, f'SET ROLE "{owner}"')


def test_test_role_cannot_terminate_other_roles_sessions(
    admin_url: SecretStr, app_url: SecretStr
) -> None:
    runtime = create_migration_engine(app_url)
    try:
        with runtime.connect() as connection:
            pid = connection.execute(text("SELECT pg_backend_pid()")).scalar_one()
            _assert_denied(admin_url, f"SELECT pg_terminate_backend({int(pid)})")
            still_alive = connection.execute(text("SELECT 1")).scalar_one()
    finally:
        runtime.dispose()

    assert still_alive == 1


def test_test_role_cannot_connect_to_other_databases(admin_url: SecretStr) -> None:
    with pytest.raises(OperationalError) as caught:
        _rows(_with_database(admin_url, "postgres"), "SELECT 1")

    assert "permission denied for database" in str(caught.value.orig)


# --- the guard cannot be bypassed by a direct pytest run ----------------------------


def _run_pytest(environment: dict[str, str]) -> subprocess.CompletedProcess[str]:
    child = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith("AIEL_")
    }
    child.update(environment)
    # Fixed argv: this interpreter's pytest on one integration test.
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            "no:cacheprovider",
            "-q",
            "tests/integration/test_database.py::test_select_one",
        ],
        cwd=API_ROOT,
        env=child,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def _configuration(targets: IntegrationTargets) -> dict[str, str]:
    return {
        "AIEL_TEST_ADMIN_DATABASE_URL": targets.admin_url.get_secret_value(),
        "AIEL_TEST_APP_DATABASE_URL": targets.app_url.get_secret_value(),
        "AIEL_TEST_MIGRATION_DATABASE_URL": targets.migrator_url.get_secret_value(),
        "AIEL_TEST_POSTGRES_CONTAINER": targets.container,
        "AIEL_TEST_COMPOSE_PROJECT": targets.project,
    }


# A fresh wrong password per run; it must never appear in the child's output.
WRONG_PASSWORD = f"wrong-{secrets.token_hex(8)}"


def _wrong_password(url: SecretStr) -> str:
    parsed = make_url(url.get_secret_value()).set(password=WRONG_PASSWORD)
    return parsed.render_as_string(hide_password=False)


def test_direct_pytest_runs_with_a_valid_configuration(
    disposable_target: IntegrationTargets,
) -> None:
    """Control: the same invocation passes when the guard accepts the target."""
    result = _run_pytest(_configuration(disposable_target))

    assert result.returncode == 0, result.stdout[-2000:]
    assert "1 passed" in result.stdout


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        pytest.param(
            {"AIEL_TEST_COMPOSE_PROJECT": "aiel-main"},
            "AIEL_TEST_POSTGRES_CONTAINER is not",
            id="other-project",
        ),
        pytest.param(
            {"AIEL_TEST_APP_DATABASE_URL": ""},
            "not set: AIEL_TEST_APP_DATABASE_URL",
            id="missing-secondary-url",
        ),
    ],
)
def test_direct_pytest_is_refused_before_any_connection(
    disposable_target: IntegrationTargets, change: dict[str, str], expected: str
) -> None:
    configuration = _configuration(disposable_target)
    # Wrong passwords everywhere: a connection attempt would show up as an
    # authentication failure, so its absence shows the guard ran first.
    for name in (
        "AIEL_TEST_ADMIN_DATABASE_URL",
        "AIEL_TEST_APP_DATABASE_URL",
        "AIEL_TEST_MIGRATION_DATABASE_URL",
    ):
        configuration[name] = _wrong_password(SecretStr(configuration[name]))
    configuration.update(change)

    result = _run_pytest(configuration)

    output = result.stdout + result.stderr
    assert result.returncode != 0
    assert "refusing to run the integration suite" in output or "not set:" in output
    assert expected in output
    assert "1 error" in output
    assert "skipped" not in output
    assert "password authentication failed" not in output
    assert WRONG_PASSWORD not in output


def test_direct_pytest_is_refused_for_a_port_the_container_does_not_publish(
    disposable_target: IntegrationTargets,
) -> None:
    """Consistent configuration, but not this container's port: Docker check."""
    configuration = _configuration(disposable_target)
    for name in (
        "AIEL_TEST_ADMIN_DATABASE_URL",
        "AIEL_TEST_APP_DATABASE_URL",
        "AIEL_TEST_MIGRATION_DATABASE_URL",
    ):
        url = make_url(_wrong_password(SecretStr(configuration[name])))
        assert url.port is not None
        configuration[name] = url.set(port=url.port + 1).render_as_string(
            hide_password=False
        )

    result = _run_pytest(configuration)

    output = result.stdout + result.stderr
    assert result.returncode != 0
    assert "loopback-published PostgreSQL port" in output
    assert "1 error" in output
    assert "password authentication failed" not in output
    assert WRONG_PASSWORD not in output
