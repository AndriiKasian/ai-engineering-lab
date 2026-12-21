"""LLM admission, budget ledger, attempts, settlement and recovery (Block 3.6).

Runs as the runtime role ``aiel_app`` on the migrated database of the disposable
instance; schema, privilege and stored-data checks run as the migration role.
Providers are scripted adapters or the real OpenAI SDK against an
``httpx2.MockTransport``: no request leaves the process. The registry is a test
copy with the models enabled; the shipped registry keeps every model disabled.
"""

import asyncio
import dataclasses
import json
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx2
import pytest
from alembic import command
from alembic.config import Config
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.config import Settings
from app.infrastructure.database import Database, create_database
from app.infrastructure.database.migrations import create_migration_engine
from app.infrastructure.llm import (
    MODEL_REGISTRY,
    ROUTING_POLICY_TABLE,
    AttemptFinished,
    AttemptOutcome,
    AutomaticSelection,
    ExecutionEvidence,
    ExecutionGrant,
    GatewayEvent,
    GatewayRefusalError,
    LLMGateway,
    LLMRequest,
    ManualSelection,
    ModelEntry,
    ModelRouter,
    OpenAIAdapter,
    OutcomeStatus,
    Provider,
    ProviderAccepted,
    ProviderErrorCode,
    RoutingPolicy,
    RoutingReason,
    SelectionMode,
    TextDelta,
    TokenUsage,
    UsageBasis,
    UsageFlag,
    UsageObserved,
    create_openai_client,
)
from app.modules.conversations import (
    AdmissionRefusedError,
    AdmittedAttempt,
    AttemptNotClaimableError,
    ChatExecutor,
    ExecutionFinished,
    ExecutionPolicy,
)
from app.modules.identity import (
    BudgetExceededError,
    BudgetLimits,
    DemoPrincipal,
    PrivatePrincipal,
    QuotaExceededError,
    SettlementBasis,
    SettlementResult,
    release_reservation,
    remaining_budget,
    settle_reservation,
)
from tests.support.llm import SECRET_CONTENT, enabled, enabled_registry, request

INSUFFICIENT_PRIVILEGE = "42501"
LUNA = "openai:gpt-6-luna"
HAIKU = "anthropic:claude-haiku-5-5"
SOL = "openai:gpt-6.2-sol"
API_KEY = "placeholder-" + "0" * 24  # synthetic, not a credential
LARGE = BudgetLimits(
    project_global=1_000_000_000,
    private_user=1_000_000_000,
    demo_global=1_000_000_000,
    demo_session=1_000_000_000,
)
TINY = BudgetLimits(project_global=1, private_user=1, demo_global=1, demo_session=1)


def usage(input_tokens: int = 100, output: int = 20, **fields: Any) -> TokenUsage:
    values: dict[str, Any] = {
        "input_tokens": input_tokens,
        "cached_input_tokens": 0,
        "cache_write_tokens": 0,
        "cache_write_extended_tokens": 0,
        "output_tokens": output,
        "reasoning_tokens": 0,
    }
    values.update(fields)
    return TokenUsage(**values)


def finished(
    token_usage: TokenUsage | None = None,
    *,
    basis: UsageBasis = UsageBasis.PROVIDER_REPORTED,
    status: OutcomeStatus = OutcomeStatus.COMPLETED,
    execution: ExecutionEvidence = ExecutionEvidence.POSSIBLY_EXECUTED,
    error_code: ProviderErrorCode | None = None,
) -> AttemptFinished:
    return AttemptFinished(
        AttemptOutcome(
            status=status,
            execution=execution,
            usage_basis=basis,
            usage=usage()
            if token_usage is None and basis is not UsageBasis.MISSING
            else token_usage,
            error_code=error_code,
            text=f"answer {SECRET_CONTENT}",
            provider_request_id="req_test",
        )
    )


class Scripted:
    """A provider adapter that yields a fixed script; a float sleeps."""

    def __init__(self, *scripts: list[Any], provider: Provider = Provider.OPENAI):
        self._scripts = list(scripts)
        self._provider = provider
        self.calls = 0

    @property
    def provider(self) -> Provider:
        return self._provider

    async def stream(
        self, grant: ExecutionGrant, entry: ModelEntry, req: LLMRequest
    ) -> AsyncIterator[GatewayEvent]:
        script = self._scripts[min(self.calls, len(self._scripts) - 1)]
        self.calls += 1
        for item in script:
            if isinstance(item, float):
                await asyncio.sleep(item)
            elif isinstance(item, BaseException):
                raise item
            else:
                yield item


def _query(url: SecretStr, sql: str, **parameters: object) -> list[tuple[Any, ...]]:
    engine = create_migration_engine(url)
    try:
        with engine.connect() as connection:
            return [tuple(row) for row in connection.execute(text(sql), parameters)]
    finally:
        engine.dispose()


def _execute_as_owner(url: SecretStr, sql: str, **parameters: object) -> None:
    engine = create_migration_engine(url)
    try:
        with engine.begin() as connection:
            connection.execute(text(sql), parameters)
    finally:
        engine.dispose()


@asynccontextmanager
async def _runtime(app_url: SecretStr) -> AsyncIterator[Database]:
    database = create_database(app_url)
    try:
        yield database
    finally:
        await database.dispose()


def _policy(budgets: BudgetLimits = LARGE, **settings: Any) -> ExecutionPolicy:
    policy = ExecutionPolicy.from_settings(Settings(**settings))
    return dataclasses.replace(policy, budgets=budgets)


def _executor(
    database: Database,
    adapter: Any,
    *,
    policy: ExecutionPolicy | None = None,
    gateway_registry: Any = None,
    also: tuple[Any, ...] = (),
) -> ChatExecutor:
    registry = enabled_registry()
    adapters = {a.provider: a for a in (*also, adapter)}
    gateway = LLMGateway(gateway_registry or registry, adapters)
    return ChatExecutor(
        database.session_factory, gateway, registry, policy or _policy()
    )


async def _admit(
    executor: ChatExecutor,
    principal: PrivatePrincipal | DemoPrincipal,
    model_key: str,
    req: LLMRequest,
    *,
    run_id: uuid.UUID,
) -> AdmittedAttempt:
    """Route a manual selection, then admit its decision (Block 3.7 path)."""
    decision = await executor.route(principal, ManualSelection(model_key), req)
    return await executor.admit(principal, decision, req, run_id=run_id)


async def _run(
    executor: ChatExecutor,
    principal: PrivatePrincipal | DemoPrincipal,
    attempt: AdmittedAttempt,
    req: LLMRequest | None = None,
) -> list[Any]:
    return [e async for e in executor.execute(principal, attempt, req or request())]


def _reservation(url: SecretStr, attempt_id: uuid.UUID) -> tuple[Any, ...]:
    rows = _query(
        url,
        "SELECT state, reserved_micro_usd, settled_micro_usd, basis, "
        "previous_settled_micro_usd FROM aiel.budget_reservations "
        "WHERE attempt_id = :id",
        id=attempt_id,
    )
    assert len(rows) == 1
    return rows[0]


def _windows(url: SecretStr) -> dict[str, tuple[int, int, int]]:
    rows = _query(
        url,
        "SELECT scope, scope_key, reserved_micro_usd, settled_micro_usd, "
        "overrun_micro_usd FROM aiel.budget_windows",
    )
    return {f"{r[0]}:{r[1]}": (r[2], r[3], r[4]) for r in rows}


def _attempts(url: SecretStr) -> list[tuple[Any, ...]]:
    return _query(
        url,
        "SELECT attempt_number, state, outcome, error_code FROM aiel.chat_attempts "
        "ORDER BY created_at, attempt_number",
    )


