"""Unit tests for the migration configuration, engine and command line (Tasks 1.3.4-5).

No database is needed: creating an engine opens no connection, offline mode
renders SQL only, and connection failures use a closed loopback port. All
credentials are synthetic.
"""

import json
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from alembic.util import CommandError
from pydantic import SecretStr, ValidationError
from sqlalchemy import (
    CheckConstraint,
    Column,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    UniqueConstraint,
    create_engine,
)
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.pool import NullPool
from sqlalchemy.schema import CreateIndex, CreateTable

import app.infrastructure.jobs.models
import app.infrastructure.telemetry.usage
import app.modules.conversations.infrastructure.models
import app.modules.knowledge.infrastructure.models  # noqa: F401 - same
from app.config import Settings
from app.infrastructure.database import DatabaseConfigurationError
from app.infrastructure.database import migrations as migrations_module
from app.infrastructure.database.base import NAMING_CONVENTION, Base, metadata
from app.infrastructure.database.engine import (
    CONNECT_TIMEOUT_SECONDS,
    STATEMENT_TIMEOUT_MILLISECONDS,
)
from app.infrastructure.database.migrations import (
    APPLICATION_SCHEMA,
    VERSION_SCHEMA,
    MigrationError,
    create_migration_engine,
    reject_configured_url,
    require_application_schema,
    run_online_migrations,
)
from app.main_api import create_app
from app.modules.identity.infrastructure.models import User
from tests.support.alembic_runner import (
    ALEMBIC_INI,
    prepare_isolated_project,
    run_alembic,
)

MARKER = "Synthetic-Secret-7f3a9c"
USER_MARKER = "synthetic_migrator_4d1e"
DATABASE_MARKER = "synthetic_db_9b2c"
VALID_URL = (
    f"postgresql+psycopg://{USER_MARKER}:{MARKER}@localhost:5432/{DATABASE_MARKER}"
)
# Nothing listens on port 1 of the loopback interface: connecting fails fast.
UNREACHABLE_URL = (
    f"postgresql+psycopg://{USER_MARKER}:{MARKER}@127.0.0.1:1/{DATABASE_MARKER}"
)
RUNTIME_URL = f"postgresql+psycopg://aiel_app:{MARKER}@127.0.0.1:1/aiel"
BASELINE_REVISION = "73f479f7159c"
USERS_REVISION = "c80d1a7929f1"
DEMO_SESSIONS_REVISION = "5d83dc2409b1"
QUOTAS_AUDIT_REVISION = "9b4e2f7c1a3d"
BUDGET_LEDGER_REVISION = "3c7d9e1f5a20"
ROUTING_METADATA_REVISION = "7a1c4e9b2d60"
RUNTIME_INSERT_REVISION = "8b2d5f0a3c71"
CONVERSATIONS_REVISION = "9c3e6a1b4d82"
USAGE_PROJECTION_REVISION = "f8de71c2b409"
CONVERSATION_MANAGEMENT_REVISION = "d4a7c2e91b35"
KNOWLEDGE_REVISION = "e5b8d3a1c746"
JOBS_REVISION = "f6c9e4b2d857"
HEAD_REVISION = JOBS_REVISION


def _assert_safe(error: BaseException) -> None:
    """Fixed text without the synthetic values and without an exception chain."""
    for rendering in (str(error), repr(error), json.dumps(error.args)):
        for marker in (MARKER, USER_MARKER, DATABASE_MARKER):
            assert marker not in rendering
    assert error.__cause__ is None
    assert error.__context__ is None


def _assert_output_safe(output: str) -> None:
    for marker in (MARKER, USER_MARKER, DATABASE_MARKER):
        assert marker not in output
    assert "Traceback" not in output


# --- settings -----------------------------------------------------------------


def test_migration_url_is_optional_and_independent() -> None:
    settings = Settings()

    assert settings.migration_database_url is None
    assert settings.database_url is None


