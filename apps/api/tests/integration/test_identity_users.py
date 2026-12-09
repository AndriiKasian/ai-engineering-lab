"""The identity module's ``users`` table on a real PostgreSQL (Block 2.3.1).

Runs on the provisioned database of the disposable instance with the real roles:
the migration role ``aiel_migrator`` applies the repository's migrations, and
the runtime role ``aiel_app`` reads and writes users through the module's data
access functions. Every test starts with empty application schemas and leaves
them empty (``downgrade base``). All identities are synthetic.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import datetime

import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.database import Database, create_database
from app.infrastructure.database.migrations import create_migration_engine
from app.modules.identity.infrastructure.users import add_user_if_absent, find_user
from tests.support.alembic_runner import ALEMBIC_INI
from tests.support.identity import SYNTHETIC_ISSUER

BASELINE_REVISION = "73f479f7159c"
USERS_REVISION = "c80d1a7929f1"
OTHER_ISSUER = "https://aiel-other-tenant.auth.example/"
SUBJECT = "auth0|synthetic-user-1"

UNIQUE_VIOLATION = "23505"
NOT_NULL_VIOLATION = "23502"
CHECK_VIOLATION = "23514"
STRING_TOO_LONG = "22001"
INSUFFICIENT_PRIVILEGE = "42501"


def _query(url: SecretStr, sql: str, **parameters: object) -> list[tuple[object, ...]]:
    engine = create_migration_engine(url)
    try:
        with engine.connect() as connection:
            return [tuple(row) for row in connection.execute(text(sql), parameters)]
    finally:
        engine.dispose()


def _schema_objects(admin_url: SecretStr) -> list[tuple[object, ...]]:
    return _query(
        admin_url,
        "SELECT n.nspname, c.relname FROM pg_class c "
        "JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname IN ('aiel', 'aiel_migrations') ORDER BY 1, 2",
    )


def _versions(url: SecretStr) -> list[str]:
    rows = _query(url, "SELECT version_num FROM aiel_migrations.alembic_version")
    return [str(row[0]) for row in rows]


@pytest.fixture
def migrated(
    monkeypatch: pytest.MonkeyPatch, migrator_url: SecretStr, admin_url: SecretStr
) -> Iterator[Config]:
    """Apply the repository's migrations as ``aiel_migrator``; remove them after."""
    assert _schema_objects(admin_url) == [], "application schemas are not empty"
    monkeypatch.setenv("AIEL_MIGRATION_DATABASE_URL", migrator_url.get_secret_value())
    config = Config(str(ALEMBIC_INI))
    config.attributes["configure_logging"] = False
    command.upgrade(config, "head")
    try:
        yield config
    finally:
        command.downgrade(config, "base")
        assert _schema_objects(admin_url) == [
            ("aiel_migrations", "alembic_version"),
            ("aiel_migrations", "alembic_version_pkc"),
        ]
        engine = create_migration_engine(migrator_url)
        try:
            with engine.begin() as connection:
                connection.execute(text("DROP TABLE aiel_migrations.alembic_version"))
        finally:
            engine.dispose()
        assert _schema_objects(admin_url) == []


@pytest_asyncio.fixture
async def runtime(migrated: Config, app_url: SecretStr) -> AsyncIterator[Database]:
    """The runtime role's engine, as the API process creates it."""
    database = create_database(app_url)
    try:
        yield database
    finally:
        await database.dispose()


async def _add(database: Database, issuer: str, subject: str) -> uuid.UUID:
    async with database.session_factory() as session, session.begin():
        user = await add_user_if_absent(session, issuer=issuer, subject=subject)
        return user.id


async def _count(database: Database) -> int:
    async with database.session_factory() as session:
        result = await session.execute(text("SELECT count(*) FROM users"))
        return int(result.scalar_one())


async def _execute_failing(database: Database, statement: str) -> DBAPIError:
    with pytest.raises(DBAPIError) as caught:
        async with database.session_factory() as session, session.begin():
            await session.execute(text(statement))
    return caught.value


def _sqlstate(error: DBAPIError) -> object:
    return getattr(error.orig, "sqlstate", None)


def _constraint(error: DBAPIError) -> object:
    return getattr(getattr(error.orig, "diag", None), "constraint_name", None)


# --- migration: schema, ownership, upgrade and downgrade ----------------------------