def _usage_records(url: SecretStr) -> list[dict[str, Any]]:
    rows = _query(
        url,
        "SELECT row_to_json(r)::text FROM aiel.llm_usage_records r "
        "ORDER BY recorded_at, attempt_number, source",
    )
    return [json.loads(row[0]) for row in rows]


def _private() -> PrivatePrincipal:
    return PrivatePrincipal(user_id=uuid.uuid4())


def _demo() -> DemoPrincipal:
    return DemoPrincipal(
        session_id=uuid.uuid4(), expires_at=datetime.now(UTC) + timedelta(hours=2)
    )


# --- schema and privileges ------------------------------------------------------


TABLES = (
    "budget_reservation_scopes",
    "budget_reservations",
    "budget_windows",
    "chat_attempts",
    "llm_usage_records",
)


def test_tables_owner_and_runtime_privileges(
    migrated: Config, migrator_url: SecretStr
) -> None:
    owners = _query(
        migrator_url,
        "SELECT tablename, tableowner FROM pg_tables WHERE schemaname = 'aiel' "
        "AND tablename = ANY(:tables) ORDER BY 1",
        tables=list(TABLES),
    )
    grants = {
        table: [
            row[0]
            for row in _query(
                migrator_url,
                "SELECT privilege_type FROM information_schema.role_table_grants "
                "WHERE grantee = 'aiel_app' AND table_schema = 'aiel' "
                "AND table_name = :table ORDER BY 1",
                table=table,
            )
        ]
        for table in TABLES
    }
    assert owners == [(table, "aiel_migrator") for table in TABLES]
    assert grants == {
        "budget_reservation_scopes": ["INSERT", "SELECT"],
        "budget_reservations": ["INSERT", "SELECT", "UPDATE"],
        "budget_windows": ["INSERT", "SELECT", "UPDATE"],
        # Block 3.7: INSERT and UPDATE are column-level (checked below).
        "chat_attempts": ["SELECT"],
        "llm_usage_records": [],
    }
    updatable = _query(
        migrator_url,
        "SELECT column_name FROM information_schema.column_privileges "
        "WHERE grantee = 'aiel_app' AND table_schema = 'aiel' "
        "AND table_name = 'chat_attempts' AND privilege_type = 'UPDATE' ORDER BY 1",
    )
    assert [row[0] for row in updatable] == [
        "claimed_at",
        "error_code",
        "finished_at",
        "outcome",
        "state",
    ]
    # Effective privileges: the runtime may insert every column the
    # application writes, but never the server-set creation timestamps.
    effective = _query(
        migrator_url,
        "SELECT c.table_name, c.column_name, "
        "has_column_privilege('aiel_app', 'aiel.' || c.table_name, c.column_name, "
        "'INSERT') FROM information_schema.columns c WHERE c.table_schema = 'aiel' "
        "AND c.table_name IN ('chat_attempts', 'llm_usage_records')",
    )
    not_insertable = sorted((t, c) for t, c, allowed in effective if not allowed)
    assert not_insertable == [
        ("chat_attempts", "claimed_at"),
        ("chat_attempts", "created_at"),
        ("chat_attempts", "error_code"),
        ("chat_attempts", "finished_at"),
        ("chat_attempts", "outcome"),
        ("llm_usage_records", "recorded_at"),
    ]
    command.check(migrated)


@pytest.mark.parametrize(
    "statement",
    [
        "DELETE FROM budget_windows",
        "DELETE FROM budget_reservations",
        "UPDATE budget_reservation_scopes SET scope = scope",
        "DELETE FROM budget_reservation_scopes",
        "DELETE FROM chat_attempts",
        "SELECT * FROM llm_usage_records",
        "UPDATE llm_usage_records SET outcome = 'x'",
        "DELETE FROM llm_usage_records",
        "TRUNCATE budget_windows",
    ],
)
@pytest.mark.asyncio
async def test_runtime_role_cannot_rewrite_the_ledger_or_read_usage(
    migrated: Config, app_url: SecretStr, statement: str
) -> None:
    async with _runtime(app_url) as database, database.session_factory() as session:
        with pytest.raises(DBAPIError) as caught:
            async with session.begin():
                await session.execute(text(statement))
    assert getattr(caught.value.orig, "sqlstate", None) == INSUFFICIENT_PRIVILEGE


# --- successful execution and settlement ----------------------------------------