def test_migration_url_is_a_secret_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AIEL_MIGRATION_DATABASE_URL", VALID_URL)

    settings = Settings()

    assert isinstance(settings.migration_database_url, SecretStr)
    assert settings.migration_database_url.get_secret_value() == VALID_URL
    assert settings.database_url is None  # no copy into the runtime setting
    for rendering in (repr(settings), str(settings), settings.model_dump_json()):
        assert MARKER not in rendering


@pytest.mark.parametrize(
    "url",
    [
        f"postgres://u:{MARKER}@localhost:5432/aiel",
        f"postgresql+psycopg://u:{MARKER}@localhost:5432/aiel#fragment",
        f"postgresql+psycopg://u:{MARKER} @localhost:5432/aiel",
        f"postgresql+psycopg://u:{MARKER}@:5432/aiel",
        f"postgresql+psycopg://u:{MARKER}@localhost:5432/",
    ],
)
def test_invalid_migration_url_is_rejected_without_disclosure(
    monkeypatch: pytest.MonkeyPatch, url: str
) -> None:
    monkeypatch.setenv("AIEL_MIGRATION_DATABASE_URL", url)

    with pytest.raises(ValidationError) as caught:
        Settings()

    error = caught.value
    assert [detail["type"] for detail in error.errors()] == [
        "migration_database_url_format"
    ]
    assert error.errors()[0]["loc"] == ("AIEL_MIGRATION_DATABASE_URL",)
    assert error.errors()[0]["input"] == "[hidden]"
    for rendering in (str(error), repr(error), error.json()):
        assert MARKER not in rendering
    assert error.__cause__ is None
    assert error.__context__ is None


def test_each_database_url_reports_its_own_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AIEL_DATABASE_URL", f"mysql://u:{MARKER}@h:1/d")
    monkeypatch.setenv("AIEL_MIGRATION_DATABASE_URL", f"mysql://u:{MARKER}@h:1/d")

    with pytest.raises(ValidationError) as caught:
        Settings()

    assert {detail["type"] for detail in caught.value.errors()} == {
        "database_url_format",
        "migration_database_url_format",
    }
    assert MARKER not in str(caught.value)


# --- migration engine -----------------------------------------------------------


def test_migration_engine_is_synchronous_and_unpooled() -> None:
    engine = create_migration_engine(SecretStr(VALID_URL))
    try:
        assert isinstance(engine, Engine)
        assert not isinstance(engine, AsyncEngine)
        assert engine.dialect.name == "postgresql"
        assert engine.dialect.driver == "psycopg"
        assert engine.dialect.is_async is False
        assert isinstance(engine.pool, NullPool)
        assert engine.url.render_as_string(hide_password=False) == VALID_URL
        assert MARKER not in repr(engine)
        assert MARKER not in str(engine.url)
    finally:
        engine.dispose()