def test_migration_creates_the_users_table(
    migrated: Config, migrator_url: SecretStr
) -> None:
    columns = _query(
        migrator_url,
        "SELECT column_name, data_type, character_maximum_length, is_nullable, "
        "column_default, collation_name FROM information_schema.columns "
        "WHERE table_schema = 'aiel' AND table_name = 'users' "
        "ORDER BY ordinal_position",
    )
    constraints = _query(
        migrator_url,
        "SELECT conname, contype, pg_get_constraintdef(oid) FROM pg_constraint "
        # PostgreSQL 18 also lists NOT NULL constraints (contype 'n'); nullability
        # is checked through the columns above.
        "WHERE conrelid = 'aiel.users'::regclass AND contype <> 'n' "
        "ORDER BY conname",
    )
    indexes = _query(
        migrator_url,
        "SELECT indexname FROM pg_indexes "
        "WHERE schemaname = 'aiel' AND tablename = 'users' ORDER BY 1",
    )
    owner = _query(
        migrator_url,
        "SELECT tableowner FROM pg_tables "
        "WHERE schemaname = 'aiel' AND tablename = 'users'",
    )

    assert _versions(migrator_url) == [USERS_REVISION]
    assert columns == [
        ("id", "uuid", None, "NO", "gen_random_uuid()", None),
        ("issuer", "character varying", 262, "NO", None, "C"),
        ("subject", "character varying", 255, "NO", None, "C"),
        ("created_at", "timestamp with time zone", None, "NO", "now()", None),
    ]
    assert constraints == [
        ("ck_users_issuer_not_empty", "c", "CHECK (((issuer)::text <> ''::text))"),
        ("ck_users_subject_not_empty", "c", "CHECK (((subject)::text <> ''::text))"),
        ("pk_users", "p", "PRIMARY KEY (id)"),
        ("uq_users_issuer_subject", "u", "UNIQUE (issuer, subject)"),
    ]
    assert indexes == [("pk_users",), ("uq_users_issuer_subject",)]
    assert owner == [("aiel_migrator",)]
    command.check(migrated)  # the model and the migrated schema match


def test_downgrade_removes_the_table_and_upgrade_restores_it(
    migrated: Config, migrator_url: SecretStr, admin_url: SecretStr
) -> None:
    command.downgrade(migrated, BASELINE_REVISION)
    after_downgrade = _schema_objects(admin_url)
    versions_after_downgrade = _versions(migrator_url)
    command.upgrade(migrated, "head")

    assert after_downgrade == [
        ("aiel_migrations", "alembic_version"),
        ("aiel_migrations", "alembic_version_pkc"),
    ]
    assert versions_after_downgrade == [BASELINE_REVISION]
    assert ("aiel", "users") in _schema_objects(admin_url)
    assert _versions(migrator_url) == [USERS_REVISION]
    command.check(migrated)


# --- privileges of the runtime role ---------------------------------------------------

TABLE_PRIVILEGES = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES")


def test_runtime_may_only_read_and_insert_users(
    migrated: Config, migrator_url: SecretStr
) -> None:
    columns = ", ".join(
        f"has_table_privilege('aiel_app', 'aiel.users', '{privilege}')"
        for privilege in TABLE_PRIVILEGES
    )
    row = _query(migrator_url, f"SELECT {columns}")[0]

    assert dict(zip(TABLE_PRIVILEGES, row, strict=True)) == {
        "SELECT": True,
        "INSERT": True,
        "UPDATE": False,
        "DELETE": False,
        "TRUNCATE": False,
        "REFERENCES": False,
    }


@pytest.mark.parametrize(
    "statement",
    [
        pytest.param("UPDATE users SET subject = 'x'", id="update"),
        pytest.param("DELETE FROM users", id="delete"),
        pytest.param("TRUNCATE users", id="truncate"),
        pytest.param("ALTER TABLE users ADD COLUMN email text", id="alter-table"),
        pytest.param(
            "ALTER TABLE users DROP CONSTRAINT uq_users_issuer_subject",
            id="drop-constraint",
        ),
        pytest.param("CREATE INDEX ix_denied ON users (subject)", id="create-index"),
        pytest.param("DROP TABLE users", id="drop-table"),
    ],
)
@pytest.mark.asyncio
async def test_runtime_cannot_modify_users_or_their_schema(
    runtime: Database, statement: str
) -> None:
    await _add(runtime, SYNTHETIC_ISSUER, SUBJECT)

    error = await _execute_failing(runtime, statement)

    assert _sqlstate(error) == INSUFFICIENT_PRIVILEGE
    assert await _count(runtime) == 1


# --- persistence and retrieval through the data access functions ----------------------