@pytest.mark.asyncio
async def test_completed_run_settles_at_the_calculated_cost(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    principal = _private()
    adapter = Scripted([ProviderAccepted("resp_1"), TextDelta("hi"), finished()])
    async with _runtime(app_url) as database:
        executor = _executor(database, adapter)
        attempt = await _admit(
            executor, principal, LUNA, request(), run_id=uuid.uuid4()
        )
        state_before = _reservation(migrator_url, attempt.attempt_id)
        events = await _run(executor, principal, attempt)

    final = events[-1]
    assert isinstance(final, ExecutionFinished)
    assert [type(e) for e in events[:-1]] == [ProviderAccepted, TextDelta]
    assert final.cost.cost_basis.value == "provider_reported"
    charge = final.cost.charge_micro_usd
    # Luna standard: 100 input at 0.10 + 20 output at 0.50 = 20 micro-USD.
    assert charge == 20
    assert state_before == ("reserved", attempt.reserved_micro_usd, None, None, None)
    assert _reservation(migrator_url, attempt.attempt_id) == (
        "settled",
        attempt.reserved_micro_usd,
        charge,
        "provider_reported",
        None,
    )
    windows = _windows(migrator_url)
    assert set(windows.values()) == {(0, charge, 0)}
    assert len(windows) == 2  # project_global and private_user
    assert _attempts(migrator_url) == [(1, "finished", "completed", None)]
    records = _usage_records(migrator_url)
    assert len(records) == 1
    record = records[0]
    assert record["source"] == "finalization"
    assert record["model_key"] == LUNA
    assert record["registry_version"] == attempt.registry_version
    assert record["pricing_version"] == attempt.pricing_version
    assert (record["input_tokens"], record["output_tokens"]) == (100, 20)
    assert record["calculated_micro_usd"] == record["charge_micro_usd"] == charge
    assert record["reserved_micro_usd"] == attempt.reserved_micro_usd
    assert record["cost_basis"] == "provider_reported"
    assert record["provider_request_id"] == "req_test"
    assert SECRET_CONTENT not in json.dumps(records)


@pytest.mark.asyncio
async def test_settlement_transitions_are_idempotent(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    principal = _private()
    adapter = Scripted([finished()])
    async with _runtime(app_url) as database:
        executor = _executor(database, adapter)
        attempt = await _admit(
            executor, principal, LUNA, request(), run_id=uuid.uuid4()
        )
        await _run(executor, principal, attempt)
        windows = _windows(migrator_url)
        async with database.session_factory() as session, session.begin():
            again = await settle_reservation(
                session,
                attempt.reservation_id,
                amount_micro_usd=999,
                basis=SettlementBasis.PROVIDER_REPORTED,
            )
            estimated = await settle_reservation(
                session,
                attempt.reservation_id,
                amount_micro_usd=999,
                basis=SettlementBasis.ESTIMATED_UNCONFIRMED,
            )
            released = await release_reservation(session, attempt.reservation_id)
        # The settled attempt cannot be claimed or executed a second time.
        with pytest.raises(AttemptNotClaimableError):
            await _run(executor, principal, attempt)
    assert (again, estimated, released) == (SettlementResult.NO_CHANGE,) * 3
    assert _windows(migrator_url) == windows
    assert adapter.calls == 1
    assert len(_usage_records(migrator_url)) == 1


# --- concurrency ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_concurrent_admission_never_exceeds_the_budget(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _runtime(app_url) as database:
        probe = await _admit(
            _executor(database, Scripted([finished()])),
            _private(),
            LUNA,
            request(),
            run_id=uuid.uuid4(),
        )
    amount = probe.reserved_micro_usd
    # The probe holds one reservation; exactly four more fit.
    limits = dataclasses.replace(LARGE, project_global=5 * amount + amount - 1)
    async with _runtime(app_url) as database:
        executor = _executor(database, Scripted([finished()]), policy=_policy(limits))

        async def admit() -> BudgetExceededError | None:
            try:
                await _admit(executor, _private(), LUNA, request(), run_id=uuid.uuid4())
            except BudgetExceededError as exceeded:
                return exceeded
            return None

        results = await asyncio.gather(*(admit() for _ in range(20)))
    rejected = [r for r in results if r is not None]
    assert len(rejected) == 16
    assert {(r.scope.value, r.retry_after >= 1) for r in rejected} == {
        ("project_global", True)
    }
    project = _query(
        migrator_url,
        "SELECT reserved_micro_usd, rejected FROM aiel.budget_windows "
        "WHERE scope = 'project_global'",
    )
    assert project == [(5 * amount, 16)]
    # Rolled-back admissions leave no attempt and no reservation behind.
    assert len(_attempts(migrator_url)) == 5
    assert _query(migrator_url, "SELECT count(*) FROM aiel.budget_reservations") == [
        (5,)
    ]
    # One budget.exceeded audit record per scope window.
    assert _query(
        migrator_url,
        "SELECT event_type, reason_code, subject_kind FROM aiel.security_audit_events",
    ) == [("budget.exceeded", "budget.project_global", "private_user")]


@pytest.mark.asyncio
async def test_concurrent_claims_execute_an_attempt_once(
    migrated: Config, app_url: SecretStr
) -> None:
    principal = _private()
    adapter = Scripted([0.2, finished()])
    async with _runtime(app_url) as database:
        executor = _executor(database, adapter)
        attempt = await _admit(
            executor, principal, LUNA, request(), run_id=uuid.uuid4()
        )
        results = await asyncio.gather(
            _run(executor, principal, attempt),
            _run(executor, principal, attempt),
            return_exceptions=True,
        )
    assert sum(isinstance(r, AttemptNotClaimableError) for r in results) == 1
    assert sum(isinstance(r, list) for r in results) == 1
    assert adapter.calls == 1


# --- rollback, quota and isolation ---------------------------------------------


@pytest.mark.asyncio
async def test_rejected_admission_rolls_back_quota_attempt_and_other_scopes(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    user = _private()
    # project_global fits; private_user (reserved second) cannot.
    limits = dataclasses.replace(LARGE, private_user=1)
    async with _runtime(app_url) as database:
        executor = _executor(database, Scripted([finished()]), policy=_policy(limits))
        with pytest.raises(BudgetExceededError) as caught:
            await _admit(executor, user, LUNA, request(), run_id=uuid.uuid4())
    assert caught.value.scope.value == "private_user"
    assert _attempts(migrator_url) == []
    assert _query(migrator_url, "SELECT count(*) FROM aiel.budget_reservations") == [
        (0,)
    ]
    assert (
        _query(migrator_url, "SELECT used FROM aiel.quota_counters WHERE used > 0")
        == []
    )
    assert {k.split(":")[0]: v for k, v in _windows(migrator_url).items()} == {
        "private_user": (0, 0, 0),  # created only by the rejection count
    }


@pytest.mark.asyncio
async def test_run_quota_is_consumed_once_per_run_and_rolls_back_the_budget(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    user = _private()
    async with _runtime(app_url) as database:
        executor = _executor(
            database,
            Scripted([finished()]),
            policy=_policy(llm_private_runs_per_hour=1),
        )
        await _admit(executor, user, LUNA, request(), run_id=uuid.uuid4())
        with pytest.raises(QuotaExceededError):
            await _admit(executor, user, LUNA, request(), run_id=uuid.uuid4())
        # Another user is not affected by this user's quota.
        await _admit(executor, _private(), LUNA, request(), run_id=uuid.uuid4())
    assert len(_attempts(migrator_url)) == 2
    assert _query(migrator_url, "SELECT count(*) FROM aiel.budget_reservations") == [
        (2,)
    ]


@pytest.mark.asyncio
async def test_demo_budget_and_run_limits_are_per_session_and_anchored(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    first, second = _demo(), _demo()
    async with _runtime(app_url) as database:
        executor = _executor(
            database,
            Scripted([finished()], provider=Provider.ANTHROPIC),
            policy=_policy(llm_demo_runs_per_session=2),
        )
        for _ in range(2):
            await _admit(executor, first, HAIKU, request(), run_id=uuid.uuid4())
        with pytest.raises(QuotaExceededError):
            await _admit(executor, first, HAIKU, request(), run_id=uuid.uuid4())
        await _admit(executor, second, HAIKU, request(), run_id=uuid.uuid4())
        # Demo principals may not use private-only models.
        with pytest.raises(AdmissionRefusedError) as refused:
            await _admit(
                executor, second, "openai:gpt-6.2-sol", request(), run_id=uuid.uuid4()
            )
        async with database.session_factory() as session:
            remaining = await remaining_budget(session, first, LARGE)
    assert refused.value.code == "model_not_allowed"
    starts = _query(
        migrator_url,
        "SELECT subject, window_start FROM aiel.quota_counters "
        "WHERE scope = 'demo_session' AND window_seconds = 7200",
    )
    # The lifetime counters start at each session's creation, not an epoch window.
    assert dict(starts) == {
        first.session_id: first.expires_at - timedelta(hours=2),
        second.session_id: second.expires_at - timedelta(hours=2),
    }
    sessions = _query(
        migrator_url,
        "SELECT scope_key, window_start FROM aiel.budget_windows "
        "WHERE scope = 'demo_session'",
    )
    assert len(sessions) == 2
    assert {s.value for s in remaining} == {
        "project_global",
        "demo_global",
        "demo_session",
    }


@pytest.mark.asyncio
async def test_admission_enforces_model_policy_and_data_class(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _runtime(app_url) as database:
        real = ChatExecutor(
            database.session_factory,
            LLMGateway(MODEL_REGISTRY, {}),
            MODEL_REGISTRY,
            _policy(),
        )
        # Shipped catalog: Sonnet is not enabled; enabled models refuse private
        # data, because no provider is approved for it.
        with pytest.raises(AdmissionRefusedError) as disabled:
            await _admit(
                real,
                _private(),
                "anthropic:claude-sonnet-5-5",
                request(),
                run_id=uuid.uuid4(),
            )
        with pytest.raises(AdmissionRefusedError) as shipped_private:
            await _admit(real, _private(), LUNA, request(), run_id=uuid.uuid4())
        not_approved = enabled_registry(
            **{LUNA: enabled(MODEL_REGISTRY.get(LUNA), private_data=False)}
        )
        executor = ChatExecutor(
            database.session_factory,
            LLMGateway(not_approved, {}),
            not_approved,
            _policy(),
        )
        with pytest.raises(AdmissionRefusedError) as private:
            await _admit(executor, _private(), LUNA, request(), run_id=uuid.uuid4())
        with pytest.raises(AdmissionRefusedError) as unknown:
            await _admit(
                executor, _private(), "openai:other", request(), run_id=uuid.uuid4()
            )
        with pytest.raises(AdmissionRefusedError) as large:
            await _admit(
                _executor(database, Scripted([finished()])),
                _demo(),
                HAIKU,
                request("x" * 9_000),
                run_id=uuid.uuid4(),
            )
    assert disabled.value.code == "model_not_enabled"
    assert shipped_private.value.code == "provider_not_approved_for_data"
    assert private.value.code == "provider_not_approved_for_data"
    assert unknown.value.code == "model_not_allowed"
    assert large.value.code == "input_too_large"
    assert _attempts(migrator_url) == []


# --- failures, retries and evidence ---------------------------------------------


def _openai_executor(
    database: Database, handler: Any
) -> tuple[ChatExecutor, list[httpx2.Request]]:
    seen: list[httpx2.Request] = []

    def record(req: httpx2.Request) -> httpx2.Response:
        seen.append(req)
        result: httpx2.Response = handler(len(seen))
        return result

    client = create_openai_client(
        SecretStr(API_KEY),
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(record)),
    )
    return _executor(database, OpenAIAdapter(client)), seen


def _sse_completed() -> httpx2.Response:
    body = {
        "id": "resp_1",
        "object": "response",
        "status": "completed",
        "output": [],
        "usage": {
            "input_tokens": 100,
            "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0},
            "output_tokens": 20,
            "output_tokens_details": {"reasoning_tokens": 0},
            "total_tokens": 120,
        },
    }
    event = {"type": "response.completed", "sequence_number": 0, "response": body}
    return httpx2.Response(
        200,
        headers={"content-type": "text/event-stream", "x-request-id": "req_ok"},
        content=f"event: response.completed\ndata: {json.dumps(event)}\n\n".encode(),
    )


@pytest.mark.asyncio
async def test_connect_failures_are_retried_with_new_attempts_and_reservations(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    principal = _private()

    def handler(number: int) -> httpx2.Response:
        if number < 3:
            raise httpx2.ConnectError("refused")
        return _sse_completed()

    async with _runtime(app_url) as database:
        executor, seen = _openai_executor(database, handler)
        run_id = uuid.uuid4()
        attempt = await _admit(executor, principal, LUNA, request(), run_id=run_id)
        events = await _run(executor, principal, attempt)
    final = events[-1]
    assert isinstance(final, ExecutionFinished)
    assert final.attempts == 3
    assert final.outcome.status is OutcomeStatus.COMPLETED
    assert len(seen) == 3
    assert _attempts(migrator_url) == [
        (1, "finished", "failed", "provider_connection_failed"),
        (2, "finished", "failed", "provider_connection_failed"),
        (3, "finished", "completed", None),
    ]
    states = _query(
        migrator_url,
        "SELECT r.state, a.attempt_number FROM aiel.budget_reservations r "
        "JOIN aiel.chat_attempts a ON a.reservation_id = r.id ORDER BY 2",
    )
    assert states == [("released", 1), ("released", 2), ("settled", 3)]
    # One run, one quota unit; three usage records with distinct attempt numbers.
    assert _query(
        migrator_url,
        "SELECT used FROM aiel.quota_counters WHERE scope = 'private_user'",
    ) == [(1,), (1,)]
    records = _usage_records(migrator_url)
    assert [(r["attempt_number"], r["cost_basis"]) for r in records] == [
        (1, "not_executed"),
        (2, "not_executed"),
        (3, "provider_reported"),
    ]
    assert {r["run_id"] for r in records} == {str(run_id)}
    assert set(_windows(migrator_url).values()) == {(0, 20, 0)}


@pytest.mark.asyncio
async def test_retries_stop_after_three_attempts(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    principal = _private()

    def handler(number: int) -> httpx2.Response:
        raise httpx2.ConnectTimeout("timeout")

    async with _runtime(app_url) as database:
        executor, seen = _openai_executor(database, handler)
        attempt = await _admit(
            executor, principal, LUNA, request(), run_id=uuid.uuid4()
        )
        events = await _run(executor, principal, attempt)
    final = events[-1]
    assert isinstance(final, ExecutionFinished)
    assert final.attempts == 3
    assert final.outcome.error_code is ProviderErrorCode.CONNECTION_FAILED
    assert final.cost.charge_micro_usd == 0
    assert len(seen) == 3
    assert set(_windows(migrator_url).values()) == {(0, 0, 0)}


@pytest.mark.asyncio
async def test_possibly_executed_failures_are_not_retried_and_settle_estimated(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    principal = _private()

    def handler(number: int) -> httpx2.Response:
        return httpx2.Response(500, json={"error": {"message": "x"}})

    async with _runtime(app_url) as database:
        executor, seen = _openai_executor(database, handler)
        attempt = await _admit(
            executor, principal, LUNA, request(), run_id=uuid.uuid4()
        )
        events = await _run(executor, principal, attempt)
    final = events[-1]
    assert isinstance(final, ExecutionFinished)
    assert len(seen) == 1
    assert final.outcome.execution is ExecutionEvidence.POSSIBLY_EXECUTED
    assert _reservation(migrator_url, attempt.attempt_id)[:4] == (
        "settled_estimated",
        attempt.reserved_micro_usd,
        attempt.reserved_micro_usd,
        "estimated_unconfirmed",
    )


@pytest.mark.parametrize(
    ("script", "expected_charge"),
    [
        # Partial usage below the reservation: charged at the reservation.
        (
            [
                UsageObserved(usage(100, 5)),
                finished(
                    usage(100, 5),
                    basis=UsageBasis.PARTIAL,
                    status=OutcomeStatus.FAILED,
                    error_code=ProviderErrorCode.STREAM_INTERRUPTED,
                ),
            ],
            "reserved",
        ),
        # Missing usage after the request was sent.
        (
            [
                finished(
                    basis=UsageBasis.MISSING,
                    status=OutcomeStatus.FAILED,
                    error_code=ProviderErrorCode.TIMEOUT,
                )
            ],
            "reserved",
        ),
        # Contradictory: not_sent evidence with reported usage.
        (
            [
                finished(
                    usage(100, 5),
                    status=OutcomeStatus.FAILED,
                    execution=ExecutionEvidence.NOT_SENT,
                    error_code=ProviderErrorCode.CONNECTION_FAILED,
                )
            ],
            "reserved",
        ),
        # Pricing-uncertain final usage.
        (
            [finished(usage(100, 5, flags=frozenset({UsageFlag.UNKNOWN_FIELDS})))],
            "reserved",
        ),
    ],
    ids=["partial", "missing", "contradictory", "uncertain"],
)
@pytest.mark.asyncio
async def test_incomplete_or_uncertain_usage_settles_conservatively(
    migrated: Config,
    app_url: SecretStr,
    migrator_url: SecretStr,
    script: list[Any],
    expected_charge: str,
) -> None:
    principal = _private()
    adapter = Scripted(script)
    async with _runtime(app_url) as database:
        executor = _executor(database, adapter)
        attempt = await _admit(
            executor, principal, LUNA, request(), run_id=uuid.uuid4()
        )
        events = await _run(executor, principal, attempt)
    final = events[-1]
    assert isinstance(final, ExecutionFinished)
    assert adapter.calls == 1  # never retried, not even the contradictory case
    assert final.cost.cost_basis.value == "estimated_unconfirmed"
    assert _reservation(migrator_url, attempt.attempt_id)[:4] == (
        "settled_estimated",
        attempt.reserved_micro_usd,
        attempt.reserved_micro_usd,
        "estimated_unconfirmed",
    )
    assert expected_charge == "reserved"


@pytest.mark.asyncio
async def test_overrun_is_charged_in_full_and_blocks_further_admission(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    principal = _private()
    adapter = Scripted([finished(usage(5_000_000, 20))])  # far above the estimate
    async with _runtime(app_url) as database:
        probe = await _admit(
            _executor(database, adapter),
            _private(),
            LUNA,
            request(),
            run_id=uuid.uuid4(),
        )
        amount = probe.reserved_micro_usd
        limits = dataclasses.replace(LARGE, private_user=3 * amount)
        executor = _executor(database, adapter, policy=_policy(limits))
        attempt = await _admit(
            executor, principal, LUNA, request(), run_id=uuid.uuid4()
        )
        events = await _run(executor, principal, attempt)
        with pytest.raises(BudgetExceededError) as blocked:
            await _admit(executor, principal, LUNA, request(), run_id=uuid.uuid4())
    final = events[-1]
    assert isinstance(final, ExecutionFinished)
    charge = final.cost.charge_micro_usd
    assert charge > 3 * amount
    assert "cost_exceeded_reservation" in {f.value for f in final.cost.flags}
    assert blocked.value.scope.value == "private_user"
    user_window = _query(
        migrator_url,
        "SELECT reserved_micro_usd, settled_micro_usd, overrun_micro_usd "
        "FROM aiel.budget_windows WHERE scope = 'private_user' "
        "AND scope_key = :key",
        key=principal.user_id,
    )
    assert user_window == [(0, charge, charge - attempt.reserved_micro_usd)]


# --- cancellation, refusal, expiry and recovery -------------------------------


@pytest.mark.asyncio
async def test_cancellation_settles_as_possibly_executed_and_propagates(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    principal = _private()
    adapter = Scripted(
        [ProviderAccepted("r"), UsageObserved(usage(100, 1)), TextDelta("x"), 5.0]
    )
    async with _runtime(app_url) as database:
        executor = _executor(database, adapter)
        attempt = await _admit(
            executor, principal, LUNA, request(), run_id=uuid.uuid4()
        )

        async def consume() -> None:
            async for _ in executor.execute(principal, attempt, request()):
                pass

        task = asyncio.create_task(consume())
        await asyncio.sleep(0.3)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert _attempts(migrator_url) == [(1, "finished", "cancelled", None)]
    assert _reservation(migrator_url, attempt.attempt_id)[0] == "settled_estimated"
    (record,) = _usage_records(migrator_url)
    assert (record["usage_basis"], record["execution"]) == (
        "partial",
        "possibly_executed",
    )


@pytest.mark.asyncio
async def test_closing_the_event_stream_finalizes_the_attempt(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    principal = _private()
    adapter = Scripted([TextDelta("a"), TextDelta("b"), finished()])
    async with _runtime(app_url) as database:
        executor = _executor(database, adapter)
        attempt = await _admit(
            executor, principal, LUNA, request(), run_id=uuid.uuid4()
        )
        events = executor.execute(principal, attempt, request())
        assert isinstance(await anext(events), TextDelta)
        await events.aclose()
    assert _attempts(migrator_url) == [(1, "finished", "cancelled", None)]
    assert _reservation(migrator_url, attempt.attempt_id)[0] == "settled_estimated"


@pytest.mark.asyncio
async def test_a_refused_grant_after_the_claim_releases_the_reservation(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    principal = _private()
    adapter = Scripted([finished()])
    async with _runtime(app_url) as database:
        # The model is disabled at the gateway between admission and execution.
        executor = _executor(database, adapter, gateway_registry=MODEL_REGISTRY)
        attempt = await _admit(
            executor, principal, LUNA, request(), run_id=uuid.uuid4()
        )
        with pytest.raises(GatewayRefusalError):
            await _run(executor, principal, attempt)
    assert adapter.calls == 0
    assert _attempts(migrator_url) == [(1, "finished", "refused", None)]
    assert _reservation(migrator_url, attempt.attempt_id)[0] == "released"
    assert set(_windows(migrator_url).values()) == {(0, 0, 0)}


@pytest.mark.asyncio
async def test_expired_and_abandoned_attempts_are_recovered_once(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    principal = _private()
    adapter = Scripted([finished()])
    async with _runtime(app_url) as database:
        executor = _executor(database, adapter)
        unclaimed = await _admit(
            executor, principal, LUNA, request(), run_id=uuid.uuid4()
        )
        abandoned = await _admit(
            executor, principal, LUNA, request(), run_id=uuid.uuid4()
        )
        async with database.session_factory() as session, session.begin():
            await session.execute(
                text(
                    "UPDATE chat_attempts SET state = 'executing', "
                    "claimed_at = now() WHERE id = :id"
                ),
                {"id": abandoned.attempt_id},
            )
        # Move both attempts into the past (as the table owner).
        _execute_as_owner(
            migrator_url,
            "UPDATE aiel.chat_attempts SET created_at = now() - interval '1 hour', "
            "deadline_at = now() - interval '10 minutes'",
        )
        # The claim refuses an attempt past its deadline: no provider request.
        with pytest.raises(AttemptNotClaimableError):
            await _run(executor, principal, unclaimed)
        report = await executor.recover_stale()
        again = await executor.recover_stale()
    assert (report.released, report.recovered) == (1, 1)
    assert (again.released, again.recovered) == (0, 0)
    assert adapter.calls == 0
    assert _reservation(migrator_url, unclaimed.attempt_id)[0] == "released"
    assert _reservation(migrator_url, abandoned.attempt_id)[:4] == (
        "settled_estimated",
        abandoned.reserved_micro_usd,
        abandoned.reserved_micro_usd,
        "estimated_unconfirmed",
    )
    (record,) = _usage_records(migrator_url)
    assert (record["source"], record["charge_micro_usd"]) == (
        "recovery",
        abandoned.reserved_micro_usd,
    )
    assert set(_windows(migrator_url).values()) == {
        (0, abandoned.reserved_micro_usd, 0)
    }


@pytest.mark.asyncio
async def test_late_authoritative_usage_reconciles_a_recovered_attempt_once(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    principal = _private()
    async with _runtime(app_url) as database:
        executor = _executor(database, Scripted([finished()]))
        attempt = await _admit(
            executor, principal, LUNA, request(), run_id=uuid.uuid4()
        )
        async with database.session_factory() as session, session.begin():
            settled = await settle_reservation(
                session,
                attempt.reservation_id,
                amount_micro_usd=attempt.reserved_micro_usd,
                basis=SettlementBasis.ESTIMATED_UNCONFIRMED,
            )
        results = []
        for _ in range(2):
            async with database.session_factory() as session, session.begin():
                results.append(
                    await settle_reservation(
                        session,
                        attempt.reservation_id,
                        amount_micro_usd=20,
                        basis=SettlementBasis.PROVIDER_REPORTED,
                    )
                )
    assert settled is SettlementResult.SETTLED_ESTIMATED
    assert results == [SettlementResult.RECONCILED, SettlementResult.NO_CHANGE]
    assert _reservation(migrator_url, attempt.attempt_id) == (
        "settled",
        attempt.reserved_micro_usd,
        20,
        "provider_reported",
        attempt.reserved_micro_usd,
    )
    assert set(_windows(migrator_url).values()) == {(0, 20, 0)}


@pytest.mark.asyncio
async def test_grant_deadline_is_the_attempt_deadline(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    principal = _private()
    seen: list[ExecutionGrant] = []

    class Capturing(Scripted):
        async def stream(
            self, grant: ExecutionGrant, entry: ModelEntry, req: LLMRequest
        ) -> AsyncIterator[GatewayEvent]:
            seen.append(grant)
            async for event in super().stream(grant, entry, req):
                yield event

    async with _runtime(app_url) as database:
        executor = _executor(database, Capturing([finished()]))
        before = datetime.now(UTC)
        attempt = await _admit(
            executor, principal, LUNA, request(), run_id=uuid.uuid4()
        )
        await _run(executor, principal, attempt)
    (stored,) = _query(
        migrator_url,
        "SELECT deadline_at, claimed_at FROM aiel.chat_attempts WHERE id = :id",
        id=attempt.attempt_id,
    )
    (grant,) = seen
    assert grant.deadline_at == stored[0] == attempt.deadline_at
    assert grant.claimed_at == stored[1]
    assert grant.attempt_id == attempt.attempt_id
    assert grant.reservation_id == attempt.reservation_id
    # Private run deadline: 120 s from admission.
    assert (
        timedelta(seconds=119) < attempt.deadline_at - before < timedelta(seconds=121)
    )


@pytest.mark.asyncio
async def test_only_connection_failures_are_retried(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    # Established non-execution for another reason (the gateway's own deadline
    # before the adapter started): released, but never retried.
    principal = _private()
    adapter = Scripted(
        [
            finished(
                basis=UsageBasis.MISSING,
                status=OutcomeStatus.FAILED,
                execution=ExecutionEvidence.NOT_SENT,
                error_code=ProviderErrorCode.DEADLINE_EXCEEDED,
            )
        ]
    )
    async with _runtime(app_url) as database:
        executor = _executor(database, adapter)
        attempt = await _admit(
            executor, principal, LUNA, request(), run_id=uuid.uuid4()
        )
        events = await _run(executor, principal, attempt)
    final = events[-1]
    assert isinstance(final, ExecutionFinished)
    assert (final.attempts, adapter.calls) == (1, 1)
    assert final.cost.cost_basis.value == "not_executed"
    assert _attempts(migrator_url) == [(1, "finished", "failed", "deadline_exceeded")]
    assert _reservation(migrator_url, attempt.attempt_id)[0] == "released"


@pytest.mark.asyncio
async def test_max_attempts_one_disables_retries(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    principal = _private()

    def handler(number: int) -> httpx2.Response:
        raise httpx2.ConnectError("refused")

    seen: list[httpx2.Request] = []

    def record(req: httpx2.Request) -> httpx2.Response:
        seen.append(req)
        return handler(len(seen))

    async with _runtime(app_url) as database:
        client = create_openai_client(
            SecretStr(API_KEY),
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(record)),
        )
        registry = enabled_registry()
        executor = ChatExecutor(
            database.session_factory,
            LLMGateway(registry, {Provider.OPENAI: OpenAIAdapter(client)}),
            registry,
            _policy(),
            max_attempts=1,
        )
        attempt = await _admit(
            executor, principal, LUNA, request(), run_id=uuid.uuid4()
        )
        events = await _run(executor, principal, attempt)
    final = events[-1]
    assert isinstance(final, ExecutionFinished)
    assert (final.attempts, len(seen)) == (1, 1)
    assert _attempts(migrator_url) == [
        (1, "finished", "failed", "provider_connection_failed")
    ]


@pytest.mark.asyncio
async def test_finalization_recovery_and_reconciliation_charge_once(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    # A completed attempt finalized again (for example after an ambiguous
    # commit) changes nothing; a recovered attempt reconciled by two late
    # finalizers is charged once at the calculated cost; recovery repeated
    # changes nothing. Usage records may repeat sources, never charges.
    principal = _private()
    async with _runtime(app_url) as database:
        executor = _executor(database, Scripted([finished()]))
        done = await _admit(executor, principal, LUNA, request(), run_id=uuid.uuid4())
        events = await _run(executor, principal, done)
        final = events[-1]
        assert isinstance(final, ExecutionFinished)
        await executor._finalize_once(done, final.cost, "completed")

        stale = await _admit(executor, principal, LUNA, request(), run_id=uuid.uuid4())
        async with database.session_factory() as session, session.begin():
            await session.execute(
                text(
                    "UPDATE chat_attempts SET state = 'executing', "
                    "claimed_at = now() WHERE id = :id"
                ),
                {"id": stale.attempt_id},
            )
        _execute_as_owner(
            migrator_url,
            "UPDATE aiel.chat_attempts SET created_at = now() - interval '1 hour', "
            "deadline_at = now() - interval '10 minutes' WHERE id = :id",
            id=stale.attempt_id,
        )
        recovered = [await executor.recover_stale(), await executor.recover_stale()]
        late = dataclasses.replace(
            final.cost,
            attempt_id=stale.attempt_id,
            reservation_id=stale.reservation_id,
        )
        await asyncio.gather(
            executor._finalize_once(stale, late, "completed"),
            executor._finalize_once(stale, late, "completed"),
        )
    charge = final.cost.charge_micro_usd
    assert [r.recovered for r in recovered] == [1, 0]
    assert _reservation(migrator_url, done.attempt_id)[:3] == (
        "settled",
        done.reserved_micro_usd,
        charge,
    )
    assert _reservation(migrator_url, stale.attempt_id) == (
        "settled",
        stale.reserved_micro_usd,
        charge,
        "provider_reported",
        stale.reserved_micro_usd,
    )
    # Two attempts, each charged exactly once at the calculated cost.
    assert set(_windows(migrator_url).values()) == {(0, 2 * charge, 0)}
    sources = sorted(
        (r["attempt_id"] == str(stale.attempt_id), r["source"])
        for r in _usage_records(migrator_url)
    )
    assert sources == [
        (False, "finalization"),
        (True, "reconciliation"),
        (True, "recovery"),
    ]


# --- routed admission and decision persistence (Block 3.7, Task 3.7.2) ----------

_ROUTING_COLUMNS = (
    "routing_status",
    "routing_mode",
    "routing_requested_model_key",
    "routing_policy",
    "routing_reason",
    "routing_candidate_count",
    "routing_eligible_count",
    "routing_estimated_micro_usd",
    "routing_budget_snapshot_micro_usd",
    "routing_policy_version",
)
CHECK_VIOLATION = "23514"


def _attempt_routing(url: SecretStr) -> list[dict[str, Any]]:
    rows = _query(
        url,
        "SELECT row_to_json(r)::text FROM (SELECT attempt_number, model_key, "  # noqa: S608 - test-only SQL from constant column names
        "registry_version, " + ", ".join(_ROUTING_COLUMNS) + " FROM "
        "aiel.chat_attempts ORDER BY created_at, attempt_number) r",
    )
    return [json.loads(row[0]) for row in rows]


def _side_effects(url: SecretStr) -> tuple[int, int, int, int]:
    """Rows a refused admission must not leave behind."""
    (counts,) = _query(
        url,
        "SELECT (SELECT count(*) FROM aiel.chat_attempts), "
        "(SELECT count(*) FROM aiel.quota_counters), "
        "(SELECT count(*) FROM aiel.budget_reservations), "
        "(SELECT count(*) FROM aiel.budget_windows)",
    )
    return (int(counts[0]), int(counts[1]), int(counts[2]), int(counts[3]))


def _connect_failed() -> AttemptFinished:
    return finished(
        basis=UsageBasis.MISSING,
        status=OutcomeStatus.FAILED,
        execution=ExecutionEvidence.NOT_SENT,
        error_code=ProviderErrorCode.CONNECTION_FAILED,
    )


@pytest.mark.asyncio
async def test_routed_admission_records_the_decision_on_attempts_and_usage(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    principal = _demo()
    async with _runtime(app_url) as database:
        executor = _executor(database, Scripted([finished()]))
        decision = await executor.route(
            principal, AutomaticSelection(RoutingPolicy.COST_FIRST), request()
        )
        attempt = await executor.admit(
            principal, decision, request(), run_id=uuid.uuid4()
        )
        events = await _run(executor, principal, attempt)
    assert isinstance(events[-1], ExecutionFinished)
    assert decision.model_key == LUNA  # Luna and Haiku tie; catalog order
    expected = {
        "routing_status": "recorded",
        "routing_mode": "automatic",
        "routing_requested_model_key": None,
        "routing_policy": "rule.cost_first",
        "routing_reason": "cheapest_eligible",
        "routing_candidate_count": 4,
        "routing_eligible_count": 2,
        "routing_estimated_micro_usd": decision.estimated_worst_case_micro_usd,
        "routing_budget_snapshot_micro_usd": None,
        "routing_policy_version": ROUTING_POLICY_TABLE.version,
    }
    (row,) = _attempt_routing(migrator_url)
    assert {k: row[k] for k in _ROUTING_COLUMNS} == expected
    assert (row["model_key"], row["registry_version"]) == (
        LUNA,
        decision.registry_version,
    )
    (record,) = _usage_records(migrator_url)
    assert {k: record[k] for k in _ROUTING_COLUMNS} == expected
    # The reservation is recomputed by admission; here it equals the estimate.
    assert attempt.reserved_micro_usd == decision.estimated_worst_case_micro_usd


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"model_key": HAIKU}, "routing_decision_mismatch"),
        ({"estimated_worst_case_micro_usd": 1}, "routing_decision_mismatch"),
        ({"estimated_worst_case_micro_usd": 10**12}, "routing_decision_mismatch"),
        ({"reason": RoutingReason.BUDGET_FIT_CHEAPEST}, "routing_decision_mismatch"),
        ({"candidate_count": 1, "eligible_count": 1}, "routing_decision_mismatch"),
        ({"registry_version": "older"}, "routing_decision_stale"),
        ({"policy_version": "2026-12-01.1"}, "routing_decision_stale"),
        ({"mode": "automatic"}, "routing_decision_invalid"),
        ({"policy": "rule.cost_first"}, "routing_decision_invalid"),
        ({"candidate_count": True}, "routing_decision_invalid"),
        ({"requested_model_key": LUNA}, "routing_decision_invalid"),
        ({"budget_snapshot_micro_usd": 10**9}, "routing_decision_invalid"),
        ({"policy": RoutingPolicy.BALANCED}, "policy_not_allowed"),
        (
            {"mode": SelectionMode.MANUAL, "policy": None, "requested_model_key": SOL},
            "model_not_allowed",
        ),
        (
            {
                "mode": SelectionMode.MANUAL,
                "policy": None,
                "requested_model_key": HAIKU,
            },
            "routing_decision_mismatch",
        ),
    ],
)
@pytest.mark.asyncio
async def test_forged_stale_and_mismatched_decisions_are_refused_before_any_write(
    migrated: Config,
    app_url: SecretStr,
    migrator_url: SecretStr,
    change: dict[str, Any],
    expected: str,
) -> None:
    principal = _demo()
    async with _runtime(app_url) as database:
        executor = _executor(database, Scripted([finished()]))
        decision = await executor.route(
            principal, AutomaticSelection(RoutingPolicy.COST_FIRST), request()
        )
        forged = dataclasses.replace(decision, **change)
        with pytest.raises(AdmissionRefusedError) as refused:
            await executor.admit(principal, forged, request(), run_id=uuid.uuid4())
        with pytest.raises(AdmissionRefusedError) as not_a_decision:
            await executor.admit(
                principal,
                {"model_key": LUNA},  # type: ignore[arg-type]
                request(),
                run_id=uuid.uuid4(),
            )
    assert refused.value.code == expected
    assert not_a_decision.value.code == "routing_decision_invalid"
    assert _side_effects(migrator_url) == (0, 0, 0, 0)


@pytest.mark.asyncio
async def test_a_decision_is_bound_to_its_principal_kind_and_request(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _runtime(app_url) as database:
        executor = _executor(database, Scripted([finished()]))
        private_decision = await executor.route(
            _private(), AutomaticSelection(RoutingPolicy.BALANCED), request()
        )
        # A private decision (rule.balanced → Sol) replayed for a demo principal.
        with pytest.raises(AdmissionRefusedError) as other_kind:
            await executor.admit(
                _demo(), private_decision, request(), run_id=uuid.uuid4()
            )
        # The same decision for a different request: the estimate changes.
        with pytest.raises(AdmissionRefusedError) as other_request:
            await executor.admit(
                _private(),
                private_decision,
                request("x" * 4_000),
                run_id=uuid.uuid4(),
            )
    assert private_decision.model_key == SOL
    assert other_kind.value.code == "policy_not_allowed"
    assert other_request.value.code == "routing_decision_mismatch"
    assert _side_effects(migrator_url) == (0, 0, 0, 0)


@pytest.mark.asyncio
async def test_routing_refusals_consume_no_quota_and_write_nothing(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    principal = _demo()
    async with _runtime(app_url) as database:
        executor = _executor(database, Scripted([finished()]), policy=_policy(TINY))
        refusals = []
        for selection in (
            AutomaticSelection(RoutingPolicy.BALANCED),  # not allowed for demo
            AutomaticSelection(RoutingPolicy.BUDGET_AWARE),  # nothing fits
            ManualSelection(SOL),  # private-only
            ManualSelection("openai:unknown"),
        ):
            with pytest.raises(AdmissionRefusedError) as refused:
                await executor.route(principal, selection, request())
            refusals.append(refused.value.code)
    assert refusals == [
        "policy_not_allowed",
        "budget_insufficient",
        "model_not_allowed",
        "model_not_allowed",
    ]
    # The snapshot read wrote nothing: no quota unit, attempt, reservation or window.
    assert _side_effects(migrator_url) == (0, 0, 0, 0)


@pytest.mark.asyncio
async def test_a_stale_snapshot_is_refused_by_the_reservation_without_rerouting(
    migrated: Config,
    app_url: SecretStr,
    migrator_url: SecretStr,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    principal = _demo()
    calls: list[str] = []
    original = ModelRouter.route

    def counting(self: ModelRouter, routing: Any) -> Any:
        calls.append(type(routing.selection).__name__)
        return original(self, routing)

    monkeypatch.setattr(ModelRouter, "route", counting)
    async with _runtime(app_url) as database:
        probe = _executor(database, Scripted([finished()]))
        worst = (
            await probe.route(principal, ManualSelection(HAIKU), request())
        ).estimated_worst_case_micro_usd
        limits = dataclasses.replace(LARGE, demo_session=worst + worst // 2)
        # Both providers are configured, so admission reaches the reservation
        # (an unconfigured provider is refused before it, Block 3.8 H).
        executor = _executor(
            database,
            Scripted([finished()]),
            policy=_policy(limits),
            also=(Scripted([finished()], provider=Provider.ANTHROPIC),),
        )
        calls.clear()
        decision = await executor.route(
            principal, AutomaticSelection(RoutingPolicy.BUDGET_AWARE), request()
        )
        # Concurrent consumption after the snapshot: another run reserves first.
        await _admit(executor, principal, LUNA, request(), run_id=uuid.uuid4())
        calls.clear()
        with pytest.raises(BudgetExceededError):
            await executor.admit(principal, decision, request(), run_id=uuid.uuid4())
    assert decision.model_key == HAIKU
    assert decision.reason is RoutingReason.BUDGET_FIT_PREFERRED
    assert decision.budget_snapshot_micro_usd == worst + worst // 2
    # Admission replayed the decision once and routed nothing else afterwards.
    assert calls == ["AutomaticSelection"]
    rows = _attempt_routing(migrator_url)
    assert [(r["model_key"], r["routing_mode"]) for r in rows] == [(LUNA, "manual")]


@pytest.mark.asyncio
async def test_retries_reuse_the_routing_decision_and_recompute_the_reservation(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    principal = _demo()
    adapter = Scripted([_connect_failed()], [finished()])
    async with _runtime(app_url) as database:
        executor = _executor(database, adapter)
        decision = await executor.route(
            principal, AutomaticSelection(RoutingPolicy.COST_FIRST), request()
        )
        attempt = await executor.admit(
            principal, decision, request(), run_id=uuid.uuid4()
        )
        events = await _run(executor, principal, attempt)
    final = events[-1]
    assert isinstance(final, ExecutionFinished)
    assert (final.attempts, adapter.calls) == (2, 2)
    first, second = _attempt_routing(migrator_url)
    assert (first["attempt_number"], second["attempt_number"]) == (1, 2)
    assert {k: first[k] for k in _ROUTING_COLUMNS} == {
        k: second[k] for k in _ROUTING_COLUMNS
    }
    assert first["model_key"] == second["model_key"] == decision.model_key
    reservations = _query(
        migrator_url,
        "SELECT state, reserved_micro_usd FROM aiel.budget_reservations "
        "ORDER BY created_at",
    )
    assert [r[0] for r in reservations] == ["released", "settled"]
    records = _usage_records(migrator_url)
    assert len(records) == 2
    assert {r["routing_reason"] for r in records} == {"cheapest_eligible"}


@pytest.mark.asyncio
async def test_recovery_records_keep_the_routing_decision(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    principal = _private()
    async with _runtime(app_url) as database:
        executor = _executor(database, Scripted([finished()]))
        abandoned = await _admit(
            executor, principal, LUNA, request(), run_id=uuid.uuid4()
        )
        async with database.session_factory() as session, session.begin():
            await session.execute(
                text(
                    "UPDATE chat_attempts SET state = 'executing', "
                    "claimed_at = now() WHERE id = :id"
                ),
                {"id": abandoned.attempt_id},
            )
        _execute_as_owner(
            migrator_url,
            "UPDATE aiel.chat_attempts SET created_at = now() - interval '1 hour', "
            "deadline_at = now() - interval '10 minutes'",
        )
        report = await executor.recover_stale()
    assert report.recovered == 1
    (record,) = _usage_records(migrator_url)
    assert record["source"] == "recovery"
    assert (record["routing_status"], record["routing_mode"]) == ("recorded", "manual")
    assert record["routing_requested_model_key"] == LUNA


@pytest.mark.parametrize(
    "routing",
    [
        # New rows must carry routing metadata.
        "'unavailable', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL",
        # A manual decision naming a policy.
        "'recorded', 'manual', 'openai:gpt-6-luna', 'rule.cost_first', "
        "'manual_selection', 1, 1, 10, NULL, 'v'",
        # A manual decision for a different model than the attempt's.
        "'recorded', 'manual', 'anthropic:claude-haiku-5-5', NULL, "
        "'manual_selection', 1, 1, 10, NULL, 'v'",
        # budget.aware without its snapshot.
        "'recorded', 'automatic', NULL, 'budget.aware', 'budget_fit_cheapest', "
        "4, 2, 10, NULL, 'v'",
        # More eligible than candidate models.
        "'recorded', 'automatic', NULL, 'rule.cost_first', 'cheapest_eligible', "
        "1, 2, 10, NULL, 'v'",
    ],
)
def test_the_database_rejects_new_rows_without_complete_routing_metadata(
    migrated: Config, migrator_url: SecretStr, routing: str
) -> None:
    statement = (
        "INSERT INTO aiel.chat_attempts (id, run_id, attempt_number, "  # noqa: S608 - test-only SQL from constant parameter cases
        "principal_kind, principal_id, model_key, registry_version, "
        "pricing_version, reservation_id, reserved_micro_usd, "
        "estimated_input_tokens, max_output_tokens, state, deadline_at, "
        + ", ".join(_ROUTING_COLUMNS)
        + ") VALUES (gen_random_uuid(), gen_random_uuid(), 1, 'demo', "
        "gen_random_uuid(), 'openai:gpt-6-luna', 'r', 'p', gen_random_uuid(), 10, "
        f"1, 1, 'authorized', now() + interval '1 minute', {routing})"
    )
    with pytest.raises(DBAPIError) as caught:
        _execute_as_owner(migrator_url, statement)
    assert getattr(caught.value.orig, "sqlstate", None) == CHECK_VIOLATION


@pytest.mark.parametrize(
    "column",
    ["routing_reason", "routing_policy_version", "model_key", "reserved_micro_usd"],
)
@pytest.mark.asyncio
async def test_runtime_role_cannot_rewrite_attempt_attribution_or_routing(
    migrated: Config, app_url: SecretStr, column: str
) -> None:
    async with _runtime(app_url) as database, database.session_factory() as session:
        with pytest.raises(DBAPIError) as caught:
            async with session.begin():
                await session.execute(
                    text(f"UPDATE chat_attempts SET {column} = {column}")  # noqa: S608 - test-only, parametrized column names
                )
    assert getattr(caught.value.orig, "sqlstate", None) == INSUFFICIENT_PRIVILEGE


# Runtime inserts may not choose the creation timestamp (revision 8b2d5f0a3c71):
# the "new rows must carry routing metadata" constraint is judged by it.
_RUNTIME_ATTEMPT = (
    "INSERT INTO chat_attempts (id, run_id, attempt_number, principal_kind, "
    "principal_id, model_key, registry_version, pricing_version, reservation_id, "
    "reserved_micro_usd, estimated_input_tokens, max_output_tokens, state, "
    "deadline_at, routing_status{created_column}) VALUES (gen_random_uuid(), "
    "gen_random_uuid(), 1, 'demo', gen_random_uuid(), 'openai:gpt-6-luna', 'r', "
    "'p', gen_random_uuid(), 10, 1, 1, 'authorized', "
    "now() + interval '1 minute', 'unavailable'{created_value})"
)
_RUNTIME_USAGE = (
    "INSERT INTO llm_usage_records (id, source, attempt_id, run_id, "
    "attempt_number, reservation_id, principal_kind, model_key, "
    "registry_version, pricing_version, outcome, execution, usage_basis, "
    "usage_flags, unknown_usage_fields, estimated_input_tokens, "
    "max_output_tokens, reserved_micro_usd, charge_micro_usd, cost_basis, "
    "accounting_flags, routing_status{created_column}) VALUES "
    "(gen_random_uuid(), 'finalization', gen_random_uuid(), gen_random_uuid(), "
    "1, gen_random_uuid(), 'demo', 'openai:gpt-6-luna', 'r', 'p', 'completed', "
    "'possibly_executed', 'missing', '{{}}', '{{}}', 1, 1, 10, 10, "
    "'estimated_unconfirmed', '{{}}', 'unavailable'{created_value})"
)
_BACKDATED = (", created_at", ", now() - interval '1 year'")
_BACKDATED_USAGE = (", recorded_at", ", now() - interval '1 year'")


@pytest.mark.parametrize(
    ("template", "created", "expected"),
    [
        # Backdating an unrouted row is refused by privilege, before any check.
        (_RUNTIME_ATTEMPT, _BACKDATED, INSUFFICIENT_PRIVILEGE),
        (_RUNTIME_USAGE, _BACKDATED_USAGE, INSUFFICIENT_PRIVILEGE),
        # Without the timestamp the server sets it, and the constraint refuses.
        (_RUNTIME_ATTEMPT, ("", ""), CHECK_VIOLATION),
        (_RUNTIME_USAGE, ("", ""), CHECK_VIOLATION),
    ],
)
@pytest.mark.asyncio
async def test_runtime_role_cannot_insert_unrouted_rows_by_backdating(
    migrated: Config,
    app_url: SecretStr,
    migrator_url: SecretStr,
    template: str,
    created: tuple[str, str],
    expected: str,
) -> None:
    statement = template.format(created_column=created[0], created_value=created[1])
    async with _runtime(app_url) as database, database.session_factory() as session:
        with pytest.raises(DBAPIError) as caught:
            async with session.begin():
                await session.execute(text(statement))
    assert getattr(caught.value.orig, "sqlstate", None) == expected
    assert _side_effects(migrator_url)[0] == 0
    assert _usage_records(migrator_url) == []


@pytest.mark.parametrize(
    "column", ["outcome", "error_code", "claimed_at", "finished_at"]
)
@pytest.mark.asyncio
async def test_runtime_role_cannot_insert_lifecycle_results(
    migrated: Config, app_url: SecretStr, column: str
) -> None:
    # A new attempt starts as 'authorized'; only the conditional transitions
    # may set its results.
    value = "now()" if column.endswith("_at") else "'completed'"
    statement = _RUNTIME_ATTEMPT.format(
        created_column=f", {column}", created_value=f", {value}"
    ).replace("'unavailable'", "'recorded'")
    async with _runtime(app_url) as database, database.session_factory() as session:
        with pytest.raises(DBAPIError) as caught:
            async with session.begin():
                await session.execute(text(statement))
    assert getattr(caught.value.orig, "sqlstate", None) == INSUFFICIENT_PRIVILEGE