def test_migration_engine_receives_the_shared_connection_arguments(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    def fake_create_engine(url: object, **kwargs: Any) -> Engine:
        captured.update(kwargs)
        return create_engine("sqlite://")

    monkeypatch.setattr(migrations_module, "create_engine", fake_create_engine)

    create_migration_engine(SecretStr(VALID_URL)).dispose()

    assert captured["poolclass"] is NullPool
    assert captured["hide_parameters"] is True
    assert captured["echo"] is False
    assert captured["echo_pool"] is False
    assert captured["connect_args"] == {
        "hostaddr": "",
        "connect_timeout": CONNECT_TIMEOUT_SECONDS,
        "options": f"-c statement_timeout={STATEMENT_TIMEOUT_MILLISECONDS}",
    }


def test_missing_migration_url_is_rejected() -> None:
    with pytest.raises(DatabaseConfigurationError) as caught:
        create_migration_engine(None)

    assert str(caught.value) == (
        "AIEL_MIGRATION_DATABASE_URL is required by migration commands that "
        "connect to the database; AIEL_DATABASE_URL is never used for migrations"
    )


@pytest.mark.parametrize(
    "url",
    [
        # SQLAlchemy splits an unencoded '@' in the password differently.
        f"postgresql+psycopg://u:{MARKER}@x@localhost:5432/aiel",
        f"postgresql+psycopg://u:{MARKER}@localhost:5432/aiel?host=10.0.0.1",
        f"postgresql+psycopg://u:{MARKER}@localhost:5432/aiel?options=-cx%3D1",
        # Implicit user name or port.
        f"postgresql+psycopg://:{MARKER}@localhost:5432/aiel",
        f"postgresql+psycopg://u:{MARKER}@localhost/aiel",
    ],
)
def test_invalid_migration_urls_name_the_migration_setting(url: str) -> None:
    with pytest.raises(DatabaseConfigurationError) as caught:
        create_migration_engine(SecretStr(url))

    message = str(caught.value)
    assert message.startswith("AIEL_MIGRATION_DATABASE_URL ")
    assert "AIEL_DATABASE_URL " not in message
    _assert_safe(caught.value)


def test_migration_engine_creation_failure_is_reported_by_type_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def failing_create_engine(url: object, **kwargs: Any) -> Engine:
        raise ValueError(f"cannot use {MARKER}")

    monkeypatch.setattr(migrations_module, "create_engine", failing_create_engine)

    with pytest.raises(DatabaseConfigurationError) as caught:
        create_migration_engine(SecretStr(VALID_URL))

    assert str(caught.value) == (
        "Could not create the migration engine from AIEL_MIGRATION_DATABASE_URL: "
        "ValueError"
    )
    _assert_safe(caught.value)


# --- Alembic configuration ----------------------------------------------------------


def test_alembic_ini_contains_no_database_url() -> None:
    config = Config(str(ALEMBIC_INI))

    reject_configured_url(config)  # does not raise
    parser = config.file_config
    options = {
        option for section in parser.sections() for option in parser.options(section)
    }
    assert not {option for option in options if "url" in option}
    assert "postgresql" not in ALEMBIC_INI.read_text(encoding="utf-8")


def test_database_url_in_alembic_configuration_is_refused_unread() -> None:
    config = Config(str(ALEMBIC_INI))
    # A '%' makes configparser interpolation fail if the value were read.
    config.file_config.set(
        config.config_ini_section,
        "sqlalchemy.url",
        f"postgresql+psycopg://u:{MARKER}%%x@localhost:5432/aiel",
    )

    with pytest.raises(MigrationError) as caught:
        reject_configured_url(config)

    assert isinstance(caught.value, CommandError)
    assert "AIEL_MIGRATION_DATABASE_URL" in str(caught.value)
    _assert_safe(caught.value)


def test_migration_history_is_linear_from_the_baseline() -> None:
    script = ScriptDirectory.from_config(Config(str(ALEMBIC_INI)))

    assert script.get_heads() == [HEAD_REVISION]
    assert script.get_bases() == [BASELINE_REVISION]
    revisions = list(script.walk_revisions())  # newest first
    assert [revision.revision for revision in revisions] == [
        JOBS_REVISION,
        KNOWLEDGE_REVISION,
        CONVERSATION_MANAGEMENT_REVISION,
        USAGE_PROJECTION_REVISION,
        CONVERSATIONS_REVISION,
        RUNTIME_INSERT_REVISION,
        ROUTING_METADATA_REVISION,
        BUDGET_LEDGER_REVISION,
        QUOTAS_AUDIT_REVISION,
        DEMO_SESSIONS_REVISION,
        USERS_REVISION,
        BASELINE_REVISION,
    ]
    assert revisions[0].down_revision == KNOWLEDGE_REVISION
    assert revisions[1].down_revision == CONVERSATION_MANAGEMENT_REVISION
    assert revisions[2].down_revision == USAGE_PROJECTION_REVISION
    assert revisions[3].down_revision == CONVERSATIONS_REVISION
    assert revisions[4].down_revision == RUNTIME_INSERT_REVISION
    assert revisions[5].down_revision == ROUTING_METADATA_REVISION
    assert revisions[6].down_revision == BUDGET_LEDGER_REVISION
    assert revisions[7].down_revision == QUOTAS_AUDIT_REVISION
    assert revisions[8].down_revision == DEMO_SESSIONS_REVISION
    assert revisions[9].down_revision == USERS_REVISION
    assert revisions[10].down_revision == BASELINE_REVISION
    assert revisions[11].down_revision is None


# --- metadata --------------------------------------------------------------------


def test_declarative_base_uses_the_shared_metadata() -> None:
    assert Base.metadata is metadata
    assert dict(metadata.naming_convention) == NAMING_CONVENTION
    # Only the tables of the model packages that migrations/env.py imports.
    assert set(metadata.tables) == {
        "users",
        "demo_sessions",
        "quota_counters",
        "security_audit_events",
        "budget_windows",
        "budget_reservations",
        "budget_reservation_scopes",
        "chat_attempts",
        "llm_usage_records",
        "conversations",
        "chat_runs",
        "chat_messages",
        "collections",
        "documents",
        "document_versions",
        "chunks",
        "jobs",
    }
    assert metadata.tables["users"] is User.__table__


def test_naming_convention_names_every_constraint() -> None:
    probe_metadata = MetaData(naming_convention=NAMING_CONVENTION)
    Table("parents", probe_metadata, Column("id", Integer, primary_key=True))
    children = Table(
        "children",
        probe_metadata,
        Column("id", Integer, primary_key=True),
        Column("parent_id", Integer, ForeignKey("parents.id"), nullable=False),
        Column("code", String(20), nullable=False),
        Column("rank", Integer, nullable=False),
        UniqueConstraint("parent_id", "code"),
        CheckConstraint("rank >= 0", name="rank_non_negative"),
    )
    index = Index(None, children.c.code)

    dialect = create_engine("postgresql+psycopg://").dialect  # does not connect
    ddl = str(CreateTable(children).compile(dialect=dialect))
    index_ddl = str(CreateIndex(index).compile(dialect=dialect))

    assert "CONSTRAINT pk_children PRIMARY KEY" in ddl
    assert "CONSTRAINT uq_children_parent_id_code UNIQUE" in ddl
    assert "CONSTRAINT ck_children_rank_non_negative CHECK" in ddl
    assert "CONSTRAINT fk_children_parent_id_parents FOREIGN KEY" in ddl
    assert index_ddl.startswith("CREATE INDEX ix_children_code ")


# --- online execution (no database) ---------------------------------------------


def _never_called(connection: object) -> None:
    raise AssertionError("migrations must not run")


def test_online_migrations_require_the_migration_url() -> None:
    with pytest.raises(MigrationError) as caught:
        run_online_migrations(_never_called)

    assert "AIEL_MIGRATION_DATABASE_URL is required" in str(caught.value)
    _assert_safe(caught.value)


def test_online_migrations_never_fall_back_to_the_runtime_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AIEL_DATABASE_URL", RUNTIME_URL)

    with pytest.raises(MigrationError) as caught:
        run_online_migrations(_never_called)

    assert "AIEL_MIGRATION_DATABASE_URL is required" in str(caught.value)
    _assert_safe(caught.value)


def test_online_migrations_report_invalid_settings_safely(
    isolated_settings_env: Path,
) -> None:
    isolated_settings_env.write_text(
        f"AIEL_MIGRATION_DATABASE_URL=postgres://u:{MARKER}@h:5432/d\n",
        encoding="utf-8",
    )

    with pytest.raises(MigrationError) as caught:
        run_online_migrations(_never_called)

    assert "migration_database_url_format" in str(caught.value)
    _assert_safe(caught.value)


def test_online_connection_failure_is_sanitized(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AIEL_MIGRATION_DATABASE_URL", UNREACHABLE_URL)

    with pytest.raises(MigrationError) as caught:
        run_online_migrations(_never_called)

    assert str(caught.value) == (
        "Migration failed with a database error: sqlalchemy.exc.OperationalError "
        "driver=psycopg.OperationalError"
    )
    _assert_safe(caught.value)


class _SchemaConnection:
    """Answers ``SELECT current_schema()`` with a fixed value."""

    def __init__(self, schema: str | None) -> None:
        self.schema = schema
        self.statements: list[str] = []
        self.in_transaction = False

    @contextmanager
    def begin(self) -> Iterator[None]:
        self.statements.append("BEGIN")
        self.in_transaction = True
        try:
            yield
        finally:
            self.in_transaction = False
            self.statements.append("COMMIT")

    def execute(self, statement: object) -> Any:
        assert self.in_transaction, "the check must run in its own transaction"
        self.statements.append(str(statement))
        schema = self.schema

        class _Result:
            def scalar(self) -> str | None:
                return schema

        return _Result()


def test_schema_names_match_the_provisioning() -> None:
    assert APPLICATION_SCHEMA == "aiel"
    assert VERSION_SCHEMA == "aiel_migrations"


def test_application_schema_is_accepted() -> None:
    connection = _SchemaConnection("aiel")

    require_application_schema(connection)  # type: ignore[arg-type]

    # The check ends its own transaction before Alembic begins the migration one.
    assert connection.statements == ["BEGIN", "SELECT current_schema()", "COMMIT"]


@pytest.mark.parametrize("schema", ["public", "aiel_migrations", None])
def test_other_current_schemas_are_refused(schema: str | None) -> None:
    with pytest.raises(MigrationError) as caught:
        require_application_schema(_SchemaConnection(schema))  # type: ignore[arg-type]

    assert str(caught.value) == (
        "The current schema of AIEL_MIGRATION_DATABASE_URL must be aiel; "
        "provision the database roles first (infra/README.md)"
    )


class _SpyEngine:
    """Wraps an in-memory SQLite engine and records disposal."""

    def __init__(self) -> None:
        self.engine = create_engine("sqlite://", poolclass=NullPool)
        self.disposed = False

    def connect(self) -> Any:
        return self.engine.connect()

    def dispose(self) -> None:
        self.disposed = True
        self.engine.dispose()


@pytest.fixture
def spy_engine(monkeypatch: pytest.MonkeyPatch) -> _SpyEngine:
    spy = _SpyEngine()
    monkeypatch.setenv("AIEL_MIGRATION_DATABASE_URL", VALID_URL)
    monkeypatch.setattr(migrations_module, "create_migration_engine", lambda url: spy)
    return spy


def test_database_error_during_migration_is_sanitized_and_cleaned_up(
    spy_engine: _SpyEngine,
) -> None:
    def failing_migration(connection: object) -> None:
        raise OperationalError(
            f"ALTER TABLE {DATABASE_MARKER}", {"value": MARKER}, Exception(MARKER)
        )

    with pytest.raises(MigrationError) as caught:
        run_online_migrations(failing_migration)

    assert str(caught.value) == (
        "Migration failed with a database error: sqlalchemy.exc.OperationalError "
        "driver=builtins.Exception"
    )
    _assert_safe(caught.value)
    assert spy_engine.disposed


def test_other_errors_propagate_unchanged_after_cleanup(
    spy_engine: _SpyEngine,
) -> None:
    def broken_migration(connection: object) -> None:
        raise ValueError("bug in a migration script")

    with pytest.raises(ValueError, match="bug in a migration script"):
        run_online_migrations(broken_migration)

    assert spy_engine.disposed


def test_successful_run_receives_a_connection_and_cleans_up(
    spy_engine: _SpyEngine,
) -> None:
    received: list[object] = []

    run_online_migrations(received.append)

    assert len(received) == 1
    assert spy_engine.disposed


# --- command line (isolated child process) ----------------------------------------


@pytest.fixture
def project(tmp_path: Path) -> Path:
    prepare_isolated_project(tmp_path)
    return tmp_path


def test_cli_history_and_heads_need_no_database(project: Path) -> None:
    history = run_alembic(project, ["history"], {})
    heads = run_alembic(project, ["heads"], {})

    assert history.returncode == 0, history.stdout
    assert f"<base> -> {BASELINE_REVISION}, baseline" in history.stdout
    assert (
        f"{BASELINE_REVISION} -> {USERS_REVISION}, create identity users"
        in history.stdout
    )
    assert (
        f"{USERS_REVISION} -> {DEMO_SESSIONS_REVISION}, create identity demo sessions"
    ) in history.stdout
    assert (
        f"{DEMO_SESSIONS_REVISION} -> {QUOTAS_AUDIT_REVISION}, "
        "create quota counters and security audit events"
    ) in history.stdout
    assert (
        f"{QUOTAS_AUDIT_REVISION} -> {BUDGET_LEDGER_REVISION}, "
        "create budget ledger, chat attempts and LLM usage records"
    ) in history.stdout
    assert (
        f"{BUDGET_LEDGER_REVISION} -> {ROUTING_METADATA_REVISION}, "
        "add routing metadata to chat attempts and LLM usage records"
    ) in history.stdout
    assert (
        f"{ROUTING_METADATA_REVISION} -> {RUNTIME_INSERT_REVISION}, "
        "restrict runtime inserts on chat attempts and LLM usage records"
    ) in history.stdout
    assert (
        f"{RUNTIME_INSERT_REVISION} -> {CONVERSATIONS_REVISION}, "
        "create conversations, chat runs and messages"
    ) in history.stdout
    assert (
        f"{CONVERSATIONS_REVISION} -> {USAGE_PROJECTION_REVISION}, "
        "add the chat run usage read projection"
    ) in history.stdout
    assert (
        f"{USAGE_PROJECTION_REVISION} -> {CONVERSATION_MANAGEMENT_REVISION}, "
        "add conversation title and logical deletion"
    ) in history.stdout
    assert (
        f"{CONVERSATION_MANAGEMENT_REVISION} -> {KNOWLEDGE_REVISION}, "
        "create the knowledge schema: collections, documents, versions and chunks"
    ) in history.stdout
    assert (
        f"{KNOWLEDGE_REVISION} -> {JOBS_REVISION} (head), "
        "create the durable jobs table and the worker role's grants"
    ) in history.stdout
    assert heads.returncode == 0, heads.stdout
    assert heads.stdout.strip() == f"{HEAD_REVISION} (head)"


def test_cli_offline_sql_needs_no_url(project: Path) -> None:
    result = run_alembic(project, ["upgrade", "head", "--sql"], {})

    assert result.returncode == 0, result.stdout
    # The version table lives in its own schema, out of the runtime role's reach.
    assert "CREATE TABLE aiel_migrations.alembic_version" in result.stdout
    # Expected rendered output, not a query that is executed.
    insert = (
        "INSERT INTO aiel_migrations.alembic_version (version_num) "  # noqa: S608
        f"VALUES ('{BASELINE_REVISION}')"
    )
    assert insert in result.stdout
    # Rendering is deterministic and needs no database: the users table and the
    # runtime restriction (ADR-0007) are part of the rendered SQL.
    assert "CREATE TABLE users (" in result.stdout
    assert "REVOKE UPDATE, DELETE ON users FROM aiel_app;" in result.stdout
    assert run_alembic(project, ["upgrade", "head", "--sql"], {}).stdout == (
        result.stdout
    )


@pytest.mark.parametrize("command", [["upgrade", "head"], ["current"], ["check"]])
def test_cli_online_commands_require_the_migration_url(
    project: Path, command: list[str]
) -> None:
    result = run_alembic(project, command, {"AIEL_DATABASE_URL": RUNTIME_URL})

    assert result.returncode != 0
    assert (
        "FAILED: AIEL_MIGRATION_DATABASE_URL is required by migration commands"
        in result.stdout
    )
    _assert_output_safe(result.stdout)


def test_cli_reads_settings_next_to_the_isolated_package(project: Path) -> None:
    # Proves the child imports the copy (apps/api/.env is never read).
    (project / ".env").write_text(
        f"AIEL_MIGRATION_DATABASE_URL=postgres://u:{MARKER}@h:5432/d\n",
        encoding="utf-8",
    )

    result = run_alembic(project, ["upgrade", "head"], {})

    assert result.returncode != 0
    assert "type=migration_database_url_format" in result.stdout
    _assert_output_safe(result.stdout)


def test_cli_connection_failure_is_sanitized(project: Path) -> None:
    result = run_alembic(
        project,
        ["upgrade", "head"],
        {"AIEL_MIGRATION_DATABASE_URL": UNREACHABLE_URL},
    )

    assert result.returncode != 0
    assert (
        "FAILED: Migration failed with a database error: "
        "sqlalchemy.exc.OperationalError driver=psycopg.OperationalError"
    ) in result.stdout
    _assert_output_safe(result.stdout)


def test_cli_refuses_a_url_in_alembic_ini(project: Path) -> None:
    ini = project / "alembic.ini"
    text = ini.read_text(encoding="utf-8")
    ini.write_text(
        text.replace(
            "[alembic]\n",
            f"[alembic]\nsqlalchemy.url = {UNREACHABLE_URL}\n",
            1,
        ),
        encoding="utf-8",
    )

    result = run_alembic(
        project, ["upgrade", "head"], {"AIEL_MIGRATION_DATABASE_URL": VALID_URL}
    )

    assert result.returncode != 0
    assert "FAILED: sqlalchemy.url must not be set" in result.stdout
    _assert_output_safe(result.stdout)


def test_new_revisions_follow_the_template_and_lint_rules(project: Path) -> None:
    result = run_alembic(project, ["revision", "-m", "probe change"], {})

    assert result.returncode == 0, result.stdout
    created = [
        path
        for path in (project / "migrations" / "versions").glob("*.py")
        if path.name.endswith("_probe_change.py")
    ]
    assert len(created) == 1
    source = created[0].read_text(encoding="utf-8")
    assert f'down_revision: str | Sequence[str] | None = "{HEAD_REVISION}"' in (source)
    lint = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "ruff", "check", "--no-cache", str(created[0])],
        capture_output=True,
        text=True,
        check=False,
    )
    assert lint.returncode == 0, lint.stdout


def test_api_composition_root_does_not_load_migrations(tmp_path: Path) -> None:
    prepare_isolated_project(tmp_path)
    probe = (
        "import sys, app.main_api; "
        "print(sorted(m for m in sys.modules "
        "if m == 'alembic' or m.startswith('alembic.') "
        "or m == 'app.infrastructure.database.migrations'))"
    )

    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", probe],
        cwd=tmp_path,
        env={"PATH": "", "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "[]"


@pytest.mark.asyncio
async def test_api_startup_does_not_use_the_migration_url() -> None:
    settings = Settings(environment="test", migration_database_url=SecretStr(VALID_URL))
    application = create_app(settings)

    with pytest.raises(DatabaseConfigurationError) as caught:
        async with application.router.lifespan_context(application):
            pass  # pragma: no cover - startup must fail

    assert str(caught.value) == (
        "AIEL_DATABASE_URL is required by a process that uses the database"
    )
    _assert_safe(caught.value)
