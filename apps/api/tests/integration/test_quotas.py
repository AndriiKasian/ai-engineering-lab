"""Quotas and the security audit on a real PostgreSQL (Block 2.6).

Quota consumption and audit records run as the runtime role ``aiel_app`` on the
migrated database of the disposable instance; schema, privilege and stored-data
checks run as the migration role, which owns the tables. The demo issuance
endpoint runs in the real application (``create_app``) with low limits.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from alembic import command
from alembic.config import Config
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.config import Settings
from app.infrastructure.database import Database, create_database
from app.infrastructure.database.migrations import create_migration_engine
from app.infrastructure.telemetry import (
    SecurityEvent,
    SubjectKind,
    record_security_event,
)
from app.main_api import create_app
from app.modules.identity import (
    DemoPrincipal,
    DemoQuotaPolicy,
    PrivatePrincipal,
    PrivateQuotaPolicy,
    QuotaExceededError,
    QuotaLimit,
    VerifiedIdentity,
    consume_demo_quota,
    consume_private_quota,
    record_quota_rejection,
)
from app.modules.identity.provisioning import provision_private_principal
from tests.support.identity import (
    AUTH_SETTINGS,
    SYNTHETIC_CLIENT_ID,
    SYNTHETIC_ISSUER,
    KeySetServer,
    key_set,
    public_jwk,
    serving,
)

CREATE = "/api/v1/auth/demo-sessions"
INSUFFICIENT_PRIVILEGE = "42501"
KEY_SET = key_set(public_jwk("key-1"))
HOUR = timedelta(hours=1)
USER_A = PrivatePrincipal(user_id=uuid.uuid4())
USER_B = PrivatePrincipal(user_id=uuid.uuid4())
FAR = datetime(2099, 1, 1, tzinfo=UTC)
SESSION_A = DemoPrincipal(session_id=uuid.uuid4(), expires_at=FAR)
SESSION_B = DemoPrincipal(session_id=uuid.uuid4(), expires_at=FAR)


def _query(url: SecretStr, sql: str, **parameters: object) -> list[tuple[Any, ...]]:
    engine = create_migration_engine(url)
    try:
        with engine.connect() as connection:
            return [tuple(row) for row in connection.execute(text(sql), parameters)]
    finally:
        engine.dispose()


def _execute_as_owner(url: SecretStr, sql: str) -> None:
    engine = create_migration_engine(url)
    try:
        with engine.begin() as connection:
            connection.execute(text(sql))
    finally:
        engine.dispose()


@asynccontextmanager
async def _runtime(app_url: SecretStr) -> AsyncIterator[Database]:
    database = create_database(app_url)
    try:
        yield database
    finally:
        await database.dispose()


async def _private(
    database: Database,
    principal: PrivatePrincipal,
    policy: PrivateQuotaPolicy,
    amount: int = 1,
) -> bool:
    """One admission in its own transaction; on rejection, account for it."""
    async with database.session_factory() as session:
        try:
            async with session.begin():
                await consume_private_quota(session, principal, policy, amount)
        except QuotaExceededError as exceeded:
            async with session.begin():
                await record_quota_rejection(session, exceeded)
            return False
        return True


async def _demo(
    database: Database, principal: DemoPrincipal, policy: DemoQuotaPolicy
) -> bool:
    async with database.session_factory() as session:
        try:
            async with session.begin():
                await consume_demo_quota(session, principal, policy)
        except QuotaExceededError as exceeded:
            async with session.begin():
                await record_quota_rejection(session, exceeded)
            return False
        return True


def _counters(url: SecretStr) -> list[tuple[Any, ...]]:
    return _query(
        url,
        "SELECT scope, subject, action, window_seconds, used, rejected "
        "FROM aiel.quota_counters ORDER BY scope, subject, window_seconds",
    )


def _audit(url: SecretStr) -> list[tuple[Any, ...]]:
    return _query(
        url,
        "SELECT event_type, reason_code, subject_kind, subject_id "
        "FROM aiel.security_audit_events ORDER BY occurred_at, event_type",
    )


def _private_policy(limit: int, window: timedelta = HOUR) -> PrivateQuotaPolicy:
    return PrivateQuotaPolicy(per_user=(QuotaLimit("llm_request", limit, window),))


# --- schema and privileges ------------------------------------------------------------


def test_tables_owner_constraints_and_runtime_privileges(
    migrated: Config, migrator_url: SecretStr
) -> None:
    def grants(table: str) -> list[tuple[Any, ...]]:
        return _query(
            migrator_url,
            "SELECT privilege_type FROM information_schema.role_table_grants "
            "WHERE grantee = 'aiel_app' AND table_schema = 'aiel' "
            "AND table_name = :table ORDER BY 1",
            table=table,
        )

    owners = _query(
        migrator_url,
        "SELECT tablename, tableowner FROM pg_tables WHERE schemaname = 'aiel' "
        "AND tablename IN ('quota_counters', 'security_audit_events') ORDER BY 1",
    )
    constraints = _query(
        migrator_url,
        "SELECT conrelid::regclass::text, conname FROM pg_constraint "
        "WHERE conrelid IN ('aiel.quota_counters'::regclass, "
        "'aiel.security_audit_events'::regclass) AND contype <> 'n' ORDER BY 1, 2",
    )

    assert owners == [
        ("quota_counters", "aiel_migrator"),
        ("security_audit_events", "aiel_migrator"),
    ]
    assert grants("quota_counters") == [("INSERT",), ("SELECT",), ("UPDATE",)]
    assert grants("security_audit_events") == [("INSERT",)]
    assert [name for _, name in constraints] == [
        "ck_quota_counters_action_format",
        "ck_quota_counters_rejected_not_negative",
        "ck_quota_counters_scope_known",
        "ck_quota_counters_shared_subject",
        "ck_quota_counters_used_not_negative",
        "ck_quota_counters_window_seconds_range",
        "pk_quota_counters",
        "ck_security_audit_events_event_type_format",
        "ck_security_audit_events_reason_code_format",
        "ck_security_audit_events_subject_id_matches_kind",
        "ck_security_audit_events_subject_kind_known",
        "pk_security_audit_events",
    ]
    command.check(migrated)


@pytest.mark.parametrize(
    "statement",
    [
        "SELECT * FROM security_audit_events",
        "UPDATE security_audit_events SET reason_code = 'x'",
        "DELETE FROM security_audit_events",
        "TRUNCATE security_audit_events",
        "DELETE FROM quota_counters",
        "TRUNCATE quota_counters",
    ],
    ids=[
        "audit-select",
        "audit-update",
        "audit-delete",
        "audit-truncate",
        "counters-delete",
        "counters-truncate",
    ],
)
@pytest.mark.asyncio
async def test_runtime_cannot_read_or_remove_restricted_rows(
    migrated: Config, app_url: SecretStr, statement: str
) -> None:
    async with _runtime(app_url) as database:
        with pytest.raises(DBAPIError) as caught:
            async with database.session_factory() as session, session.begin():
                await session.execute(text(statement))

    assert getattr(caught.value.orig, "sqlstate", None) == INSUFFICIENT_PRIVILEGE


@pytest.mark.asyncio
async def test_runtime_records_audit_events_with_insert_only_access(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    subject = uuid.uuid4()
    async with (
        _runtime(app_url) as database,
        database.session_factory() as session,
        session.begin(),
    ):
        await record_security_event(
            session,
            SecurityEvent(
                "user.provisioned",
                "just_in_time",
                SubjectKind.PRIVATE_USER,
                subject,
            ),
        )

    assert _audit(migrator_url) == [
        ("user.provisioned", "just_in_time", "private_user", subject)
    ]


_INSERT_AUDIT = (
    "INSERT INTO aiel.security_audit_events "
    "(event_type, reason_code, subject_kind, subject_id) VALUES "
)


@pytest.mark.parametrize(
    "values",
    [
        _INSERT_AUDIT + "('Quota exceeded', 'x', 'anonymous', NULL)",
        _INSERT_AUDIT + "('quota.exceeded', 'x', 'anonymous', gen_random_uuid())",
        _INSERT_AUDIT + "('quota.exceeded', 'x', 'private_user', NULL)",
        _INSERT_AUDIT + "('quota.exceeded', 'x', 'operator', NULL)",
    ],
    ids=["free-text-code", "anonymous-with-id", "user-without-id", "unknown-kind"],
)
def test_audit_constraints_reject_unstructured_records(
    migrated: Config, migrator_url: SecretStr, values: str
) -> None:
    with pytest.raises(DBAPIError):
        _execute_as_owner(migrator_url, values)


# --- atomic consumption ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_exact_limit_is_admitted_and_the_next_unit_rejected(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    policy = _private_policy(3)
    async with _runtime(app_url) as database:
        results = [await _private(database, USER_A, policy) for _ in range(4)]
        partial = await _private(database, USER_B, policy, amount=3)

    assert results == [True, True, True, False]
    assert partial is True  # an amount equal to the limit fits a new counter
    assert _counters(migrator_url) == sorted(
        [
            ("private_user", USER_A.user_id, "llm_request", 3600, 3, 1),
            ("private_user", USER_B.user_id, "llm_request", 3600, 3, 0),
        ],
        key=lambda row: str(row[1]),
    )


@pytest.mark.asyncio
async def test_initial_insert_cannot_exceed_the_limit(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _runtime(app_url) as database:
        admitted = await _private(database, USER_A, _private_policy(3), amount=4)

    assert admitted is False
    # Only the rejection was counted; nothing was consumed.
    assert _counters(migrator_url) == [
        ("private_user", USER_A.user_id, "llm_request", 3600, 0, 1)
    ]


@pytest.mark.asyncio
async def test_concurrent_consumption_never_exceeds_the_limit(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    policy = _private_policy(10)
    async with _runtime(app_url) as database:
        results = await asyncio.gather(
            *(_private(database, USER_A, policy) for _ in range(40))
        )

    assert results.count(True) == 10
    assert results.count(False) == 30
    assert _counters(migrator_url) == [
        ("private_user", USER_A.user_id, "llm_request", 3600, 10, 30)
    ]
    # Exactly one audit record for the counter window, despite 30 rejections.
    assert _audit(migrator_url) == [
        ("quota.exceeded", "private_user.llm_request", "private_user", USER_A.user_id)
    ]


@pytest.mark.asyncio
async def test_exceeded_limit_rolls_back_every_other_limit(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    policy = DemoQuotaPolicy(
        per_session=(QuotaLimit("llm_request", 5, HOUR),),
        demo_wide=(QuotaLimit("llm_request", 1, HOUR),),
    )
    async with _runtime(app_url) as database:
        first = await _demo(database, SESSION_A, policy)
        second = await _demo(database, SESSION_B, policy)

    assert (first, second) == (True, False)
    rows = {(row[0], row[1]): row[4:] for row in _counters(migrator_url)}
    assert rows[("demo_global", uuid.UUID(int=0))] == (1, 1)
    assert rows[("demo_session", SESSION_A.session_id)] == (1, 0)
    # Session B's own counter was consumed first and rolled back.
    assert (("demo_session", SESSION_B.session_id)) not in rows


@pytest.mark.asyncio
async def test_scopes_are_isolated_and_the_demo_budget_is_shared(
    migrated: Config, app_url: SecretStr
) -> None:
    private = _private_policy(1)
    demo = DemoQuotaPolicy(
        per_session=(QuotaLimit("llm_request", 1, HOUR),),
        demo_wide=(QuotaLimit("llm_request", 3, HOUR),),
    )
    async with _runtime(app_url) as database:
        user_a = [await _private(database, USER_A, private) for _ in range(2)]
        user_b = await _private(database, USER_B, private)
        session_a = [await _demo(database, SESSION_A, demo) for _ in range(2)]
        session_b = await _demo(database, SESSION_B, demo)
        others = [
            await _demo(
                database,
                DemoPrincipal(session_id=uuid.uuid4(), expires_at=FAR),
                demo,
            )
            for _ in range(2)
        ]

    assert user_a == [True, False]
    assert user_b is True  # one user's exhaustion does not affect another
    assert session_a == [True, False]
    assert session_b is True  # nor does one session's exhaustion
    # The demo-wide budget (3) is shared: the third new session is refused, and
    # private consumption of the same action never counted against it.
    assert others == [True, False]


@pytest.mark.asyncio
async def test_quota_state_survives_a_restart(
    migrated: Config, app_url: SecretStr
) -> None:
    policy = _private_policy(2)
    async with _runtime(app_url) as database:
        before = [await _private(database, USER_A, policy) for _ in range(2)]
    async with _runtime(app_url) as restarted:
        after = await _private(restarted, USER_A, policy)

    assert before == [True, True]
    assert after is False


@pytest.mark.asyncio
async def test_new_window_resets_consumption(
    migrated: Config, app_url: SecretStr
) -> None:
    policy = _private_policy(1, timedelta(seconds=2))
    async with _runtime(app_url) as database:
        assert await _private(database, USER_A, policy)
        async with database.session_factory() as session:
            with pytest.raises(QuotaExceededError) as raised:
                async with session.begin():
                    await consume_private_quota(session, USER_A, policy)
        assert 1 <= raised.value.retry_after <= 2
        await asyncio.sleep(raised.value.retry_after + 0.2)
        assert await _private(database, USER_A, policy)


@pytest.mark.asyncio
async def test_rejection_keeps_its_window_after_a_rollover(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    policy = _private_policy(1, timedelta(seconds=2))
    async with _runtime(app_url) as database:
        assert await _private(database, USER_A, policy)
        async with database.session_factory() as session:
            with pytest.raises(QuotaExceededError) as raised:
                async with session.begin():
                    await consume_private_quota(session, USER_A, policy)
            await asyncio.sleep(raised.value.retry_after + 0.2)  # a new window
            async with session.begin():
                await record_quota_rejection(session, raised.value)

    windows = _query(
        migrator_url,
        "SELECT used, rejected FROM aiel.quota_counters ORDER BY window_start",
    )
    assert windows == [(1, 1)]  # the original window, no new one


@pytest.mark.asyncio
async def test_concurrent_rejections_are_audited_once(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    policy = _private_policy(1)
    async with _runtime(app_url) as database:
        assert await _private(database, USER_A, policy)
        async with database.session_factory() as session:
            with pytest.raises(QuotaExceededError) as raised:
                async with session.begin():
                    await consume_private_quota(session, USER_A, policy)

        async def reject() -> None:
            async with database.session_factory() as other, other.begin():
                await record_quota_rejection(other, raised.value)

        await asyncio.gather(*(reject() for _ in range(20)))

    assert _counters(migrator_url)[0][4:] == (1, 20)
    assert len(_audit(migrator_url)) == 1


# --- demo session issuance through the API --------------------------------------------


@asynccontextmanager
async def _api(
    database_url: SecretStr, *, per_hour: int, per_day: int
) -> AsyncIterator[httpx.AsyncClient]:
    settings = Settings(
        environment="test",
        database_url=database_url,
        demo_issuance_limit_per_hour=per_hour,
        demo_issuance_limit_per_day=per_day,
        **AUTH_SETTINGS,
    )
    server = KeySetServer(serving(KEY_SET))
    application = create_app(settings, key_set_transport=server.transport())
    async with application.router.lifespan_context(application):
        transport = httpx.ASGITransport(app=application, raise_app_exceptions=False)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            yield client


@pytest.mark.asyncio
async def test_concurrent_issuance_stops_at_the_shared_limit(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _api(app_url, per_hour=3, per_day=200) as client:
        responses = await asyncio.gather(
            *(
                # Varying caller data does not create separate counters.
                client.post(
                    CREATE,
                    headers={
                        "X-Forwarded-For": f"198.51.100.{index}",
                        "X-Demo-Client": str(uuid.uuid4()),
                    },
                )
                for index in range(10)
            )
        )

    statuses = sorted(response.status_code for response in responses)
    assert statuses == [201] * 3 + [429] * 7
    for response in responses:
        assert response.headers["Cache-Control"] == "no-store"
        if response.status_code == 429:
            assert 1 <= int(response.headers["Retry-After"]) <= 3600
            assert "token" not in response.json()
    tokens = [r.json()["token"] for r in responses if r.status_code == 201]
    assert _query(migrator_url, "SELECT count(*) FROM aiel.demo_sessions") == [(3,)]
    assert _counters(migrator_url) == [
        ("demo_issuance", uuid.UUID(int=0), "issue_demo_session", 3600, 3, 7),
        ("demo_issuance", uuid.UUID(int=0), "issue_demo_session", 86400, 3, 0),
    ]
    audit = _audit(migrator_url)
    issued = [row for row in audit if row[0] == "demo_session.issued"]
    session_ids = {
        row[0] for row in _query(migrator_url, "SELECT id FROM aiel.demo_sessions")
    }
    assert {row[3] for row in issued} == session_ids
    assert {row[1:3] for row in issued} == {("anonymous_request", "demo_session")}
    assert [row for row in audit if row[0] == "quota.exceeded"] == [
        ("quota.exceeded", "demo_issuance.issue_demo_session", "anonymous", None)
    ]
    whole = _query(
        migrator_url,
        "SELECT string_agg(row_to_json(e)::text, ' ') "
        "FROM aiel.security_audit_events e",
    )[0][0]
    assert not any(token in whole for token in tokens)
    assert "198.51.100" not in whole


@pytest.mark.asyncio
async def test_daily_limit_rejects_and_rolls_back_the_hourly_consumption(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _api(app_url, per_hour=5, per_day=2) as client:
        statuses = [(await client.post(CREATE)).status_code for _ in range(3)]

    assert statuses == [201, 201, 429]
    assert [row[3:] for row in _counters(migrator_url)] == [
        (3600, 2, 0),
        (86400, 2, 1),
    ]


@pytest.mark.asyncio
async def test_issuance_limits_survive_a_restart(
    migrated: Config, app_url: SecretStr
) -> None:
    async with _api(app_url, per_hour=1, per_day=200) as client:
        first = await client.post(CREATE)
    async with _api(app_url, per_hour=1, per_day=200) as restarted:
        second = await restarted.post(CREATE)

    assert (first.status_code, second.status_code) == (201, 429)


@pytest.mark.asyncio
async def test_failed_issuance_audit_fails_closed(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    _execute_as_owner(
        migrator_url, "REVOKE INSERT ON aiel.security_audit_events FROM aiel_app"
    )
    async with _api(app_url, per_hour=3, per_day=200) as client:
        response = await client.post(CREATE)

    assert response.status_code == 500
    assert response.text == "Internal Server Error"
    assert _query(migrator_url, "SELECT count(*) FROM aiel.demo_sessions") == [(0,)]
    assert _counters(migrator_url) == []  # the quota consumption rolled back too


@pytest.mark.asyncio
async def test_unavailable_database_issues_nothing(migrated: Config) -> None:
    unreachable = SecretStr("postgresql+psycopg://aiel_app:synthetic@127.0.0.1:1/aiel")
    async with _api(unreachable, per_hour=3, per_day=200) as client:
        response = await client.post(CREATE)

    assert response.status_code == 500
    assert "token" not in response.text


# --- provisioning audit ---------------------------------------------------------------


def _identity(subject: str) -> VerifiedIdentity:
    now = datetime.now(UTC)
    return VerifiedIdentity(
        issuer=SYNTHETIC_ISSUER,
        subject=subject,
        client_id=SYNTHETIC_CLIENT_ID,
        token_id="synthetic-token-id",  # noqa: S106 (a token ID, not a secret)
        issued_at=now,
        expires_at=now,
    )


@pytest.mark.asyncio
async def test_provisioning_is_audited_once_per_new_user(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    subject = "auth0|synthetic-audit-user"
    async with _runtime(app_url) as database:

        async def provision() -> PrivatePrincipal:
            async with database.session_factory() as session:
                return await provision_private_principal(session, _identity(subject))

        principals = await asyncio.gather(*(provision() for _ in range(10)))
        again = await provision()

    assert len(set(principals)) == 1
    assert again == principals[0]
    audit = _audit(migrator_url)
    assert audit == [
        ("user.provisioned", "just_in_time", "private_user", principals[0].user_id)
    ]
    whole = _query(
        migrator_url,
        "SELECT row_to_json(e)::text FROM aiel.security_audit_events e",
    )[0][0]
    assert subject not in whole
    assert SYNTHETIC_ISSUER not in whole


@pytest.mark.asyncio
async def test_failed_provisioning_audit_creates_no_user(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    _execute_as_owner(
        migrator_url, "REVOKE INSERT ON aiel.security_audit_events FROM aiel_app"
    )
    async with _runtime(app_url) as database:
        with pytest.raises(DBAPIError) as caught:
            async with database.session_factory() as session:
                await provision_private_principal(
                    session, _identity("auth0|synthetic-unaudited")
                )

    assert getattr(caught.value.orig, "sqlstate", None) == INSUFFICIENT_PRIVILEGE
    assert _query(migrator_url, "SELECT count(*) FROM aiel.users") == [(0,)]
