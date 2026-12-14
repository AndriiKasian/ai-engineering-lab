"""The identity module's ``users`` table and its data access, without a database.

The schema in PostgreSQL, the privileges and concurrent inserts are verified in
``tests/integration/test_identity_users.py``.
"""

from collections.abc import Sequence
from typing import Any, cast

import pytest
from sqlalchemy import (
    CheckConstraint,
    PrimaryKeyConstraint,
    Table,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import ClauseElement

from app.config import Settings
from app.modules.identity.access_tokens import MAX_CLAIM_LENGTH
from app.modules.identity.infrastructure.models import (
    ISSUER_MAX_LENGTH,
    SUBJECT_MAX_LENGTH,
    User,
)
from app.modules.identity.infrastructure.users import add_user_if_absent, find_user
from tests.support.identity import SYNTHETIC_ISSUER

TABLE = cast("Table", User.__table__)
SUBJECT = "auth0|synthetic-user-1"


# --- table definition -------------------------------------------------------------


def test_users_has_only_the_required_columns() -> None:
    # No email, profile, role or permission columns (ADR-0008).
    assert list(TABLE.columns.keys()) == ["id", "issuer", "subject", "created_at"]
    assert all(not column.nullable for column in TABLE.columns)


def test_internal_identifier_is_a_database_generated_uuid() -> None:
    column: Any = TABLE.c.id

    assert column.primary_key
    assert isinstance(column.type, Uuid)
    assert column.server_default is not None
    assert "gen_random_uuid()" in str(column.server_default.arg)
    assert column.default is None


@pytest.mark.parametrize(
    ("name", "length"), [("issuer", ISSUER_MAX_LENGTH), ("subject", SUBJECT_MAX_LENGTH)]
)
def test_external_identity_columns_are_bounded_and_compared_exactly(
    name: str, length: int
) -> None:
    column_type: Any = TABLE.c[name].type

    assert column_type.length == length
    assert column_type.collation == "C"


def test_created_at_is_a_database_timestamp_with_time_zone() -> None:
    column: Any = TABLE.c.created_at

    assert column.type.timezone is True
    assert "now()" in str(column.server_default.arg)


def test_constraints_are_named_and_enforce_the_external_identity() -> None:
    constraints = {
        constraint.name: constraint
        for constraint in TABLE.constraints
        if not isinstance(constraint, CheckConstraint) or constraint.name
    }

    assert set(constraints) == {
        "pk_users",
        "uq_users_issuer_subject",
        "ck_users_issuer_not_empty",
        "ck_users_subject_not_empty",
    }
    assert isinstance(constraints["pk_users"], PrimaryKeyConstraint)
    unique = constraints["uq_users_issuer_subject"]
    assert isinstance(unique, UniqueConstraint)
    assert [column.name for column in unique.columns] == ["issuer", "subject"]
    # The unique constraint's index serves lookups; no further index is defined.
    assert TABLE.indexes == set()


def test_column_limits_match_the_validated_inputs() -> None:
    longest_host = ".".join(["a" * 63, "b" * 63, "c" * 63, "d" * 61])
    longest_issuer = f"https://{longest_host}/"

    assert Settings(auth_issuer=longest_issuer).auth_issuer == longest_issuer
    assert len(longest_issuer) == ISSUER_MAX_LENGTH
    assert SUBJECT_MAX_LENGTH == MAX_CLAIM_LENGTH


# --- data access: statements and transaction ownership ------------------------------


class _Result:
    def __init__(self, value: object) -> None:
        self._value = value

    def scalar_one_or_none(self) -> object:
        return self._value


class _RecordingSession:
    """Records statements; any transaction control fails the test."""

    def __init__(self, results: Sequence[object]) -> None:
        self._results = list(results)
        self.statements: list[ClauseElement] = []

    async def execute(self, statement: ClauseElement) -> _Result:
        self.statements.append(statement)
        return _Result(self._results.pop(0))

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"data access must not call session.{name}")


def _session(*results: object) -> tuple[AsyncSession, _RecordingSession]:
    recording = _RecordingSession(results)
    return recording, recording  # type: ignore[return-value]


def _sql(statement: ClauseElement) -> str:
    return str(statement.compile(dialect=postgresql.dialect()))  # type: ignore[no-untyped-call]


@pytest.mark.asyncio
async def test_find_user_selects_by_issuer_and_subject() -> None:
    user = User(issuer=SYNTHETIC_ISSUER, subject=SUBJECT)
    session, recording = _session(user)

    found = await find_user(session, issuer=SYNTHETIC_ISSUER, subject=SUBJECT)

    assert found is user
    (statement,) = recording.statements
    sql = _sql(statement)
    assert "FROM users" in sql
    assert "WHERE users.issuer = %(issuer_1)s" in sql
    assert "AND users.subject = %(subject_1)s" in sql


@pytest.mark.asyncio
async def test_add_user_if_absent_inserts_without_conflict_errors() -> None:
    user = User(issuer=SYNTHETIC_ISSUER, subject=SUBJECT)
    session, recording = _session(user)

    added, created = await add_user_if_absent(
        session, issuer=SYNTHETIC_ISSUER, subject=SUBJECT
    )

    assert added is user
    assert created is True
    (statement,) = recording.statements
    sql = _sql(statement)
    assert sql.startswith("INSERT INTO users (issuer, subject) VALUES")
    assert "ON CONFLICT (issuer, subject) DO NOTHING RETURNING users.id" in sql


@pytest.mark.asyncio
async def test_add_user_if_absent_returns_the_existing_user_after_a_conflict() -> None:
    existing = User(issuer=SYNTHETIC_ISSUER, subject=SUBJECT)
    session, recording = _session(None, existing)

    added, created = await add_user_if_absent(
        session, issuer=SYNTHETIC_ISSUER, subject=SUBJECT
    )

    assert added is existing
    assert created is False
    assert [_sql(statement).split()[0] for statement in recording.statements] == [
        "INSERT",
        "SELECT",
    ]


@pytest.mark.asyncio
async def test_add_user_if_absent_fails_without_naming_the_identity() -> None:
    session, _ = _session(None, None)

    with pytest.raises(RuntimeError) as raised:
        await add_user_if_absent(session, issuer=SYNTHETIC_ISSUER, subject=SUBJECT)

    assert SUBJECT not in str(raised.value)
    assert SYNTHETIC_ISSUER not in str(raised.value)