@pytest.mark.asyncio
async def test_added_user_is_persisted_and_found(runtime: Database) -> None:
    async with runtime.session_factory() as session, session.begin():
        added = await add_user_if_absent(
            session, issuer=SYNTHETIC_ISSUER, subject=SUBJECT
        )

    async with runtime.session_factory() as session:
        found = await find_user(session, issuer=SYNTHETIC_ISSUER, subject=SUBJECT)

    assert found is not None
    assert (found.id, found.issuer, found.subject, found.created_at) == (
        added.id,
        SYNTHETIC_ISSUER,
        SUBJECT,
        added.created_at,
    )
    assert isinstance(found.id, uuid.UUID)
    assert found.id.version == 4
    assert isinstance(found.created_at, datetime)
    assert found.created_at.tzinfo is not None


@pytest.mark.asyncio
async def test_unknown_identity_is_not_found(runtime: Database) -> None:
    await _add(runtime, SYNTHETIC_ISSUER, SUBJECT)

    async with runtime.session_factory() as session:
        missing = [
            await find_user(session, issuer=SYNTHETIC_ISSUER, subject="auth0|other"),
            await find_user(session, issuer=OTHER_ISSUER, subject=SUBJECT),
        ]

    assert missing == [None, None]


@pytest.mark.asyncio
async def test_adding_an_existing_identity_returns_the_same_user(
    runtime: Database,
) -> None:
    first = await _add(runtime, SYNTHETIC_ISSUER, SUBJECT)
    second = await _add(runtime, SYNTHETIC_ISSUER, SUBJECT)

    assert second == first
    assert await _count(runtime) == 1


@pytest.mark.asyncio
async def test_identical_subjects_under_different_issuers_are_different_users(
    runtime: Database,
) -> None:
    first = await _add(runtime, SYNTHETIC_ISSUER, SUBJECT)
    second = await _add(runtime, OTHER_ISSUER, SUBJECT)

    async with runtime.session_factory() as session:
        found = await find_user(session, issuer=OTHER_ISSUER, subject=SUBJECT)

    assert first != second
    assert found is not None
    assert found.id == second
    assert await _count(runtime) == 2


@pytest.mark.asyncio
async def test_identities_are_compared_exactly(runtime: Database) -> None:
    identifiers = {
        await _add(runtime, SYNTHETIC_ISSUER, subject)
        for subject in ("auth0|abc", "auth0|ABC", "auth0|abc ", "Auth0|abc")
    }

    assert len(identifiers) == 4


@pytest.mark.asyncio
async def test_each_user_gets_a_new_internal_identifier(runtime: Database) -> None:
    identifiers = {
        await _add(runtime, SYNTHETIC_ISSUER, f"auth0|synthetic-{index}")
        for index in range(20)
    }

    assert len(identifiers) == 20


# --- database constraints -------------------------------------------------------------


@pytest.mark.asyncio
async def test_external_identity_is_unique_in_the_database(runtime: Database) -> None:
    await _add(runtime, SYNTHETIC_ISSUER, SUBJECT)

    error = await _execute_failing(
        runtime,
        "INSERT INTO users (issuer, subject) "  # noqa: S608
        f"VALUES ('{SYNTHETIC_ISSUER}', '{SUBJECT}')",
    )

    assert _sqlstate(error) == UNIQUE_VIOLATION
    assert _constraint(error) == "uq_users_issuer_subject"


@pytest.mark.asyncio
async def test_internal_identifier_is_unique_in_the_database(
    runtime: Database,
) -> None:
    identifier = await _add(runtime, SYNTHETIC_ISSUER, SUBJECT)

    error = await _execute_failing(
        runtime,
        "INSERT INTO users (id, issuer, subject) "  # noqa: S608
        f"VALUES ('{identifier}', '{SYNTHETIC_ISSUER}', 'auth0|other')",
    )

    assert _sqlstate(error) == UNIQUE_VIOLATION
    assert _constraint(error) == "pk_users"


