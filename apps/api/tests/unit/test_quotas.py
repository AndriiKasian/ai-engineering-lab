"""Quota policies and enforcement logic without a database (Block 2.6).

The data-access functions are replaced by doubles that record the counter keys
in order; the atomic upserts themselves, concurrency, persistence and
privileges are verified on a real PostgreSQL in
``tests/integration/test_quotas.py``.
"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from pydantic import ValidationError

import app.modules.identity.quotas as quotas_module
from app.config import Settings
from app.infrastructure.telemetry import SecurityEvent, SubjectKind
from app.modules.identity import (
    DemoPrincipal,
    DemoQuotaPolicy,
    PrivatePrincipal,
    PrivateQuotaPolicy,
    QuotaExceededError,
    QuotaLimit,
    consume_demo_quota,
    consume_private_quota,
    record_quota_rejection,
)
from app.modules.identity.infrastructure import quota_counters
from app.modules.identity.infrastructure.models import (
    QUOTA_SCOPES,
    QUOTA_SHARED_SCOPES,
    QUOTA_SHARED_SUBJECT,
)
from app.modules.identity.infrastructure.quota_counters import CounterKey
from app.modules.identity.quotas import (
    MAX_QUOTA_LIMIT,
    QuotaScope,
    consume_demo_issuance_quota,
)

USER_ID = uuid.UUID("0b6c8f9e-4a43-4c4e-9a0d-6f1e2d3c4b5a")
SESSION_ID = uuid.UUID("7a3e9b1c-2d4f-4a6b-8c0d-1e2f3a4b5c6d")
WINDOW_START = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
HOUR = timedelta(hours=1)
DAY = timedelta(days=1)
PRIVATE = PrivatePrincipal(user_id=USER_ID)
DEMO = DemoPrincipal(session_id=SESSION_ID, expires_at=WINDOW_START)


class _Counters:
    """Doubles of the counter data access; ``full`` keys reject consumption."""

    def __init__(self, *, full: set[tuple[str, int]] | None = None) -> None:
        self.full = full or set()
        self.consumed: list[tuple[CounterKey, int, int]] = []
        self.rejections: dict[CounterKey, int] = {}
        self.audited: list[SecurityEvent] = []

    async def current_window_start(self, session: object, window_seconds: int) -> Any:
        return WINDOW_START

    async def seconds_until_window_end(self, session: object, key: CounterKey) -> int:
        return 42

    async def try_consume(
        self, session: object, key: CounterKey, *, amount: int, limit: int
    ) -> bool:
        self.consumed.append((key, amount, limit))
        return (key.scope, key.window_seconds) not in self.full

    async def add_rejection(self, session: object, key: CounterKey) -> int:
        self.rejections[key] = self.rejections.get(key, 0) + 1
        return self.rejections[key]

    async def record_security_event(
        self, session: object, event: SecurityEvent
    ) -> None:
        self.audited.append(event)


@pytest.fixture
def counters(monkeypatch: pytest.MonkeyPatch) -> _Counters:
    doubles = _Counters()
    for name in (
        "current_window_start",
        "seconds_until_window_end",
        "try_consume",
        "add_rejection",
        "record_security_event",
    ):
        monkeypatch.setattr(quotas_module, name, getattr(doubles, name))
    return doubles


def _keys(counters: _Counters) -> list[tuple[str, uuid.UUID, str, int]]:
    return [
        (key.scope, key.subject, key.action, key.window_seconds)
        for key, _, _ in counters.consumed
    ]


# --- limits and policies --------------------------------------------------------------


def test_scopes_match_the_table_constraint() -> None:
    assert tuple(QuotaScope) == QUOTA_SCOPES
    assert QUOTA_SHARED_SCOPES == ("demo_global", "demo_issuance")
    assert uuid.UUID(int=0) == QUOTA_SHARED_SUBJECT


def test_valid_limit() -> None:
    limit = QuotaLimit("llm_request", 5, HOUR)

    assert limit.window_seconds == 3600


@pytest.mark.parametrize(
    "action", ["", "Upper", "1st", "with-dash", "dotted.name", "é", "a" * 49]
)
def test_invalid_actions_are_rejected(action: str) -> None:
    with pytest.raises(ValueError, match="action"):
        QuotaLimit(action, 1, HOUR)


@pytest.mark.parametrize("value", [0, -1, MAX_QUOTA_LIMIT + 1])
def test_limits_must_be_positive_and_bounded(value: int) -> None:
    with pytest.raises(ValueError, match="limit"):
        QuotaLimit("llm_request", value, HOUR)


@pytest.mark.parametrize("value", [True, 1.0, "1"])
def test_limits_must_be_integers(value: object) -> None:
    with pytest.raises(TypeError, match="limit"):
        QuotaLimit("llm_request", value, HOUR)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "window",
    [
        timedelta(0),
        timedelta(seconds=-1),
        timedelta(milliseconds=1500),
        timedelta(days=31, seconds=1),
    ],
)
def test_windows_must_be_whole_seconds_within_bounds(window: timedelta) -> None:
    with pytest.raises(ValueError, match="window"):
        QuotaLimit("llm_request", 1, window)


def test_maximum_limit_and_window_are_accepted() -> None:
    limit = QuotaLimit("llm_request", MAX_QUOTA_LIMIT, timedelta(days=31))

    assert limit.window_seconds == 31 * 24 * 3600


def test_policies_need_limits_without_duplicates() -> None:
    limit = QuotaLimit("llm_request", 1, HOUR)

    with pytest.raises(ValueError, match="at least one"):
        PrivateQuotaPolicy(per_user=())
    with pytest.raises(ValueError, match="at least one"):
        DemoQuotaPolicy(per_session=(limit,), demo_wide=())
    with pytest.raises(ValueError, match="at least one"):
        DemoQuotaPolicy(per_session=(), demo_wide=(limit,))
    with pytest.raises(ValueError, match="two limits"):
        PrivateQuotaPolicy(per_user=(limit, QuotaLimit("llm_request", 2, HOUR)))
    with pytest.raises(TypeError):
        PrivateQuotaPolicy(per_user=("llm_request",))  # type: ignore[arg-type]


# --- separation of private and demo quotas --------------------------------------------


@pytest.mark.asyncio
async def test_private_and_demo_quotas_accept_only_their_own_principal_and_policy(
    counters: _Counters,
) -> None:
    limit = QuotaLimit("llm_request", 1, HOUR)
    private = PrivateQuotaPolicy(per_user=(limit,))
    demo = DemoQuotaPolicy(per_session=(limit,), demo_wide=(limit,))

    with pytest.raises(TypeError):
        await consume_private_quota(None, DEMO, private)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        await consume_demo_quota(None, PRIVATE, demo)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        await consume_private_quota(None, PRIVATE, demo)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        await consume_demo_quota(None, DEMO, private)  # type: ignore[arg-type]
    assert counters.consumed == []


@pytest.mark.asyncio
async def test_private_quota_counts_only_the_user(counters: _Counters) -> None:
    policy = PrivateQuotaPolicy(per_user=(QuotaLimit("llm_request", 5, HOUR),))

    await consume_private_quota(None, PRIVATE, policy, amount=2)  # type: ignore[arg-type]

    assert _keys(counters) == [("private_user", USER_ID, "llm_request", 3600)]
    assert counters.consumed[0][1:] == (2, 5)


@pytest.mark.asyncio
async def test_demo_quota_counts_the_session_and_the_shared_demo_budget(
    counters: _Counters,
) -> None:
    policy = DemoQuotaPolicy(
        per_session=(
            QuotaLimit("llm_request", 3, DAY),
            QuotaLimit("llm_request", 1, HOUR),
        ),
        demo_wide=(QuotaLimit("llm_request", 100, HOUR),),
    )

    await consume_demo_quota(None, DEMO, policy)  # type: ignore[arg-type]

    # Fixed order: scope, then subject, action and window length.
    assert _keys(counters) == [
        ("demo_session", SESSION_ID, "llm_request", 3600),
        ("demo_session", SESSION_ID, "llm_request", 86400),
        ("demo_global", QUOTA_SHARED_SUBJECT, "llm_request", 3600),
    ]


@pytest.mark.asyncio
async def test_issuance_is_shared_and_anonymous(counters: _Counters) -> None:
    limits = (
        QuotaLimit("issue_demo_session", 200, DAY),
        QuotaLimit("issue_demo_session", 30, HOUR),
    )

    await consume_demo_issuance_quota(None, limits)  # type: ignore[arg-type]

    assert _keys(counters) == [
        ("demo_issuance", QUOTA_SHARED_SUBJECT, "issue_demo_session", 3600),
        ("demo_issuance", QUOTA_SHARED_SUBJECT, "issue_demo_session", 86400),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("amount", [0, -1, True, MAX_QUOTA_LIMIT + 1])
async def test_invalid_amounts_are_rejected_before_any_database_access(
    counters: _Counters, amount: int
) -> None:
    policy = PrivateQuotaPolicy(per_user=(QuotaLimit("llm_request", 5, HOUR),))

    with pytest.raises((ValueError, TypeError), match="amount"):
        await consume_private_quota(None, PRIVATE, policy, amount=amount)  # type: ignore[arg-type]
    assert counters.consumed == []


# --- exceeded limits and rejection accounting -----------------------------------------


@pytest.mark.asyncio
async def test_first_exceeded_limit_stops_the_admission(counters: _Counters) -> None:
    counters.full = {("demo_session", 3600)}
    policy = DemoQuotaPolicy(
        per_session=(QuotaLimit("llm_request", 1, HOUR),),
        demo_wide=(QuotaLimit("llm_request", 100, HOUR),),
    )

    with pytest.raises(QuotaExceededError) as raised:
        await consume_demo_quota(None, DEMO, policy)  # type: ignore[arg-type]

    assert raised.value.retry_after == 42
    assert raised.value.scope is QuotaScope.DEMO_SESSION
    assert raised.value.action == "llm_request"
    assert len(counters.consumed) == 1  # demo_global was not touched
    assert str(raised.value) == "Quota exceeded"


@pytest.mark.asyncio
async def test_only_the_first_rejection_of_a_counter_window_is_audited(
    counters: _Counters,
) -> None:
    counters.full = {("demo_global", 3600)}
    policy = DemoQuotaPolicy(
        per_session=(QuotaLimit("llm_request", 10, HOUR),),
        demo_wide=(QuotaLimit("llm_request", 100, HOUR),),
    )
    with pytest.raises(QuotaExceededError) as raised:
        await consume_demo_quota(None, DEMO, policy)  # type: ignore[arg-type]

    for _ in range(3):
        await record_quota_rejection(None, raised.value)  # type: ignore[arg-type]

    (key,) = counters.rejections
    assert (key.scope, key.window_start, counters.rejections[key]) == (
        "demo_global",
        WINDOW_START,
        3,
    )
    assert counters.audited == [
        SecurityEvent(
            event_type="quota.exceeded",
            reason_code="demo_global.llm_request",
            subject_kind=SubjectKind.DEMO_SESSION,
            subject_id=SESSION_ID,
        )
    ]


@pytest.mark.asyncio
async def test_rejected_issuance_is_audited_anonymously(counters: _Counters) -> None:
    counters.full = {("demo_issuance", 3600)}
    with pytest.raises(QuotaExceededError) as raised:
        await consume_demo_issuance_quota(
            None,  # type: ignore[arg-type]
            (QuotaLimit("issue_demo_session", 30, HOUR),),
        )

    await record_quota_rejection(None, raised.value)  # type: ignore[arg-type]

    assert counters.audited == [
        SecurityEvent(
            event_type="quota.exceeded",
            reason_code="demo_issuance.issue_demo_session",
            subject_kind=SubjectKind.ANONYMOUS,
        )
    ]


def test_initial_insert_is_guarded_by_the_limit() -> None:
    sql = quota_counters._TRY_CONSUME.text

    assert "WHERE :amount <= :limit" in sql
    assert "WHERE quota_counters.used + EXCLUDED.used <= :limit" in sql
    assert "RETURNING used" in sql


# --- settings -----------------------------------------------------------------------


def test_issuance_limit_settings() -> None:
    settings = Settings(
        demo_issuance_limit_per_hour=1, demo_issuance_limit_per_day=100_000
    )

    assert settings.demo_issuance_limit_per_hour == 1
    assert settings.demo_issuance_limit_per_day == 100_000


def test_issuance_limit_settings_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AIEL_DEMO_ISSUANCE_LIMIT_PER_HOUR", "5")
    monkeypatch.setenv("AIEL_DEMO_ISSUANCE_LIMIT_PER_DAY", "50")

    settings = Settings()

    assert (
        settings.demo_issuance_limit_per_hour,
        settings.demo_issuance_limit_per_day,
    ) == (5, 50)


@pytest.mark.parametrize(
    ("value", "error_type"),
    [
        (0, "demo_issuance_limit_range"),
        (-3, "demo_issuance_limit_range"),
        (100_001, "demo_issuance_limit_range"),
        ("many", "int_parsing"),
        (1.5, "int_from_float"),
    ],
)
@pytest.mark.parametrize(
    "field", ["demo_issuance_limit_per_hour", "demo_issuance_limit_per_day"]
)
def test_invalid_issuance_limits_are_rejected_without_their_value(
    field: str, value: object, error_type: str
) -> None:
    with pytest.raises(ValidationError) as raised:
        Settings(**{field: value})  # type: ignore[arg-type]

    errors = raised.value.errors()
    assert [error["loc"] for error in errors] == [(field,)]
    assert errors[0]["type"] == error_type
    assert errors[0]["input"] == "[hidden]"
    assert "many" not in str(raised.value)