@pytest.mark.parametrize(
    ("values", "sqlstate"),
    [
        pytest.param("(NULL, 'auth0|x')", NOT_NULL_VIOLATION, id="issuer-null"),
        pytest.param(
            f"('{SYNTHETIC_ISSUER}', NULL)", NOT_NULL_VIOLATION, id="sub-null"
        ),
        pytest.param("('', 'auth0|x')", CHECK_VIOLATION, id="issuer-empty"),
        pytest.param(
            f"('{SYNTHETIC_ISSUER}', '')", CHECK_VIOLATION, id="subject-empty"
        ),
        pytest.param(f"('{'i' * 263}', 'auth0|x')", STRING_TOO_LONG, id="issuer-long"),
        pytest.param(
            f"('{SYNTHETIC_ISSUER}', '{'s' * 256}')", STRING_TOO_LONG, id="subject-long"
        ),
    ],
)
@pytest.mark.asyncio
async def test_external_identity_is_required_and_bounded(
    runtime: Database, values: str, sqlstate: str
) -> None:
    error = await _execute_failing(
        runtime,
        f"INSERT INTO users (issuer, subject) VALUES {values}",  # noqa: S608
    )

    assert _sqlstate(error) == sqlstate
    assert await _count(runtime) == 0


@pytest.mark.parametrize("column", ["id", "created_at"])
@pytest.mark.asyncio
async def test_generated_columns_cannot_be_null(runtime: Database, column: str) -> None:
    error = await _execute_failing(
        runtime,
        f"INSERT INTO users ({column}, issuer, subject) "  # noqa: S608
        f"VALUES (NULL, '{SYNTHETIC_ISSUER}', '{SUBJECT}')",
    )

    assert _sqlstate(error) == NOT_NULL_VIOLATION


@pytest.mark.asyncio
async def test_longest_valid_identity_is_accepted(runtime: Database) -> None:
    issuer = "https://" + ".".join(["a" * 63, "b" * 63, "c" * 63, "d" * 61]) + "/"

    identifier = await _add(runtime, issuer, "s" * 255)

    async with runtime.session_factory() as session:
        found = await find_user(session, issuer=issuer, subject="s" * 255)
    assert found is not None
    assert found.id == identifier


# --- transactions are owned by the caller ---------------------------------------------


class _AbortUnitOfWorkError(Exception):
    pass


async def _add_then_fail(database: Database) -> None:
    async with database.session_factory() as session, session.begin():
        await add_user_if_absent(session, issuer=SYNTHETIC_ISSUER, subject=SUBJECT)
        raise _AbortUnitOfWorkError


@pytest.mark.asyncio
async def test_failed_unit_of_work_is_rolled_back(runtime: Database) -> None:
    with pytest.raises(_AbortUnitOfWorkError):
        await _add_then_fail(runtime)

    assert await _count(runtime) == 0


@pytest.mark.asyncio
async def test_data_access_does_not_commit(runtime: Database) -> None:
    async with runtime.session_factory() as session:
        added = await add_user_if_absent(
            session, issuer=SYNTHETIC_ISSUER, subject=SUBJECT
        )
        visible_inside = await find_user(
            session, issuer=SYNTHETIC_ISSUER, subject=SUBJECT
        )
        # Closing the session without committing discards the insert.

    assert visible_inside is not None
    assert visible_inside.id == added.id
    assert await _count(runtime) == 0


# --- concurrent inserts of the same identity ------------------------------------------


async def _add_in_new_transaction(database: Database) -> uuid.UUID:
    return await _add(database, SYNTHETIC_ISSUER, SUBJECT)


async def _blocked_add(
    database: Database, first: AsyncSession
) -> tuple[uuid.UUID, asyncio.Task[uuid.UUID]]:
    """Insert in ``first`` without committing, then start a competing insert."""
    user = await add_user_if_absent(first, issuer=SYNTHETIC_ISSUER, subject=SUBJECT)
    competing = asyncio.create_task(_add_in_new_transaction(database))
    await asyncio.sleep(0.5)
    # The competing insert waits for the first transaction's outcome.
    assert not competing.done()
    return user.id, competing


@pytest.mark.asyncio
async def test_concurrent_insert_waits_and_returns_the_committed_user(
    runtime: Database,
) -> None:
    async with runtime.session_factory() as first:
        async with first.begin():
            first_id, competing = await _blocked_add(runtime, first)
        competing_id = await asyncio.wait_for(competing, timeout=10)

    assert competing_id == first_id
    assert await _count(runtime) == 1


@pytest.mark.asyncio
async def test_concurrent_insert_proceeds_when_the_first_rolls_back(
    runtime: Database,
) -> None:
    async with runtime.session_factory() as first:
        await first.begin()
        first_id, competing = await _blocked_add(runtime, first)
        await first.rollback()
        competing_id = await asyncio.wait_for(competing, timeout=10)

    async with runtime.session_factory() as session:
        found = await find_user(session, issuer=SYNTHETIC_ISSUER, subject=SUBJECT)

    assert competing_id != first_id
    assert found is not None
    assert found.id == competing_id
    assert await _count(runtime) == 1
