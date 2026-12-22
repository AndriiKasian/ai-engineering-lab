"""Run admission, streaming and finalization on a real PostgreSQL (Block 3.8).

Task 3.8.2: ``ChatRunAdmission`` runs as the runtime role ``aiel_app`` with a
real ``ChatExecutor`` (scripted adapters; no request leaves the process); these
tests call the use case directly, and the database guarantees (locks,
uniqueness, rollback) are real.

Task 3.8.3 (the second half of this module): the real application, with its
lifespan, serves ``POST /conversations/{id}/runs`` to a hand-driven ASGI
connection, so disconnects and blocked sends behave as the ASGI contract
defines them. Providers are scripted; the database is the disposable instance.
"""

import asyncio
import dataclasses
import json
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import httpx
import pytest
from alembic.config import Config
from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, OperationalError

from app.config import Settings
from app.infrastructure.database import Database, create_database
from app.infrastructure.database.migrations import create_migration_engine
from app.infrastructure.database.session import DATABASE_STATE_ATTRIBUTE
from app.infrastructure.llm import (
    AttemptFinished,
    AttemptOutcome,
    AutomaticSelection,
    ExecutionEvidence,
    LLMGateway,
    ManualSelection,
    OutcomeStatus,
    Provider,
    ProviderErrorCode,
    RoutingPolicy,
    TokenUsage,
    UsageBasis,
)
from app.infrastructure.llm.contracts import ProviderAccepted, TextDelta, UsageObserved
from app.infrastructure.telemetry import record_llm_usage
from app.main_api import create_app
from app.modules.conversations import (
    ChatExecutor,
    ExecutionFinished,
    ExecutionPolicy,
    RunBinding,
)
from app.modules.conversations.infrastructure.conversations import Owner
from app.modules.conversations.infrastructure.runs import (
    claim_attempt_for_run,
    lock_open_run,
)
from app.modules.conversations.prompts import CHAT_PROMPT_VERSION, CHAT_SYSTEM_PROMPT
from app.modules.conversations.runs import (
    AdmittedRun,
    ChatRunAdmission,
    RunAdmissionRefusedError,
    RunLimits,
    RunSubmission,
    request_fingerprint,
)
from app.modules.identity import (
    BudgetExceededError,
    BudgetLimits,
    DemoPrincipal,
    PrivatePrincipal,
)
from tests.support.identity import (
    AUTH_SETTINGS,
    KeySetServer,
    key_set,
    public_jwk,
    serving,
    sign,
    valid_claims,
)
from tests.support.llm import enabled_registry
from tests.support.uvicorn_runner import serve_in_process

LUNA = "openai:gpt-6-luna"
HAIKU = "anthropic:claude-haiku-5-5"
LARGE = BudgetLimits(
    project_global=10**9, private_user=10**9, demo_global=10**9, demo_session=10**9
)
LIMITS = RunLimits(
    private_message_max_bytes=16_384,
    demo_message_max_bytes=2_048,
    private_active_runs=2,
    demo_active_runs=1,
)


class Scripted:
    """A provider adapter that finishes every attempt as scripted."""

    def __init__(self, provider: Provider, *outcomes: AttemptOutcome) -> None:
        self._provider = provider
        self._outcomes = list(outcomes)
        self.calls = 0

    @property
    def provider(self) -> Provider:
        return self._provider

    async def stream(self, grant: Any, entry: Any, request: Any) -> AsyncIterator[Any]:
        outcome = self._outcomes[min(self.calls, len(self._outcomes) - 1)]
        self.calls += 1
        yield AttemptFinished(outcome)


def _completed() -> AttemptOutcome:
    return AttemptOutcome(
        status=OutcomeStatus.COMPLETED,
        execution=ExecutionEvidence.POSSIBLY_EXECUTED,
        usage_basis=UsageBasis.PROVIDER_REPORTED,
        usage=TokenUsage(
            input_tokens=10,
            cached_input_tokens=0,
            cache_write_tokens=0,
            cache_write_extended_tokens=0,
            output_tokens=5,
            reasoning_tokens=0,
        ),
        text="answer",
    )


def _connect_failed() -> AttemptOutcome:
    return AttemptOutcome(
        status=OutcomeStatus.FAILED,
        execution=ExecutionEvidence.NOT_SENT,
        usage_basis=UsageBasis.MISSING,
        usage=None,
        error_code=ProviderErrorCode.CONNECTION_FAILED,
    )


def _policy(budgets: BudgetLimits = LARGE, **settings: Any) -> ExecutionPolicy:
    policy = ExecutionPolicy.from_settings(Settings(**settings))
    return dataclasses.replace(policy, budgets=budgets)


@dataclasses.dataclass
class _Harness:
    database: Database
    executor: ChatExecutor
    runs: ChatRunAdmission


@asynccontextmanager
async def _harness(
    app_url: SecretStr,
    *,
    policy: ExecutionPolicy | None = None,
    limits: RunLimits = LIMITS,
    adapters: dict[Provider, Any] | None = None,
) -> AsyncIterator[_Harness]:
    database = create_database(app_url)
    registry = enabled_registry()
    configured = (
        adapters
        if adapters is not None
        else {
            Provider.OPENAI: Scripted(Provider.OPENAI, _completed()),
            Provider.ANTHROPIC: Scripted(Provider.ANTHROPIC, _completed()),
        }
    )
    used_policy = policy or _policy()
    executor = ChatExecutor(
        database.session_factory,
        LLMGateway(registry, configured),
        registry,
        used_policy,
    )
    try:
        yield _Harness(
            database,
            executor,
            ChatRunAdmission(database.session_factory, executor, used_policy, limits),
        )
    finally:
        await database.dispose()


def _query(url: SecretStr, sql: str, **parameters: object) -> list[tuple[Any, ...]]:
    engine = create_migration_engine(url)
    try:
        with engine.connect() as connection:
            return [tuple(row) for row in connection.execute(text(sql), parameters)]
    finally:
        engine.dispose()


def _execute(url: SecretStr, sql: str, **parameters: object) -> None:
    engine = create_migration_engine(url)
    try:
        with engine.begin() as connection:
            connection.execute(text(sql), parameters)
    finally:
        engine.dispose()


def _private() -> PrivatePrincipal:
    return PrivatePrincipal(user_id=uuid.uuid4())


def _demo() -> DemoPrincipal:
    return DemoPrincipal(
        session_id=uuid.uuid4(), expires_at=datetime.now(UTC) + timedelta(hours=2)
    )


def _owner(principal: PrivatePrincipal | DemoPrincipal) -> tuple[str, uuid.UUID]:
    if isinstance(principal, PrivatePrincipal):
        return "private", principal.user_id
    return "demo", principal.session_id


def _conversation(
    url: SecretStr, principal: PrivatePrincipal | DemoPrincipal
) -> uuid.UUID:
    conversation_id = uuid.uuid4()
    kind, owner_id = _owner(principal)
    _execute(
        url,
        "INSERT INTO aiel.conversations (id, owner_kind, owner_id) "
        "VALUES (:id, :kind, :owner)",
        id=conversation_id,
        kind=kind,
        owner=owner_id,
    )
    return conversation_id


def _seed_exchange(
    url: SecretStr,
    conversation_id: uuid.UUID,
    position: int,
    user: str,
    assistant: str | None,
    *,
    status: str = "completed",
    assistant_status: str = "complete",
) -> None:
    """A finished run with its messages, inserted as the table owner."""
    run_id = uuid.uuid4()
    code = {"failed": "provider_error", "cancelled": "cancel_requested"}.get(status)
    _execute(
        url,
        "INSERT INTO aiel.chat_runs (id, conversation_id, client_request_id, "
        "request_fingerprint, selection_mode, requested_model_key, prompt_version, "
        "context_through_position, status, deadline_at, finished_at, terminal_code) "
        "VALUES (:id, :conversation, gen_random_uuid(), decode(repeat('ab', 32), "
        "'hex'), 'manual', :model, 'chat.v0', 0, :status, "
        "now() + interval '1 minute', now(), :code)",
        id=run_id,
        conversation=conversation_id,
        model=LUNA,
        status=status,
        code=code,
    )
    for offset, (role, content, message_status) in enumerate(
        (("user", user, "complete"), ("assistant", assistant, assistant_status))
    ):
        if content is None:
            continue
        _execute(
            url,
            "INSERT INTO aiel.chat_messages (id, conversation_id, run_id, role, "
            "status, position, content) VALUES (gen_random_uuid(), :conversation, "
            ":run, :role, :status, :position, :content)",
            conversation=conversation_id,
            run=run_id,
            role=role,
            status=message_status,
            position=position + offset,
            content=content,
        )


def _counts(url: SecretStr) -> dict[str, int]:
    (row,) = _query(
        url,
        "SELECT (SELECT count(*) FROM aiel.chat_runs), "
        "(SELECT count(*) FROM aiel.chat_messages), "
        "(SELECT count(*) FROM aiel.chat_attempts), "
        # One counter per kind measures runs: private hourly, demo per 10 minutes.
        "(SELECT coalesce(sum(used), 0) FROM aiel.quota_counters "
        "WHERE action = 'chat_run' AND ((scope = 'private_user' "
        "AND window_seconds = 3600) OR (scope = 'demo_session' "
        "AND window_seconds = 600))), "
        "(SELECT count(*) FROM aiel.budget_reservations)",
    )
    return dict(
        zip(
            ("runs", "messages", "attempts", "quota", "reservations"),
            map(int, row),
            strict=True,
        )
    )


def _submission(
    message: str = "hello",
    *,
    key: uuid.UUID | None = None,
    selection: ManualSelection | AutomaticSelection | None = None,
) -> RunSubmission:
    return RunSubmission(
        client_request_id=key or uuid.uuid4(),
        message=message,
        selection=selection or ManualSelection(LUNA),
    )


NOTHING = {"runs": 0, "messages": 0, "attempts": 0, "quota": 0, "reservations": 0}
ONE_RUN = {"runs": 1, "messages": 1, "attempts": 1, "quota": 1, "reservations": 1}


async def _refusal(coroutine: Any) -> RunAdmissionRefusedError:
    with pytest.raises(RunAdmissionRefusedError) as refused:
        await coroutine
    return refused.value


# --- successful admission ----------------------------------------------------------


@pytest.mark.asyncio
async def test_admission_persists_run_message_attempt_quota_and_reservation_together(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    principal = _demo()
    conversation = _conversation(migrator_url, principal)
    submission = _submission(selection=AutomaticSelection(RoutingPolicy.COST_FIRST))
    async with _harness(app_url) as h:
        admitted = await h.runs.admit(principal, conversation, submission)
    assert _counts(migrator_url) == ONE_RUN
    (run,) = _query(
        migrator_url,
        "SELECT id, status, selection_mode, requested_policy, prompt_version, "
        "context_through_position, deadline_at, request_fingerprint "
        "FROM aiel.chat_runs",
    )
    (attempt,) = _query(
        migrator_url,
        "SELECT run_id, attempt_number, model_key, routing_mode, routing_policy, "
        "routing_reason, deadline_at FROM aiel.chat_attempts",
    )
    (message,) = _query(
        migrator_url,
        "SELECT id, run_id, role, status, position, content FROM aiel.chat_messages",
    )
    kind, owner_id = _owner(principal)
    assert run[:6] == (
        admitted.run_id,
        "admitted",
        "automatic",
        "rule.cost_first",
        CHAT_PROMPT_VERSION,
        0,
    )
    assert bytes(run[7]) == request_fingerprint(
        Owner(kind, owner_id), conversation, submission
    )
    # The attempt belongs to the run and carries the server's routing decision.
    assert attempt == (
        admitted.run_id,
        1,
        admitted.decision.model_key,
        "automatic",
        "rule.cost_first",
        admitted.decision.reason.value,
        run[6],
    )
    assert message == (
        admitted.user_message_id,
        admitted.run_id,
        "user",
        "complete",
        1,
        "hello",
    )
    assert admitted.request.instructions == CHAT_SYSTEM_PROMPT


# --- idempotency -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_repeated_key_returns_the_existing_run_or_refuses_another_payload(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    principal = _private()
    conversation = _conversation(migrator_url, principal)
    key = uuid.uuid4()
    async with _harness(app_url) as h:
        admitted = await h.runs.admit(principal, conversation, _submission(key=key))
        same = await _refusal(
            h.runs.admit(principal, conversation, _submission(key=key))
        )
        other = await _refusal(
            h.runs.admit(principal, conversation, _submission("changed", key=key))
        )
        other_model = await _refusal(
            h.runs.admit(
                principal,
                conversation,
                _submission(key=key, selection=ManualSelection(HAIKU)),
            )
        )
    assert (same.code, same.run_id) == ("run_exists", admitted.run_id)
    assert other.code == other_model.code == "idempotency_key_reused"
    assert other.run_id is None
    assert _counts(migrator_url) == ONE_RUN


@pytest.mark.parametrize("payloads", ["identical", "different"])
@pytest.mark.asyncio
async def test_concurrent_submissions_with_one_key_admit_one_run(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr, payloads: str
) -> None:
    principal = _private()
    conversation = _conversation(migrator_url, principal)
    key = uuid.uuid4()
    messages = ["hello" if payloads == "identical" else f"hello {n}" for n in range(6)]
    async with _harness(app_url) as h:
        results = await asyncio.gather(
            *(
                h.runs.admit(principal, conversation, _submission(m, key=key))
                for m in messages
            ),
            return_exceptions=True,
        )
    admitted = [r for r in results if not isinstance(r, BaseException)]
    refused = [r for r in results if isinstance(r, RunAdmissionRefusedError)]
    assert len(admitted) == 1
    assert len(refused) == 5
    if payloads == "identical":
        assert {(r.code, r.run_id) for r in refused} == {
            ("run_exists", admitted[0].run_id)
        }
    else:
        assert {r.code for r in refused} == {"idempotency_key_reused"}
    assert _counts(migrator_url) == ONE_RUN


# --- concurrency limits ------------------------------------------------------------


@pytest.mark.asyncio
async def test_one_active_run_per_conversation_under_concurrency(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    principal = _private()
    conversation = _conversation(migrator_url, principal)
    async with _harness(app_url) as h:
        results = await asyncio.gather(
            *(h.runs.admit(principal, conversation, _submission()) for _ in range(5)),
            return_exceptions=True,
        )
    admitted = [r for r in results if not isinstance(r, BaseException)]
    codes = sorted(r.code for r in results if isinstance(r, RunAdmissionRefusedError))
    assert len(admitted) == 1
    assert codes == ["run_in_progress"] * 4
    assert _counts(migrator_url) == ONE_RUN


@pytest.mark.asyncio
async def test_owner_active_run_limits_span_conversations(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    demo, user = _demo(), _private()
    demo_conversations = [_conversation(migrator_url, demo) for _ in range(2)]
    user_conversations = [_conversation(migrator_url, user) for _ in range(3)]
    async with _harness(app_url) as h:
        demo_results = await asyncio.gather(
            *(h.runs.admit(demo, c, _submission()) for c in demo_conversations),
            return_exceptions=True,
        )
        user_results = await asyncio.gather(
            *(h.runs.admit(user, c, _submission()) for c in user_conversations),
            return_exceptions=True,
        )
    for results, allowed in ((demo_results, 1), (user_results, 2)):
        refused = [r for r in results if isinstance(r, RunAdmissionRefusedError)]
        assert len(results) - len(refused) == allowed
        assert {r.code for r in refused} == {"run_limit_reached"}
    assert _counts(migrator_url)["runs"] == 3


# --- context assembly and consistency ----------------------------------------------


@pytest.mark.asyncio
async def test_context_includes_only_completed_exchanges_newest_within_the_budget(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    principal = _private()
    conversation = _conversation(migrator_url, principal)
    _seed_exchange(migrator_url, conversation, 1, "q1", "a1")
    _seed_exchange(
        migrator_url,
        conversation,
        3,
        "q2",
        "partial",
        status="failed",
        assistant_status="incomplete",
    )
    _seed_exchange(migrator_url, conversation, 5, "q3", None, status="cancelled")
    _seed_exchange(migrator_url, conversation, 6, "q4" * 30, "a4" * 30)
    _seed_exchange(migrator_url, conversation, 8, "q5", "a5")
    # Only completed runs count, even with an otherwise complete answer.
    _seed_exchange(migrator_url, conversation, 10, "q6", "a6", status="failed")
    # The input cap leaves room for the newest exchange and one more short one,
    # but not for the 120-byte exchange in between: history stops there.
    budget = len(CHAT_SYSTEM_PROMPT.encode()) + len(b"new") + 8
    policy = _policy(llm_private_max_input_bytes=max(budget, 1024))
    async with _harness(
        app_url,
        policy=dataclasses.replace(
            policy, private=dataclasses.replace(policy.private, max_input_bytes=budget)
        ),
    ) as h:
        admitted = await h.runs.admit(principal, conversation, _submission("new"))
    contents = [(m.role, m.content) for m in admitted.request.messages]
    assert contents == [("user", "q5"), ("assistant", "a5"), ("user", "new")]
    # The boundary counts every message, including failed and cancelled runs.
    assert admitted.context_through_position == 11
    position = _query(
        migrator_url,
        "SELECT position FROM aiel.chat_messages WHERE run_id = :run",
        run=admitted.run_id,
    )
    assert position == [(12,)]


@pytest.mark.parametrize("late_position", [1, 2])
@pytest.mark.asyncio
async def test_a_message_added_after_the_snapshot_refuses_admission(
    late_position: int,
    migrated: Config,
    app_url: SecretStr,
    migrator_url: SecretStr,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    principal = _private()
    conversation = _conversation(migrator_url, principal)
    async with _harness(app_url) as h:
        original = h.executor.route

        async def route_while_another_run_completes(*args: Any) -> Any:
            decision = await original(*args)
            # Another run of the conversation completes between context
            # assembly and admission. At position 2 the new user message
            # (position 1) would not collide: only the boundary re-check under
            # the owner lock refuses it; the unique position is the backstop.
            _seed_exchange(
                migrator_url, conversation, late_position, "late q", "late a"
            )
            return decision

        monkeypatch.setattr(h.executor, "route", route_while_another_run_completes)
        refused = await _refusal(h.runs.admit(principal, conversation, _submission()))
    assert refused.code == "conversation_changed"
    counts = _counts(migrator_url)
    # Only the seeded run and its two messages exist; nothing was admitted.
    assert counts == {**NOTHING, "runs": 1, "messages": 2}


# --- atomicity and refusals --------------------------------------------------------


@pytest.mark.parametrize(
    ("budgets", "settings", "code"),
    [
        (
            BudgetLimits(
                project_global=1, private_user=1, demo_global=1, demo_session=1
            ),
            {},
            "budget_exceeded",
        ),
        (LARGE, {"llm_private_runs_per_hour": 1}, "quota_exceeded"),
    ],
)
@pytest.mark.asyncio
async def test_failed_admission_leaves_no_business_state(
    migrated: Config,
    app_url: SecretStr,
    migrator_url: SecretStr,
    budgets: BudgetLimits,
    settings: dict[str, Any],
    code: str,
) -> None:
    principal = _private()
    conversation = _conversation(migrator_url, principal)
    other = _conversation(migrator_url, principal)
    async with _harness(app_url, policy=_policy(budgets, **settings)) as h:
        if code == "quota_exceeded":
            await h.runs.admit(principal, other, _submission())
        before = _counts(migrator_url)
        refused = await _refusal(h.runs.admit(principal, conversation, _submission()))
    assert refused.code == code
    assert refused.retry_after is not None
    assert refused.retry_after >= 1
    assert _counts(migrator_url) == before
    assert _query(
        migrator_url,
        "SELECT count(*) FROM aiel.chat_runs WHERE conversation_id = :c",
        c=conversation,
    ) == [(0,)]


@pytest.mark.asyncio
async def test_an_unconfigured_provider_is_refused_before_anything_is_written(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    principal = _demo()
    conversation = _conversation(migrator_url, principal)
    only_anthropic = {Provider.ANTHROPIC: Scripted(Provider.ANTHROPIC, _completed())}
    async with _harness(app_url, adapters=only_anthropic) as h:
        refused = await _refusal(h.runs.admit(principal, conversation, _submission()))
        # Automatic routing does not move to the configured provider: it routes
        # as usual (Luna first on a tie) and is refused the same way.
        automatic = await _refusal(
            h.runs.admit(
                principal,
                conversation,
                _submission(selection=AutomaticSelection(RoutingPolicy.COST_FIRST)),
            )
        )
    assert refused.code == automatic.code == "provider_not_configured"
    assert _counts(migrator_url) == NOTHING


@pytest.mark.parametrize(
    ("message", "selection", "code"),
    [
        ("x" * 2_049, ManualSelection(LUNA), "message_too_large"),
        ("é" * 1_025, ManualSelection(LUNA), "message_too_large"),  # 2,050 bytes
        ("hello", AutomaticSelection(RoutingPolicy.BALANCED), "policy_not_allowed"),
        ("hello", ManualSelection("openai:gpt-6.2-sol"), "model_not_allowed"),
    ],
)
@pytest.mark.asyncio
async def test_demo_refusals_write_nothing(
    migrated: Config,
    app_url: SecretStr,
    migrator_url: SecretStr,
    message: str,
    selection: ManualSelection | AutomaticSelection,
    code: str,
) -> None:
    principal = _demo()
    conversation = _conversation(migrator_url, principal)
    async with _harness(app_url) as h:
        refused = await _refusal(
            h.runs.admit(
                principal, conversation, _submission(message, selection=selection)
            )
        )
    assert refused.code == code
    assert _counts(migrator_url) == NOTHING


@pytest.mark.asyncio
async def test_other_owners_conversations_cannot_receive_runs(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    owner, stranger, demo = _private(), _private(), _demo()
    conversation = _conversation(migrator_url, owner)
    async with _harness(app_url) as h:
        codes = [
            (await _refusal(h.runs.admit(p, conversation, _submission()))).code
            for p in (stranger, demo)
        ] + [(await _refusal(h.runs.admit(owner, uuid.uuid4(), _submission()))).code]
    assert codes == ["conversation_not_found"] * 3
    assert _counts(migrator_url) == NOTHING


# --- attempts of a run -------------------------------------------------------------


@pytest.mark.asyncio
async def test_retry_attempts_belong_to_the_run_and_share_its_routing(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    principal = _demo()
    conversation = _conversation(migrator_url, principal)
    openai = Scripted(Provider.OPENAI, _connect_failed(), _completed())
    async with _harness(
        app_url,
        adapters={
            Provider.OPENAI: openai,
            Provider.ANTHROPIC: Scripted(Provider.ANTHROPIC, _completed()),
        },
    ) as h:
        admitted = await h.runs.admit(principal, conversation, _submission())
        events = [
            e
            async for e in h.executor.execute(
                principal, admitted.attempt, admitted.request
            )
        ]
    assert isinstance(events[-1], ExecutionFinished)
    attempts = _query(
        migrator_url,
        "SELECT attempt_number, run_id, model_key, routing_mode, "
        "routing_requested_model_key, routing_reason FROM aiel.chat_attempts "
        "ORDER BY attempt_number",
    )
    assert [a[0] for a in attempts] == [1, 2]
    assert {a[1:] for a in attempts} == {
        (admitted.run_id, LUNA, "manual", LUNA, "manual_selection")
    }


# =====================================================================================
# Task 3.8.3: the run route, SSE streaming and atomic finalization
# =====================================================================================

CONVERSATIONS = "/api/v1/conversations"
DEMO_SESSIONS = "/api/v1/auth/demo-sessions"
KEY_SET = key_set(public_jwk("key-1"))
BUDGETS: dict[str, Any] = {
    "llm_budget_project_global_micro_usd": 10**9,
    "llm_budget_private_user_micro_usd": 10**9,
    "llm_budget_demo_global_micro_usd": 10**9,
    "llm_budget_demo_session_micro_usd": 10**9,
}
# Short provider timeouts; the order rules of Settings still hold.
QUICK: dict[str, Any] = {
    "llm_demo_run_deadline_seconds": 4,
    "llm_demo_first_delta_seconds": 2,
    "llm_idle_timeout_seconds": 2,
    "llm_connect_timeout_seconds": 1,
}
SHORT_DEADLINE: dict[str, Any] = {
    "llm_demo_run_deadline_seconds": 2,
    "llm_demo_first_delta_seconds": 2,
    "llm_idle_timeout_seconds": 2,
    "llm_connect_timeout_seconds": 1,
}
TERMINAL = ("run.completed", "run.cancelled", "run.failed")


def _answer(text: str = "answer") -> AttemptOutcome:
    return dataclasses.replace(_completed(), text=text)


def _failed(
    code: ProviderErrorCode = ProviderErrorCode.PROVIDER_ERROR,
) -> AttemptOutcome:
    return AttemptOutcome(
        status=OutcomeStatus.FAILED,
        execution=ExecutionEvidence.POSSIBLY_EXECUTED,
        usage_basis=UsageBasis.MISSING,
        usage=None,
        error_code=code,
    )


class Script:
    """A scripted provider: events, pauses, a pending read or a flood."""

    def __init__(self, provider: Provider, *steps: Any) -> None:
        self._provider = provider
        self._steps = steps
        self.calls = 0
        self.closed = 0
        self.probe: Callable[[], int] = lambda: 0
        self.probes: list[int] = []

    @property
    def provider(self) -> Provider:
        return self._provider

    async def stream(self, grant: Any, entry: Any, request: Any) -> AsyncIterator[Any]:
        self.calls += 1
        try:
            for step in self._steps:
                if step == "probe":
                    self.probes.append(self.probe())
                elif step == "hang":
                    await asyncio.sleep(3_600)
                elif step == "flood":
                    while True:
                        yield TextDelta("x" * 64)
                        await asyncio.sleep(0)
                elif isinstance(step, float):
                    await asyncio.sleep(step)
                else:
                    yield step
        finally:
            self.closed += 1


@dataclasses.dataclass
class _App:
    application: FastAPI
    client: httpx.AsyncClient
    openai: Script
    url: SecretStr

    @property
    def database(self) -> Database:
        database: Database = getattr(self.application.state, DATABASE_STATE_ATTRIBUTE)
        return database

    def checked_out(self) -> int:
        return int(self.database.engine.pool.checkedout())  # type: ignore[attr-defined]


@asynccontextmanager
async def _serve(
    app_url: SecretStr,
    *steps: Any,
    adapters: dict[Provider, Any] | None = None,
    **settings: Any,
) -> AsyncIterator[_App]:
    openai = Script(Provider.OPENAI, *steps)
    configured = Settings(
        environment="test",
        database_url=app_url,
        **AUTH_SETTINGS,
        **{**BUDGETS, **settings},
    )
    server = KeySetServer(serving(KEY_SET))
    application = create_app(
        configured,
        key_set_transport=server.transport(),
        llm_adapters=adapters if adapters is not None else {Provider.OPENAI: openai},
        model_registry=enabled_registry(),
    )
    async with application.router.lifespan_context(application):
        transport = httpx.ASGITransport(app=application, raise_app_exceptions=False)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            app = _App(application, client, openai, app_url)
            openai.probe = app.checked_out
            yield app


async def _demo_headers(app: _App) -> dict[str, str]:
    created = await app.client.post(DEMO_SESSIONS)
    assert created.status_code == 201
    return {"Authorization": f"Demo {created.json()['token']}"}


async def _new_conversation(app: _App, headers: dict[str, str]) -> uuid.UUID:
    created = await app.client.post(CONVERSATIONS, headers=headers)
    assert created.status_code == 201
    return uuid.UUID(created.json()["id"])


def _payload(
    message: str = "hello", key: uuid.UUID | None = None, **changes: Any
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "client_request_id": str(key or uuid.uuid4()),
        "message": message,
        "selection": {"mode": "manual", "model_key": LUNA},
    }
    body.update(changes)
    return body


class Connection:
    """A hand-driven ASGI HTTP connection: the body, then disconnect or silence."""

    def __init__(
        self,
        body: dict[str, Any],
        headers: dict[str, str],
        *,
        gone_after_body: bool = False,
        block_bodies: bool = False,
        block_start: bool = False,
    ) -> None:
        self.body = json.dumps(body).encode()
        self.headers = headers
        self.messages: list[dict[str, Any]] = []
        self.on_body: Callable[[bytes], None] | None = None
        self._calls = 0
        self._gone = asyncio.Event()
        self._block_bodies = block_bodies
        self._block_start = block_start
        self.release = asyncio.Event()
        if gone_after_body:
            self._gone.set()

    def disconnect(self) -> None:
        self._gone.set()

    async def receive(self) -> dict[str, Any]:
        self._calls += 1
        if self._calls == 1:
            return {"type": "http.request", "body": self.body, "more_body": False}
        await self._gone.wait()
        return {"type": "http.disconnect"}

    async def send(self, message: dict[str, Any]) -> None:
        body = message.get("body", b"")
        if message["type"] == "http.response.start" and self._block_start:
            await self.release.wait()
        if message["type"] == "http.response.body" and body and self._block_bodies:
            await self.release.wait()
        self.messages.append(message)
        if body and self.on_body is not None:
            self.on_body(body)

    @property
    def status(self) -> int:
        start = next(m for m in self.messages if m["type"] == "http.response.start")
        return int(start["status"])

    @property
    def complete(self) -> bool:
        return any(
            m["type"] == "http.response.body" and not m.get("more_body", False)
            for m in self.messages
        )

    @property
    def events(self) -> list[dict[str, Any]]:
        parsed = []
        for message in self.messages:
            body = message.get("body", b"")
            if message["type"] == "http.response.body" and body:
                head, _, data = body.decode().partition("\ndata: ")
                parsed.append(
                    {"event": head.removeprefix("event: "), **json.loads(data)}
                )
        return parsed

    @property
    def terminal_events(self) -> list[str]:
        return [e["event"] for e in self.events if e["event"] in TERMINAL]


async def _call(
    app: _App, conversation: uuid.UUID, connection: Connection, limit: float = 20.0
) -> None:
    path = f"{CONVERSATIONS}/{conversation}/runs"
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [
            (b"host", b"testserver"),
            (b"content-type", b"application/json"),
            (b"content-length", str(len(connection.body)).encode()),
            *((k.lower().encode(), v.encode()) for k, v in connection.headers.items()),
        ],
        "client": ("127.0.0.1", 50_000),
        "server": ("testserver", 80),
        "state": {},
    }
    async with asyncio.timeout(limit):
        await app.application(scope, connection.receive, connection.send)  # type: ignore[arg-type]


def _run_id(connection: Connection) -> uuid.UUID:
    return uuid.UUID(connection.events[0]["run_id"])


def _run_row(url: SecretStr, run_id: uuid.UUID) -> tuple[Any, ...]:
    (row,) = _query(
        url,
        "SELECT status, terminal_code, finished_at IS NOT NULL, "
        "heartbeat_at IS NOT NULL FROM aiel.chat_runs WHERE id = :id",
        id=run_id,
    )
    return row


def _messages(url: SecretStr, run_id: uuid.UUID) -> list[tuple[Any, ...]]:
    return _query(
        url,
        "SELECT role, status, position, content FROM aiel.chat_messages "
        "WHERE run_id = :id ORDER BY position",
        id=run_id,
    )


def _attempt_states(url: SecretStr, run_id: uuid.UUID) -> list[tuple[Any, ...]]:
    return _query(
        url,
        "SELECT attempt_number, state, outcome, error_code FROM aiel.chat_attempts "
        "WHERE run_id = :id ORDER BY attempt_number",
        id=run_id,
    )


def _reservations(url: SecretStr, run_id: uuid.UUID) -> list[tuple[Any, ...]]:
    return _query(
        url,
        "SELECT r.state, r.basis FROM aiel.budget_reservations r "
        "JOIN aiel.chat_attempts a ON a.id = r.attempt_id WHERE a.run_id = :id "
        "ORDER BY a.attempt_number",
        id=run_id,
    )


def _usage_sources(url: SecretStr, run_id: uuid.UUID) -> list[str]:
    return [
        row[0]
        for row in _query(
            url,
            "SELECT source FROM aiel.llm_usage_records WHERE run_id = :id "
            "ORDER BY recorded_at",
            id=run_id,
        )
    ]


def _leaked() -> list[asyncio.Task[Any]]:
    return [
        task
        for task in asyncio.all_tasks()
        if task is not asyncio.current_task()
        and not task.done()
        and task.get_name().startswith("chat-run-")
    ]


# --- success -----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_run_streams_and_commits_everything_before_its_terminal_event(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    usage = TokenUsage(
        input_tokens=10,
        cached_input_tokens=0,
        cache_write_tokens=0,
        cache_write_extended_tokens=0,
        output_tokens=2,
        reasoning_tokens=0,
    )
    async with _serve(
        app_url,
        ProviderAccepted("req-1"),
        TextDelta("Hello "),
        "probe",  # no database connection is held while the provider executes
        TextDelta("world"),
        UsageObserved(usage),
        AttemptFinished(_answer("Hello world")),
    ) as app:
        headers = await _demo_headers(app)
        conversation = await _new_conversation(app, headers)
        connection = Connection(_payload("hi"), headers)
        at_terminal: list[dict[str, Any]] = []

        def on_body(body: bytes) -> None:
            if body.startswith(b"event: run.completed"):
                run = uuid.UUID(connection.events[0]["run_id"])
                at_terminal.append(
                    {
                        "run": _run_row(migrator_url, run),
                        "messages": _messages(migrator_url, run),
                        "attempts": _attempt_states(migrator_url, run),
                        "reservations": _reservations(migrator_url, run),
                        "usage": _usage_sources(migrator_url, run),
                    }
                )

        connection.on_body = on_body
        await _call(app, conversation, connection)

        assert connection.status == 200
        started = connection.messages[0]
        assert (b"content-type", b"text/event-stream; charset=utf-8") in started[
            "headers"
        ]
        events = connection.events
        assert [e["event"] for e in events] == [
            "run.started",
            "message.delta",
            "message.delta",
            "usage.updated",
            "run.completed",
        ]
        assert [e["sequence"] for e in events] == [1, 2, 3, 4, 5]
        assert events[0]["data"]["model_key"] == LUNA
        assert connection.terminal_events == ["run.completed"]
        run_id = _run_id(connection)
        completed = events[-1]["data"]
        assert completed["message"]["content"] == "Hello world"
        assert completed["message"]["position"] == 2
        assert completed["usage"]["output_tokens"] == 5

        # Everything was committed before the terminal event was sent.
        (committed,) = at_terminal
        assert committed["run"] == ("completed", None, True, True)
        assert committed["messages"] == [
            ("user", "complete", 1, "hi"),
            ("assistant", "complete", 2, "Hello world"),
        ]
        assert committed["attempts"] == [(1, "finished", "completed", None)]
        assert committed["reservations"] == [("settled", "provider_reported")]
        assert committed["usage"] == ["finalization"]

        # No connection was held during the provider's execution or afterwards.
        assert app.openai.probes == [0]
        assert app.checked_out() == 0
        assert app.openai.calls == 1
        assert app.openai.closed == 1
        assert not _leaked()

        # The persisted state is the record: the conversation shows it.
        detail = await app.client.get(
            f"{CONVERSATIONS}/{conversation}", headers=headers
        )
        assert [m["content"] for m in detail.json()["messages"]] == [
            "hi",
            "Hello world",
        ]
        assert detail.json()["runs"][0]["status"] == "completed"
        assert str(run_id) == detail.json()["runs"][0]["id"]
    assert _counts(migrator_url) == {
        "runs": 1,
        "messages": 2,
        "attempts": 1,
        "quota": 1,
        "reservations": 1,
    }


@pytest.mark.asyncio
async def test_a_private_user_runs_through_the_same_route(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _serve(app_url, AttemptFinished(_answer("private"))) as app:
        headers = {"Authorization": f"Bearer {sign(valid_claims(sub='auth0|runner'))}"}
        conversation = await _new_conversation(app, headers)
        connection = Connection(_payload(), headers)
        await _call(app, conversation, connection)

        assert connection.terminal_events == ["run.completed"]
        assert _run_row(migrator_url, _run_id(connection))[0] == "completed"


# --- provider failure --------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_provider_failure_persists_a_failed_run_with_its_partial_text(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _serve(app_url, TextDelta("par"), AttemptFinished(_failed())) as app:
        headers = await _demo_headers(app)
        conversation = await _new_conversation(app, headers)
        connection = Connection(_payload(), headers)
        await _call(app, conversation, connection)

        assert [e["event"] for e in connection.events] == [
            "run.started",
            "message.delta",
            "run.failed",
        ]
        failed = connection.events[-1]["data"]
        assert failed["code"] == "provider_error"
        assert failed["message"]["status"] == "incomplete"
        run_id = _run_id(connection)
        assert _run_row(migrator_url, run_id)[:3] == ("failed", "provider_error", True)
        assert _messages(migrator_url, run_id) == [
            ("user", "complete", 1, "hello"),
            ("assistant", "incomplete", 2, "par"),
        ]
        # A possibly executed attempt is never released (D7, I9).
        assert _reservations(migrator_url, run_id) == [
            ("settled_estimated", "estimated_unconfirmed")
        ]
        assert _attempt_states(migrator_url, run_id) == [
            (1, "finished", "failed", "provider_error")
        ]
        # The partial message is not context for the next run.
        retry = Connection(_payload("again"), headers)
        await _call(app, conversation, retry)
        assert retry.terminal_events != []


@pytest.mark.asyncio
async def test_a_retry_keeps_one_run_and_closes_it_once(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    scripted = Scripted(Provider.OPENAI, _connect_failed(), _answer("second try"))
    async with _serve(app_url, adapters={Provider.OPENAI: scripted}) as app:
        headers = await _demo_headers(app)
        conversation = await _new_conversation(app, headers)
        connection = Connection(_payload(), headers)
        await _call(app, conversation, connection)

        run_id = _run_id(connection)
        assert scripted.calls == 2
        assert connection.terminal_events == ["run.completed"]
        assert _run_row(migrator_url, run_id)[:2] == ("completed", None)
        assert _attempt_states(migrator_url, run_id) == [
            (1, "finished", "failed", "provider_connection_failed"),
            (2, "finished", "completed", None),
        ]
        # The first attempt never reached the provider: released; the second
        # is settled at the reported usage. One run, one quota unit.
        assert _reservations(migrator_url, run_id) == [
            ("released", None),
            ("settled", "provider_reported"),
        ]
        assert _messages(migrator_url, run_id)[-1] == (
            "assistant",
            "complete",
            2,
            "second try",
        )
    assert _counts(migrator_url)["runs"] == 1
    assert _counts(migrator_url)["quota"] == 1


@pytest.mark.asyncio
async def test_a_silent_provider_times_out_as_a_failed_run(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _serve(app_url, "hang", **QUICK) as app:
        headers = await _demo_headers(app)
        conversation = await _new_conversation(app, headers)
        connection = Connection(_payload(), headers)
        await _call(app, conversation, connection)

        assert connection.terminal_events == ["run.failed"]
        assert connection.events[-1]["data"]["code"] == "provider_timeout"
        run_id = _run_id(connection)
        assert _run_row(migrator_url, run_id)[:2] == ("failed", "provider_timeout")
        assert app.openai.closed == 1
        assert app.checked_out() == 0
        assert not _leaked()


# --- disconnects, deadlines and cleanup --------------------------------------------


@pytest.mark.asyncio
async def test_a_disconnect_before_the_first_iteration_closes_the_run_without_a_request(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _serve(app_url, AttemptFinished(_answer())) as app:
        headers = await _demo_headers(app)
        conversation = await _new_conversation(app, headers)
        connection = Connection(_payload(), headers, gone_after_body=True)
        await _call(app, conversation, connection)

        assert app.openai.calls == 0  # the provider was never contacted
        assert connection.events == []
        (run_id,) = [
            r[0] for r in _query(migrator_url, "SELECT id FROM aiel.chat_runs")
        ]
        assert _run_row(migrator_url, run_id)[:3] == (
            "cancelled",
            "client_disconnected",
            True,
        )
        assert _messages(migrator_url, run_id) == [("user", "complete", 1, "hello")]
        # Established non-execution: the reservation is released.
        assert _reservations(migrator_url, run_id) == [("released", None)]
        assert _attempt_states(migrator_url, run_id) == [
            (1, "finished", "cancelled", None)
        ]
        assert app.checked_out() == 0
        assert not _leaked()
        # The conversation is free again: a new run is admitted.
        again = Connection(_payload("next"), headers)
        await _call(app, conversation, again)
        assert again.status == 200


@pytest.mark.asyncio
async def test_a_disconnect_during_a_pending_provider_read_cancels_the_run(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _serve(app_url, TextDelta("part"), "hang", **QUICK) as app:
        headers = await _demo_headers(app)
        conversation = await _new_conversation(app, headers)
        connection = Connection(_payload(), headers)
        task = asyncio.create_task(_call(app, conversation, connection))
        await asyncio.sleep(0.5)
        assert app.openai.calls == 1
        assert app.openai.closed == 0
        connection.disconnect()
        await task

        assert app.openai.closed == 1  # the provider stream was closed
        assert connection.terminal_events == []  # nobody is listening
        run_id = _run_id(connection)
        assert _run_row(migrator_url, run_id)[:3] == (
            "cancelled",
            "client_disconnected",
            True,
        )
        assert _messages(migrator_url, run_id)[-1] == (
            "assistant",
            "incomplete",
            2,
            "part",
        )
        # Possibly executed: settled as estimated, never released.
        assert _reservations(migrator_url, run_id) == [
            ("settled_estimated", "estimated_unconfirmed")
        ]
        assert app.checked_out() == 0
        assert not _leaked()


@pytest.mark.asyncio
async def test_blocked_sends_cannot_postpone_the_deadline_or_the_cleanup(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    """The client never reads. The provider is flooding; the bounded queue fills
    and the provider is no longer read; the deadline still ends the run."""
    async with _serve(app_url, "flood", **SHORT_DEADLINE) as app:
        headers = await _demo_headers(app)
        conversation = await _new_conversation(app, headers)
        connection = Connection(_payload(), headers, block_bodies=True)
        started = asyncio.get_running_loop().time()
        await _call(app, conversation, connection, limit=30.0)
        elapsed = asyncio.get_running_loop().time() - started

        assert connection.events == []  # the stalled client received nothing
        (run_id,) = [
            r[0] for r in _query(migrator_url, "SELECT id FROM aiel.chat_runs")
        ]
        assert _run_row(migrator_url, run_id)[:3] == (
            "failed",
            "deadline_exceeded",
            True,
        )
        assert _attempt_states(migrator_url, run_id)[0][1] == "finished"
        assert _reservations(migrator_url, run_id) == [
            ("settled_estimated", "estimated_unconfirmed")
        ]
        assert _usage_sources(migrator_url, run_id) == ["finalization"]
        assert app.openai.closed == 1
        assert app.checked_out() == 0
        assert not _leaked()
        # Deadline (2 s) + slack (1 s) + delivery grace (5 s), not the client's pace.
        assert elapsed < 12.0
        assert elapsed >= 2.0


@pytest.mark.asyncio
async def test_an_explicit_cancel_request_is_detected_and_announced_after_its_commit(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _serve(app_url, TextDelta("part"), "hang", **SHORT_DEADLINE) as app:
        headers = await _demo_headers(app)
        conversation = await _new_conversation(app, headers)
        connection = Connection(_payload(), headers)
        committed: list[tuple[Any, ...]] = []

        def on_body(body: bytes) -> None:
            if body.startswith(b"event: run.cancelled"):
                committed.append(_run_row(migrator_url, _run_id(connection)))

        connection.on_body = on_body
        task = asyncio.create_task(_call(app, conversation, connection))
        await asyncio.sleep(0.5)
        _execute(migrator_url, "UPDATE aiel.chat_runs SET cancel_requested_at = now()")
        await task

        assert connection.terminal_events == ["run.cancelled"]
        assert connection.events[-1]["data"]["code"] == "cancel_requested"
        assert committed == [("cancelled", "cancel_requested", True, True)]
        assert app.openai.closed == 1


# --- finalization ------------------------------------------------------------------


def _failing_usage(monkeypatch: pytest.MonkeyPatch, failures: int) -> list[int]:
    """Make the usage record fail ``failures`` times, inside transaction 2."""
    real = record_llm_usage
    calls: list[int] = []

    async def flaky(session: Any, record: Any) -> Any:
        calls.append(1)
        if len(calls) <= failures:
            raise OperationalError("INSERT", {}, Exception("connection lost"))
        return await real(session, record)

    monkeypatch.setattr("app.modules.conversations.execution.record_llm_usage", flaky)
    return calls


@pytest.mark.asyncio
async def test_a_failed_finalization_rolls_back_whole_and_is_retried_once(
    migrated: Config,
    app_url: SecretStr,
    migrator_url: SecretStr,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _failing_usage(monkeypatch, 1)
    async with _serve(app_url, AttemptFinished(_answer("final"))) as app:
        headers = await _demo_headers(app)
        conversation = await _new_conversation(app, headers)
        connection = Connection(_payload(), headers)
        await _call(app, conversation, connection)

        run_id = _run_id(connection)
        assert len(calls) == 2
        # The first transaction wrote the run, message and attempt before it
        # failed; none of it survived, so the retry could write them once.
        assert connection.terminal_events == ["run.completed"]
        assert _run_row(migrator_url, run_id)[:2] == ("completed", None)
        assert _messages(migrator_url, run_id) == [
            ("user", "complete", 1, "hello"),
            ("assistant", "complete", 2, "final"),
        ]
        assert _usage_sources(migrator_url, run_id) == ["finalization"]
        assert _reservations(migrator_url, run_id) == [("settled", "provider_reported")]


@pytest.mark.asyncio
async def test_a_finalization_that_fails_twice_leaves_the_run_for_recovery(
    migrated: Config,
    app_url: SecretStr,
    migrator_url: SecretStr,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _failing_usage(monkeypatch, 2)
    async with _serve(
        app_url, TextDelta("part"), AttemptFinished(_answer("final"))
    ) as app:
        headers = await _demo_headers(app)
        conversation = await _new_conversation(app, headers)
        connection = Connection(_payload(), headers)
        await _call(app, conversation, connection)

        run_id = _run_id(connection)
        assert len(calls) == 2
        assert connection.terminal_events == []  # no terminal event, ever
        assert connection.complete  # the stream is closed
        # Nothing of transaction 2 persisted: the run is still streaming.
        assert _run_row(migrator_url, run_id)[:3] == ("streaming", None, False)
        assert _messages(migrator_url, run_id) == [("user", "complete", 1, "hello")]
        assert _attempt_states(migrator_url, run_id) == [(1, "executing", None, None)]
        assert _usage_sources(migrator_url, run_id) == []
        assert _reservations(migrator_url, run_id) == [("reserved", None)]
        assert app.checked_out() == 0
        assert not _leaked()


@pytest.mark.asyncio
async def test_a_second_finalization_settles_and_records_nothing_twice(
    migrated: Config,
    app_url: SecretStr,
    migrator_url: SecretStr,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[tuple[Any, ...]] = []
    original = ChatExecutor._finalize_once

    async def spy(self: ChatExecutor, *args: Any) -> None:
        seen.append((self, *args))
        await original(self, *args)

    monkeypatch.setattr(ChatExecutor, "_finalize_once", spy)
    async with _serve(app_url, AttemptFinished(_answer("once"))) as app:
        headers = await _demo_headers(app)
        conversation = await _new_conversation(app, headers)
        connection = Connection(_payload(), headers)
        await _call(app, conversation, connection)
        run_id = _run_id(connection)
        before = (
            _run_row(migrator_url, run_id),
            _messages(migrator_url, run_id),
            _attempt_states(migrator_url, run_id),
            _reservations(migrator_url, run_id),
            _usage_sources(migrator_url, run_id),
            _counts(migrator_url),
        )
        windows = _query(
            migrator_url, "SELECT scope, settled_micro_usd FROM aiel.budget_windows"
        )

        # A late finalizer for the same attempt (a replay, or recovery's rival).
        (call,) = seen
        await original(*call)

        assert before == (
            _run_row(migrator_url, run_id),
            _messages(migrator_url, run_id),
            _attempt_states(migrator_url, run_id),
            _reservations(migrator_url, run_id),
            _usage_sources(migrator_url, run_id),
            _counts(migrator_url),
        )
        assert windows == _query(
            migrator_url, "SELECT scope, settled_micro_usd FROM aiel.budget_windows"
        )
        binding = call[4]  # the binding of the first finalization
        assert binding.finalized is not None
        assert not binding.finalized.won


# --- refusals before the stream ----------------------------------------------------


def _json_refusal(response: httpx.Response, status: int, code: str) -> dict[str, Any]:
    assert response.status_code == status
    assert response.headers["content-type"].startswith("application/json")
    body: dict[str, Any] = response.json()
    error: dict[str, Any] = body["error"]
    assert error["code"] == code
    return error


@pytest.mark.asyncio
async def test_ownership_and_unknown_conversations_are_refused_before_any_stream(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _serve(app_url, AttemptFinished(_answer())) as app:
        owner = await _demo_headers(app)
        other = await _demo_headers(app)
        conversation = await _new_conversation(app, owner)

        for headers, target in ((other, conversation), (owner, uuid.uuid4())):
            response = await app.client.post(
                f"{CONVERSATIONS}/{target}/runs", json=_payload(), headers=headers
            )
            _json_refusal(response, 404, "conversation_not_found")
        unauthenticated = await app.client.post(
            f"{CONVERSATIONS}/{conversation}/runs", json=_payload()
        )
        assert unauthenticated.status_code == 401
        assert app.openai.calls == 0
    assert _counts(migrator_url) == NOTHING


@pytest.mark.asyncio
async def test_idempotency_and_concurrency_are_decided_before_the_stream(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _serve(app_url, AttemptFinished(_answer()), **QUICK) as app:
        headers = await _demo_headers(app)
        conversation = await _new_conversation(app, headers)
        key = uuid.uuid4()
        first = await app.client.post(
            f"{CONVERSATIONS}/{conversation}/runs",
            json=_payload("hello", key),
            headers=headers,
        )
        assert first.status_code == 200
        assert first.headers["content-type"].startswith("text/event-stream")
        run_id = uuid.UUID(first.text.split('"run_id":"')[1].split('"')[0])
        assert first.text.count("event: run.completed") == 1
        after_first = _counts(migrator_url)

        same = await app.client.post(
            f"{CONVERSATIONS}/{conversation}/runs",
            json=_payload("hello", key),
            headers=headers,
        )
        error = _json_refusal(same, 409, "run_exists")
        assert error["run_id"] == str(run_id)
        different = await app.client.post(
            f"{CONVERSATIONS}/{conversation}/runs",
            json=_payload("something else", key),
            headers=headers,
        )
        _json_refusal(different, 422, "idempotency_key_reused")

        assert app.openai.calls == 1  # no second provider call
        assert _counts(migrator_url) == after_first  # nothing was written
        assert len(_usage_sources(migrator_url, run_id)) == 1


@pytest.mark.asyncio
async def test_a_second_run_in_the_same_conversation_is_refused_while_one_streams(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _serve(app_url, "hang", **QUICK) as app:
        headers = await _demo_headers(app)
        conversation = await _new_conversation(app, headers)
        first = Connection(_payload(), headers)
        task = asyncio.create_task(_call(app, conversation, first))
        await asyncio.sleep(0.4)
        second = await app.client.post(
            f"{CONVERSATIONS}/{conversation}/runs", json=_payload(), headers=headers
        )
        _json_refusal(second, 409, "run_in_progress")
        first.disconnect()
        await task
        assert app.openai.calls == 1


@pytest.mark.asyncio
async def test_provider_availability_and_budget_are_refused_before_the_stream(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    unconfigured = {Provider.ANTHROPIC: Script(Provider.ANTHROPIC)}
    async with _serve(app_url, adapters=unconfigured) as app:
        headers = await _demo_headers(app)
        conversation = await _new_conversation(app, headers)
        response = await app.client.post(
            f"{CONVERSATIONS}/{conversation}/runs", json=_payload(), headers=headers
        )
        _json_refusal(response, 503, "provider_not_configured")
    assert _counts(migrator_url) == NOTHING

    async with _serve(
        app_url,
        AttemptFinished(_answer()),
        llm_budget_demo_session_micro_usd=1,
    ) as app:
        headers = await _demo_headers(app)
        conversation = await _new_conversation(app, headers)
        response = await app.client.post(
            f"{CONVERSATIONS}/{conversation}/runs", json=_payload(), headers=headers
        )
        error = _json_refusal(response, 429, "budget_exceeded")
        assert error.get("retry_after") is not None
        assert "retry-after" in response.headers
        assert app.openai.calls == 0
    assert _counts(migrator_url)["runs"] == 0


@pytest.mark.asyncio
async def test_actual_http_validation_and_body_limits_refuse_before_any_write(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    echo = "echo-probe-3.8.3"
    async with _serve(
        app_url, AttemptFinished(_answer()), chat_max_request_bytes=4096
    ) as app:
        headers = await _demo_headers(app)
        conversation = await _new_conversation(app, headers)
        url = f"{CONVERSATIONS}/{conversation}/runs"

        # R9: nothing a server decides is accepted, at any nesting level.
        for body in (
            _payload(decision={"model_key": echo}),
            _payload(selection={"mode": "manual", "model_key": LUNA, "x": echo}),
            _payload(
                selection={
                    "mode": "automatic",
                    "policy": "rule.cost_first",
                    "routing": {"reason": echo},
                }
            ),
            _payload(owner=echo),
            _payload(selection={"mode": echo}),
        ):
            response = await app.client.post(url, json=body, headers=headers)
            _json_refusal(response, 422, "invalid_request")
            assert echo not in response.text

        # A declared length above the limit is refused before the body is read.
        declared = await app.client.post(
            url, content=b'{"message": "' + b"a" * 5000 + b'"}', headers=headers
        )
        _json_refusal(declared, 413, "request_too_large")

        # Chunked: no length is declared; counting stops the read at the limit.
        async def chunked() -> AsyncIterator[bytes]:
            yield b'{"message": "'
            for _ in range(20):
                yield b"a" * 1024

        chunked_response = await app.client.post(
            url,
            content=chunked(),
            headers={**headers, "Content-Type": "application/json"},
        )
        _json_refusal(chunked_response, 413, "request_too_large")

        # The per-kind message limit follows (demo: 2,048 bytes).
        too_long = await app.client.post(
            url, json=_payload("m" * 3000), headers=headers
        )
        _json_refusal(too_long, 413, "message_too_large")
        assert app.openai.calls == 0
    assert _counts(migrator_url) == NOTHING


# --- a real Uvicorn server: real sockets, real chunked bodies, real backpressure ------


@asynccontextmanager
async def _real_server(
    app_url: SecretStr, *steps: Any, **settings: Any
) -> AsyncIterator[tuple[int, Script, dict[str, str], uuid.UUID]]:
    """The application behind Uvicorn, with a demo session and a conversation."""
    openai = Script(Provider.OPENAI, *steps)
    configured = Settings(
        environment="test",
        database_url=app_url,
        **AUTH_SETTINGS,
        **{**BUDGETS, **settings},
    )
    application = create_app(
        configured,
        key_set_transport=KeySetServer(serving(KEY_SET)).transport(),
        llm_adapters={Provider.OPENAI: openai},
        model_registry=enabled_registry(),
    )
    async with serve_in_process(application) as port:
        base = f"http://127.0.0.1:{port}"
        async with httpx.AsyncClient(base_url=base) as client:
            created = await client.post(DEMO_SESSIONS)
            headers = {"Authorization": f"Demo {created.json()['token']}"}
            conversation = await client.post(CONVERSATIONS, headers=headers)
            conversation_id = uuid.UUID(conversation.json()["id"])
        yield port, openai, headers, conversation_id


async def _raw_request(
    port: int, conversation: uuid.UUID, headers: dict[str, str], body: dict[str, Any]
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """Send a run request over a real socket; the caller decides how to read."""
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    payload = json.dumps(body).encode()
    head = (
        f"POST {CONVERSATIONS}/{conversation}/runs HTTP/1.1\r\n"
        f"Host: 127.0.0.1:{port}\r\nContent-Type: application/json\r\n"
        f"Content-Length: {len(payload)}\r\n"
        + "".join(f"{k}: {v}\r\n" for k, v in headers.items())
        + "\r\n"
    )
    writer.write(head.encode() + payload)
    await writer.drain()
    return reader, writer


async def _until(condition: Callable[[], bool], seconds: float) -> bool:
    async with asyncio.timeout(seconds):
        while not condition():  # noqa: ASYNC110 - polls the database
            await asyncio.sleep(0.05)
    return True


@pytest.mark.asyncio
async def test_real_http_streams_chunked_limits_and_refusals(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _real_server(
        app_url,
        TextDelta("real "),
        AttemptFinished(_answer("real answer")),
        chat_max_request_bytes=4096,
    ) as (port, openai, headers, conversation):
        url = f"http://127.0.0.1:{port}{CONVERSATIONS}/{conversation}/runs"
        async with httpx.AsyncClient() as client:
            # A real chunked request (no Content-Length) over the limit.
            async def chunked() -> AsyncIterator[bytes]:
                yield b'{"message": "'
                for _ in range(16):
                    yield b"a" * 1024

            refused = await client.post(
                url,
                content=chunked(),
                headers={**headers, "Content-Type": "application/json"},
            )
            _json_refusal(refused, 413, "request_too_large")
            # R9 over real HTTP: a server-decided field is refused, nothing echoed.
            extra = await client.post(
                url,
                json=_payload(routing={"model_key": "echo-probe-real"}),
                headers=headers,
            )
            _json_refusal(extra, 422, "invalid_request")
            assert "echo-probe-real" not in extra.text
            assert _counts(migrator_url) == NOTHING

            # A valid request streams real server-sent events.
            async with client.stream(
                "POST", url, json=_payload(), headers=headers
            ) as response:
                assert response.status_code == 200
                assert response.headers["content-type"].startswith("text/event-stream")
                assert response.headers["cache-control"] == "no-store"
                lines = [line async for line in response.aiter_lines()]
        kinds = [
            line.removeprefix("event: ") for line in lines if line.startswith("event:")
        ]
        assert kinds == ["run.started", "message.delta", "run.completed"]
        assert openai.calls == 1
    assert _counts(migrator_url)["messages"] == 2


@pytest.mark.asyncio
async def test_real_socket_backpressure_cannot_postpone_the_deadline(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    """The client sends a request and never reads: the kernel's buffers fill and
    ``send`` blocks. The run is still ended at its deadline, persisted, cleaned up."""
    async with _real_server(app_url, "flood", **SHORT_DEADLINE) as (
        port,
        openai,
        headers,
        conversation,
    ):
        _, writer = await _raw_request(port, conversation, headers, _payload())
        try:
            await _until(
                lambda: bool(_query(migrator_url, "SELECT 1 FROM aiel.chat_runs")), 5
            )
            started = asyncio.get_running_loop().time()
            await _until(
                lambda: (
                    _query(migrator_url, "SELECT status FROM aiel.chat_runs")[0][0]
                    == "failed"
                ),
                20,
            )
            elapsed = asyncio.get_running_loop().time() - started
        finally:
            writer.close()
        (run,) = _query(
            migrator_url,
            "SELECT id, terminal_code FROM aiel.chat_runs",
        )
        assert run[1] == "deadline_exceeded"
        assert elapsed < 12.0
        assert _reservations(migrator_url, run[0]) == [
            ("settled_estimated", "estimated_unconfirmed")
        ]
        await _until(lambda: openai.closed == 1, 5)


@pytest.mark.asyncio
async def test_a_real_client_disconnect_cancels_the_run_and_closes_the_provider(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _real_server(app_url, TextDelta("part"), "hang", **QUICK) as (
        port,
        openai,
        headers,
        conversation,
    ):
        reader, writer = await _raw_request(port, conversation, headers, _payload())
        seen = b""
        async with asyncio.timeout(10):
            while b"message.delta" not in seen:
                seen += await reader.read(4096)
        assert b"HTTP/1.1 200" in seen
        assert openai.closed == 0  # the provider read is pending
        writer.close()
        await writer.wait_closed()

        await _until(
            lambda: (
                _query(migrator_url, "SELECT status FROM aiel.chat_runs")[0][0]
                == "cancelled"
            ),
            10,
        )
        (run,) = _query(migrator_url, "SELECT id, terminal_code FROM aiel.chat_runs")
        assert run[1] == "client_disconnected"
        await _until(lambda: openai.closed == 1, 5)
        assert _messages(migrator_url, run[0])[-1] == (
            "assistant",
            "incomplete",
            2,
            "part",
        )


# =====================================================================================
# Task 3.8.3 fix: cancellation, claim and retry lifecycle, supervision
# =====================================================================================


def _after_admission(
    monkeypatch: pytest.MonkeyPatch, action: Callable[[AdmittedRun], None]
) -> None:
    """Run ``action`` between admission and execution (a race, made deterministic)."""
    original = ChatRunAdmission.admit

    async def wrapped(self: ChatRunAdmission, *args: Any, **kwargs: Any) -> AdmittedRun:
        admitted = await original(self, *args, **kwargs)
        action(admitted)
        return admitted

    monkeypatch.setattr(ChatRunAdmission, "admit", wrapped)


def _all_attempts(url: SecretStr, run_id: uuid.UUID) -> list[tuple[Any, ...]]:
    return _attempt_states(url, run_id)


def _only_run(url: SecretStr) -> uuid.UUID:
    (row,) = _query(url, "SELECT id FROM aiel.chat_runs")
    return uuid.UUID(str(row[0]))


@pytest.mark.asyncio
async def test_an_attempt_expired_before_the_claim_closes_run_and_releases_it(
    migrated: Config,
    app_url: SecretStr,
    migrator_url: SecretStr,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _after_admission(
        monkeypatch,
        lambda run: _execute(
            migrator_url,
            "UPDATE aiel.chat_attempts SET deadline_at = created_at + "
            "interval '1 millisecond' WHERE run_id = :run",
            run=run.run_id,
        ),
    )
    async with _serve(app_url, AttemptFinished(_answer())) as app:
        headers = await _demo_headers(app)
        conversation = await _new_conversation(app, headers)
        connection = Connection(_payload(), headers)
        await _call(app, conversation, connection)

        run_id = _only_run(migrator_url)
        assert app.openai.calls == 0  # nothing was sent
        # Terminal at once: no stale recovery is needed for an ordinary expiry.
        assert _run_row(migrator_url, run_id)[:3] == (
            "failed",
            "deadline_exceeded",
            True,
        )
        assert connection.terminal_events == ["run.failed"]
        assert _attempt_states(migrator_url, run_id) == [
            (1, "finished", "cancelled", None)
        ]
        assert _reservations(migrator_url, run_id) == [("released", None)]
        assert _usage_sources(migrator_url, run_id) == ["finalization"]
        assert _messages(migrator_url, run_id) == [("user", "complete", 1, "hello")]
        assert app.checked_out() == 0
        assert not _leaked()


@pytest.mark.asyncio
async def test_a_claim_for_a_terminal_run_is_refused_and_settles_once(
    migrated: Config,
    app_url: SecretStr,
    migrator_url: SecretStr,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _after_admission(
        monkeypatch,
        lambda run: _execute(
            migrator_url,
            "UPDATE aiel.chat_runs SET status = 'failed', terminal_code = "
            "'interrupted', finished_at = now() WHERE id = :run",
            run=run.run_id,
        ),
    )
    async with _serve(app_url, AttemptFinished(_answer())) as app:
        headers = await _demo_headers(app)
        conversation = await _new_conversation(app, headers)
        connection = Connection(_payload(), headers)
        await _call(app, conversation, connection)

        run_id = _only_run(migrator_url)
        assert app.openai.calls == 0  # a terminal run is never executed
        # The other writer's outcome stands; nothing is announced or rewritten.
        assert _run_row(migrator_url, run_id)[:2] == ("failed", "interrupted")
        assert connection.terminal_events == []
        assert _messages(migrator_url, run_id) == [("user", "complete", 1, "hello")]
        # The never-claimed attempt is closed and released exactly once.
        assert _attempt_states(migrator_url, run_id) == [
            (1, "finished", "cancelled", None)
        ]
        assert _reservations(migrator_url, run_id) == [("released", None)]
        assert _usage_sources(migrator_url, run_id) == ["finalization"]


@pytest.mark.asyncio
async def test_the_claim_rejects_another_runs_attempt_and_a_terminal_run(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    principal = _demo()
    conversation = _conversation(migrator_url, principal)
    async with _harness(app_url) as h:
        admitted = await h.runs.admit(principal, conversation, _submission())
        factory = h.database.session_factory

        async def claim(run_id: uuid.UUID) -> Any:
            async with factory() as session, session.begin():
                return await claim_attempt_for_run(
                    session, run_id, admitted.attempt.attempt_id
                )

        assert await claim(uuid.uuid4()) is None  # mismatched run
        assert _attempt_states(migrator_url, admitted.run_id) == [
            (1, "authorized", None, None)
        ]
        _execute(
            migrator_url,
            "UPDATE aiel.chat_runs SET status = 'cancelled', terminal_code = "
            "'cancel_requested', finished_at = now()",
        )
        assert await claim(admitted.run_id) is None  # terminal run
        assert _attempt_states(migrator_url, admitted.run_id) == [
            (1, "authorized", None, None)
        ]


@pytest.mark.asyncio
async def test_a_cancellation_during_the_claim_is_resolved_from_durable_state(
    migrated: Config,
    app_url: SecretStr,
    migrator_url: SecretStr,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real = claim_attempt_for_run
    committed: list[int] = []

    async def slow(*args: Any, **kwargs: Any) -> Any:
        claimed = await real(*args, **kwargs)
        committed.append(1)
        await asyncio.sleep(1.0)  # the client leaves while the claim is open
        return claimed

    monkeypatch.setattr(
        "app.modules.conversations.execution.claim_attempt_for_run", slow
    )
    async with _serve(app_url, AttemptFinished(_answer())) as app:
        headers = await _demo_headers(app)
        conversation = await _new_conversation(app, headers)
        connection = Connection(_payload(), headers)
        task = asyncio.create_task(_call(app, conversation, connection))
        await asyncio.sleep(0.4)
        connection.disconnect()
        await task

        run_id = _only_run(migrator_url)
        assert committed == [1]
        assert app.openai.calls == 0  # claimed, but never sent
        assert _run_row(migrator_url, run_id)[:3] == (
            "cancelled",
            "client_disconnected",
            True,
        )
        # The claim committed; the attempt is finalized as not sent: released,
        # accounted once, never settled as executed.
        assert _attempt_states(migrator_url, run_id) == [
            (1, "finished", "cancelled", None)
        ]
        assert _reservations(migrator_url, run_id) == [("released", None)]
        assert _usage_sources(migrator_url, run_id) == ["finalization"]
        assert not _leaked()


@pytest.mark.asyncio
async def test_a_failed_claim_whose_commit_is_unknown_is_closed_from_durable_state(
    migrated: Config,
    app_url: SecretStr,
    migrator_url: SecretStr,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real = claim_attempt_for_run

    async def broken(*args: Any, **kwargs: Any) -> Any:
        await real(*args, **kwargs)
        raise OperationalError("UPDATE", {}, Exception("connection lost"))

    monkeypatch.setattr(
        "app.modules.conversations.execution.claim_attempt_for_run", broken
    )
    async with _serve(app_url, AttemptFinished(_answer())) as app:
        headers = await _demo_headers(app)
        conversation = await _new_conversation(app, headers)
        connection = Connection(_payload(), headers)
        await _call(app, conversation, connection)

        run_id = _only_run(migrator_url)
        assert app.openai.calls == 0
        # The failed transaction rolled back: still authorized, so closed unclaimed.
        assert _run_row(migrator_url, run_id)[:2] == ("failed", "interrupted")
        assert connection.terminal_events == ["run.failed"]
        assert _attempt_states(migrator_url, run_id) == [
            (1, "finished", "cancelled", None)
        ]
        assert _reservations(migrator_url, run_id) == [("released", None)]


def _retry_writes(
    monkeypatch: pytest.MonkeyPatch,
    behave: Callable[[Callable[[], Any]], Any],
) -> None:
    """Intercept only the retry's attempt write (``consume_quota=False``)."""
    original = ChatExecutor._write_attempt

    async def wrapped(
        self: ChatExecutor, principal: Any, attempt: Any, **kw: Any
    ) -> None:
        if kw.get("consume_quota", True):
            await original(self, principal, attempt, **kw)
            return
        await behave(lambda: original(self, principal, attempt, **kw))

    monkeypatch.setattr(ChatExecutor, "_write_attempt", wrapped)


@pytest.mark.asyncio
async def test_a_retry_that_cannot_be_admitted_terminalizes_the_run_once(
    migrated: Config,
    app_url: SecretStr,
    migrator_url: SecretStr,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def refuse(write: Callable[[], Any]) -> None:
        raise BudgetExceededError(
            cast(Any, None), cast(Any, ("demo_session", uuid.uuid4())), 5
        )

    _retry_writes(monkeypatch, refuse)
    scripted = Scripted(Provider.OPENAI, _connect_failed(), _answer())
    async with _serve(app_url, adapters={Provider.OPENAI: scripted}) as app:
        headers = await _demo_headers(app)
        conversation = await _new_conversation(app, headers)
        connection = Connection(_payload(), headers)
        await _call(app, conversation, connection)

        run_id = _only_run(migrator_url)
        assert scripted.calls == 1
        assert _run_row(migrator_url, run_id)[:3] == ("failed", "budget_exceeded", True)
        assert connection.terminal_events == ["run.failed"]
        # The first attempt was settled by its own transaction, once.
        assert _attempt_states(migrator_url, run_id) == [
            (1, "finished", "failed", "provider_connection_failed")
        ]
        assert _reservations(migrator_url, run_id) == [("released", None)]
        assert _usage_sources(migrator_url, run_id) == ["finalization"]


@pytest.mark.asyncio
async def test_a_retry_write_with_an_unknown_commit_is_closed_from_durable_state(
    migrated: Config,
    app_url: SecretStr,
    migrator_url: SecretStr,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def commit_then_fail(write: Callable[[], Any]) -> None:
        await write()  # the retry's attempt and reservation are committed
        raise OperationalError("COMMIT", {}, Exception("connection lost"))

    _retry_writes(monkeypatch, commit_then_fail)
    scripted = Scripted(Provider.OPENAI, _connect_failed(), _answer())
    async with _serve(app_url, adapters={Provider.OPENAI: scripted}) as app:
        headers = await _demo_headers(app)
        conversation = await _new_conversation(app, headers)
        connection = Connection(_payload(), headers)
        await _call(app, conversation, connection)

        run_id = _only_run(migrator_url)
        assert scripted.calls == 1  # the second attempt was never sent
        assert _run_row(migrator_url, run_id)[:2] == (
            "failed",
            "provider_connection_failed",
        )
        assert connection.terminal_events == ["run.failed"]
        assert _attempt_states(migrator_url, run_id) == [
            (1, "finished", "failed", "provider_connection_failed"),
            (2, "finished", "cancelled", None),
        ]
        assert _reservations(migrator_url, run_id) == [
            ("released", None),
            ("released", None),
        ]
        assert _usage_sources(migrator_url, run_id) == ["finalization", "finalization"]


@pytest.mark.asyncio
async def test_a_cancellation_between_attempts_closes_the_run_and_the_new_attempt(
    migrated: Config,
    app_url: SecretStr,
    migrator_url: SecretStr,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def write_then_linger(write: Callable[[], Any]) -> None:
        await write()
        await asyncio.sleep(1.0)  # the client leaves while the retry is admitted

    _retry_writes(monkeypatch, write_then_linger)
    scripted = Scripted(Provider.OPENAI, _connect_failed(), _answer())
    async with _serve(app_url, adapters={Provider.OPENAI: scripted}) as app:
        headers = await _demo_headers(app)
        conversation = await _new_conversation(app, headers)
        connection = Connection(_payload(), headers)
        task = asyncio.create_task(_call(app, conversation, connection))
        await asyncio.sleep(0.4)
        connection.disconnect()
        await task

        run_id = _only_run(migrator_url)
        assert scripted.calls == 1
        assert _run_row(migrator_url, run_id)[:3] == (
            "cancelled",
            "client_disconnected",
            True,
        )
        assert _attempt_states(migrator_url, run_id) == [
            (1, "finished", "failed", "provider_connection_failed"),
            (2, "finished", "cancelled", None),
        ]
        assert _reservations(migrator_url, run_id) == [
            ("released", None),
            ("released", None),
        ]
        assert not _leaked()


@pytest.mark.asyncio
async def test_a_single_huge_delta_keeps_the_partial_message_bounded(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _serve(
        app_url, TextDelta("é" * 300_000), AttemptFinished(_failed())
    ) as app:
        headers = await _demo_headers(app)
        conversation = await _new_conversation(app, headers)
        connection = Connection(_payload(), headers)
        await _call(app, conversation, connection)

        run_id = _only_run(migrator_url)
        (message,) = [m for m in _messages(migrator_url, run_id) if m[0] == "assistant"]
        assert message[1] == "incomplete"
        assert len(message[3]) == 65_536  # the characters kept: below the byte limit
        assert len(message[3].encode()) <= 262_144
        # The stream delivered the whole text in bounded deltas.
        deltas = [e for e in connection.events if e["event"] == "message.delta"]
        assert max(len(d["data"]["text"]) for d in deltas) <= 4_096


@pytest.mark.asyncio
async def test_blocked_response_headers_cannot_postpone_the_deadline(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _serve(app_url, "hang", **SHORT_DEADLINE) as app:
        headers = await _demo_headers(app)
        conversation = await _new_conversation(app, headers)
        connection = Connection(_payload(), headers, block_start=True)
        started = asyncio.get_running_loop().time()
        await _call(app, conversation, connection, limit=30.0)
        elapsed = asyncio.get_running_loop().time() - started

        run_id = _only_run(migrator_url)
        assert connection.messages == []  # the client never accepted the headers
        assert _run_row(migrator_url, run_id)[:3] == (
            "failed",
            "deadline_exceeded",
            True,
        )
        assert app.openai.closed == 1
        assert elapsed < 12.0
        assert app.checked_out() == 0
        assert not _leaked()


# =====================================================================================
# Task 3.8.4: run status, cancellation, stale-run recovery and its triggers
# =====================================================================================

STATUS = "/api/v1/chat/runs/{}"
CANCEL = "/api/v1/chat/runs/{}/cancel"
STALE_ATTEMPT = (
    "UPDATE aiel.chat_attempts SET created_at = now() - interval '1 hour', "
    "deadline_at = now() - interval '10 minutes'{claimed} WHERE run_id = :run"
)


def _make_stale(
    url: SecretStr,
    run_id: uuid.UUID,
    *,
    heartbeat: str | None = None,
    deadline: str = "10 minutes",
) -> None:
    """Backdate a run (and its attempts) as the table owner.

    ``deadline`` is how long ago the deadline passed; ``heartbeat`` an interval
    ago, or None for a run that never started.
    """
    _execute(
        url,
        "UPDATE aiel.chat_attempts SET created_at = now() - interval '1 hour', "
        "deadline_at = now() - CAST(:deadline AS interval), "
        "claimed_at = CASE WHEN state = 'executing' THEN now() - interval '1 hour' "
        "END WHERE run_id = :run",
        run=run_id,
        deadline=deadline,
    )
    _execute(
        url,
        "UPDATE aiel.chat_runs SET admitted_at = now() - interval '1 hour', "
        "deadline_at = now() - CAST(:deadline AS interval), "
        "heartbeat_at = CASE WHEN CAST(:beat AS text) IS NULL THEN NULL "
        "ELSE now() - CAST(:beat AS interval) END WHERE id = :run",
        run=run_id,
        deadline=deadline,
        beat=heartbeat,
    )


async def _admit_and_claim(
    h: _Harness, principal: Any, conversation: uuid.UUID, *, claim: bool
) -> Any:
    admitted = await h.runs.admit(principal, conversation, _submission())
    if claim:
        binding = RunBinding(
            admitted.run_id, conversation, admitted.context_through_position + 2
        )
        await h.executor._claim(admitted.attempt, binding)
    return admitted


# --- status ------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_status_is_the_persisted_record_with_final_message_and_usage(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _serve(
        app_url, TextDelta("hi"), AttemptFinished(_answer("final answer"))
    ) as app:
        for headers in (
            await _demo_headers(app),
            {"Authorization": f"Bearer {sign(valid_claims(sub='auth0|status'))}"},
        ):
            conversation = await _new_conversation(app, headers)
            connection = Connection(_payload(), headers)
            await _call(app, conversation, connection)
            run_id = _run_id(connection)

            response = await app.client.get(STATUS.format(run_id), headers=headers)

            assert response.status_code == 200
            assert response.headers["cache-control"] == "no-store"
            body = response.json()
            assert body["id"] == str(run_id)
            assert body["conversation_id"] == str(conversation)
            assert (body["status"], body["terminal_code"]) == ("completed", None)
            assert body["message"]["content"] == "final answer"
            assert body["message"]["status"] == "complete"
            assert body["decision"] == {
                "mode": "manual",
                "requested_model_key": LUNA,
                "policy": None,
                "reason": "manual_selection",
                "model_key": LUNA,
            }
            assert body["usage"] == {
                "usage_basis": "provider_reported",
                "input_tokens": 10,
                "cached_input_tokens": 0,
                "output_tokens": 5,
                "reasoning_tokens": 0,
            }
            assert body["cost_exceeded_reservation"] is False
            assert body["cancel_requested"] is False
            assert body["finished_at"] is not None
            # No budget, price, estimate or ledger detail is exposed.
            assert not {"reserved_micro_usd", "charge_micro_usd"} & set(body)


@pytest.mark.asyncio
async def test_unknown_and_foreign_runs_are_the_same_404(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _serve(app_url, AttemptFinished(_answer())) as app:
        owner = await _demo_headers(app)
        other = await _demo_headers(app)
        private = {"Authorization": f"Bearer {sign(valid_claims(sub='auth0|other'))}"}
        conversation = await _new_conversation(app, owner)
        connection = Connection(_payload(), owner)
        await _call(app, conversation, connection)
        run_id = _run_id(connection)

        responses = [
            await app.client.get(STATUS.format(target), headers=headers)
            for target, headers in (
                (run_id, other),  # another demo session
                (run_id, private),  # a private user
                (uuid.uuid4(), owner),  # unknown
            )
        ]
        cancels = [
            await app.client.post(CANCEL.format(target), headers=headers)
            for target, headers in (
                (run_id, other),
                (run_id, private),
                (uuid.uuid4(), owner),
            )
        ]

        for response in (*responses, *cancels):
            assert response.status_code == 404
            assert response.json() == {
                "error": {"code": "run_not_found", "message": "The run does not exist."}
            }
        assert _run_row(migrator_url, run_id)[:2] == ("completed", None)
        assert _query(
            migrator_url, "SELECT cancel_requested_at FROM aiel.chat_runs"
        ) == [(None,)]


@pytest.mark.asyncio
async def test_missing_and_partial_usage_are_reported_as_unknown_not_zero(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    partial = AttemptOutcome(
        status=OutcomeStatus.FAILED,
        execution=ExecutionEvidence.POSSIBLY_EXECUTED,
        usage_basis=UsageBasis.PARTIAL,
        usage=TokenUsage(
            input_tokens=7,
            cached_input_tokens=0,
            cache_write_tokens=0,
            cache_write_extended_tokens=0,
            output_tokens=1,
            reasoning_tokens=0,
        ),
        error_code=ProviderErrorCode.STREAM_INTERRUPTED,
    )
    async with _serve(app_url, AttemptFinished(_failed())) as app:
        headers = await _demo_headers(app)
        conversation = await _new_conversation(app, headers)
        connection = Connection(_payload(), headers)
        await _call(app, conversation, connection)
        missing = (
            await app.client.get(STATUS.format(_run_id(connection)), headers=headers)
        ).json()
    assert missing["status"] == "failed"
    assert missing["usage"] == {
        "usage_basis": "missing",
        "input_tokens": None,
        "cached_input_tokens": None,
        "output_tokens": None,
        "reasoning_tokens": None,
    }
    async with _serve(app_url, AttemptFinished(partial)) as app:
        headers = await _demo_headers(app)
        conversation = await _new_conversation(app, headers)
        connection = Connection(_payload(), headers)
        await _call(app, conversation, connection)
        seen = (
            await app.client.get(STATUS.format(_run_id(connection)), headers=headers)
        ).json()
    assert seen["usage"]["usage_basis"] == "partial"
    assert seen["usage"]["input_tokens"] == 7


@pytest.mark.asyncio
async def test_a_run_that_has_not_recorded_usage_reports_none(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _serve(app_url, "hang", **QUICK) as app:
        headers = await _demo_headers(app)
        conversation = await _new_conversation(app, headers)
        connection = Connection(_payload(), headers)
        task = asyncio.create_task(_call(app, conversation, connection))
        await asyncio.sleep(0.5)
        live = (
            await app.client.get(STATUS.format(_run_id(connection)), headers=headers)
        ).json()
        connection.disconnect()
        await task

    assert live["status"] == "streaming"
    assert live["usage"] is None  # nothing recorded yet: not zero, not invented
    assert live["message"] is None
    assert live["cost_exceeded_reservation"] is False
    assert live["finished_at"] is None


@pytest.mark.asyncio
async def test_a_charge_above_the_reservation_sets_the_indicator(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    huge = dataclasses.replace(
        _answer("expensive"),
        usage=TokenUsage(
            input_tokens=900_000_000,
            cached_input_tokens=0,
            cache_write_tokens=0,
            cache_write_extended_tokens=0,
            output_tokens=900_000_000,
            reasoning_tokens=0,
        ),
    )
    async with _serve(app_url, AttemptFinished(huge)) as app:
        headers = await _demo_headers(app)
        conversation = await _new_conversation(app, headers)
        connection = Connection(_payload(), headers)
        await _call(app, conversation, connection)
        body = (
            await app.client.get(STATUS.format(_run_id(connection)), headers=headers)
        ).json()

    assert body["status"] == "completed"
    assert body["cost_exceeded_reservation"] is True


@pytest.mark.asyncio
async def test_a_failed_run_reports_its_code_and_partial_message(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _serve(app_url, TextDelta("par"), AttemptFinished(_failed())) as app:
        headers = await _demo_headers(app)
        conversation = await _new_conversation(app, headers)
        connection = Connection(_payload(), headers)
        await _call(app, conversation, connection)
        body = (
            await app.client.get(STATUS.format(_run_id(connection)), headers=headers)
        ).json()

    assert (body["status"], body["terminal_code"]) == ("failed", "provider_error")
    assert (body["message"]["status"], body["message"]["content"]) == (
        "incomplete",
        "par",
    )


# --- cancellation ------------------------------------------------------------------


@pytest.mark.asyncio
async def test_cancel_is_idempotent_set_once_and_settles_nothing(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _serve(app_url, "hang", **QUICK) as app:
        headers = await _demo_headers(app)
        conversation = await _new_conversation(app, headers)
        connection = Connection(_payload(), headers)
        task = asyncio.create_task(_call(app, conversation, connection))
        await asyncio.sleep(0.4)
        run_id = _run_id(connection)
        before = _reservations(migrator_url, run_id)

        first = await app.client.post(CANCEL.format(run_id), headers=headers)
        stamp = _query(migrator_url, "SELECT cancel_requested_at FROM aiel.chat_runs")
        second = await app.client.post(CANCEL.format(run_id), headers=headers)

        assert first.status_code == second.status_code == 202
        assert first.json()["cancel_requested"] is True
        assert first.json()["status"] in ("admitted", "streaming")
        assert stamp[0][0] is not None
        # Repeated cancellation does not move the timestamp.
        assert stamp == _query(
            migrator_url, "SELECT cancel_requested_at FROM aiel.chat_runs"
        )
        assert before == [("reserved", None)]  # the handler settled nothing
        await task  # the executing task saw the flag and cancelled the run

        assert connection.terminal_events == ["run.cancelled"]
        assert connection.events[-1]["data"]["code"] == "cancel_requested"
        assert _run_row(migrator_url, run_id)[:2] == ("cancelled", "cancel_requested")


@pytest.mark.asyncio
async def test_concurrent_cancellation_is_harmless(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _serve(app_url, "hang", **SHORT_DEADLINE) as app:
        headers = await _demo_headers(app)
        conversation = await _new_conversation(app, headers)
        connection = Connection(_payload(), headers)
        task = asyncio.create_task(_call(app, conversation, connection))
        await asyncio.sleep(0.4)
        run_id = _run_id(connection)

        responses = await asyncio.gather(
            *(app.client.post(CANCEL.format(run_id), headers=headers) for _ in range(8))
        )
        await task

    assert {r.status_code for r in responses} == {202}
    assert _run_row(migrator_url, run_id)[:2] == ("cancelled", "cancel_requested")
    assert connection.terminal_events == ["run.cancelled"]
    assert len(_usage_sources(migrator_url, run_id)) == 1  # accounted once


@pytest.mark.asyncio
async def test_cancel_after_completion_changes_nothing(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _serve(app_url, AttemptFinished(_answer("done"))) as app:
        headers = await _demo_headers(app)
        conversation = await _new_conversation(app, headers)
        connection = Connection(_payload(), headers)
        await _call(app, conversation, connection)
        run_id = _run_id(connection)
        before = (
            _run_row(migrator_url, run_id),
            _messages(migrator_url, run_id),
            _reservations(migrator_url, run_id),
            _usage_sources(migrator_url, run_id),
        )

        response = await app.client.post(CANCEL.format(run_id), headers=headers)

        assert response.status_code == 202
        assert response.json() == {
            "run_id": str(run_id),
            "status": "completed",
            "cancel_requested": False,
        }
        assert before == (
            _run_row(migrator_url, run_id),
            _messages(migrator_url, run_id),
            _reservations(migrator_url, run_id),
            _usage_sources(migrator_url, run_id),
        )
        assert _query(
            migrator_url, "SELECT cancel_requested_at FROM aiel.chat_runs"
        ) == [(None,)]


# --- recovery ----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_stale_run_that_never_started_is_failed_and_its_reservation_released(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    principal = _demo()
    conversation = _conversation(migrator_url, principal)
    async with _harness(app_url) as h:
        admitted = await _admit_and_claim(h, principal, conversation, claim=False)
        _make_stale(migrator_url, admitted.run_id, heartbeat=None)  # null heartbeat

        report = await h.executor.recover_runs()

    assert (report.runs, report.released, report.recovered) == (1, 1, 0)
    assert _run_row(migrator_url, admitted.run_id)[:3] == (
        "failed",
        "interrupted",
        True,
    )
    assert _attempt_states(migrator_url, admitted.run_id) == [
        (1, "finished", "expired", None)
    ]
    assert _reservations(migrator_url, admitted.run_id) == [("released", None)]
    # Never an invented message or usage.
    assert _messages(migrator_url, admitted.run_id) == [
        ("user", "complete", 1, "hello")
    ]
    assert _usage_sources(migrator_url, admitted.run_id) == []


@pytest.mark.asyncio
async def test_a_stale_streaming_run_settles_its_possibly_executed_attempt(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    principal = _demo()
    conversation = _conversation(migrator_url, principal)
    silent = Scripted(Provider.OPENAI, _answer())
    async with _harness(app_url, adapters={Provider.OPENAI: silent}) as h:
        admitted = await _admit_and_claim(h, principal, conversation, claim=True)
        _make_stale(migrator_url, admitted.run_id, heartbeat="5 minutes")

        report = await h.executor.recover_runs()

    assert (report.runs, report.released, report.recovered) == (1, 0, 1)
    run_id = admitted.run_id
    assert _run_row(migrator_url, run_id)[:2] == ("failed", "interrupted")
    assert _attempt_states(migrator_url, run_id) == [(1, "finished", "recovered", None)]
    assert _reservations(migrator_url, run_id) == [
        ("settled_estimated", "estimated_unconfirmed")
    ]
    assert _usage_sources(migrator_url, run_id) == ["recovery"]
    assert _messages(migrator_url, run_id) == [("user", "complete", 1, "hello")]
    # Recovery never contacts a provider.
    assert silent.calls == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("claim", "heartbeat", "deadline"),
    [
        (True, "10 seconds", "10 minutes"),  # a fresh heartbeat
        (True, "30 seconds", "10 minutes"),  # still inside the 60 seconds
        (True, "5 minutes", "4 minutes"),  # deadline not yet 5 minutes past
        (False, None, "4 minutes"),  # never started, deadline not 5 minutes past
        (True, "5 minutes", "-1 minutes"),  # deadline still in the future
    ],
)
async def test_runs_that_are_not_stale_are_left_alone(
    migrated: Config,
    app_url: SecretStr,
    migrator_url: SecretStr,
    claim: bool,
    heartbeat: str | None,
    deadline: str,
) -> None:
    principal = _demo()
    conversation = _conversation(migrator_url, principal)
    async with _harness(app_url) as h:
        admitted = await _admit_and_claim(h, principal, conversation, claim=claim)
        _make_stale(
            migrator_url, admitted.run_id, heartbeat=heartbeat, deadline=deadline
        )
        before = (
            _run_row(migrator_url, admitted.run_id),
            _attempt_states(migrator_url, admitted.run_id),
            _reservations(migrator_url, admitted.run_id),
        )

        report = await h.executor.recover_runs()

    assert report.runs == 0
    assert before == (
        _run_row(migrator_url, admitted.run_id),
        _attempt_states(migrator_url, admitted.run_id),
        _reservations(migrator_url, admitted.run_id),
    )


@pytest.mark.asyncio
async def test_a_terminal_run_is_never_recovered(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    principal = _demo()
    conversation = _conversation(migrator_url, principal)
    async with _harness(app_url) as h:
        admitted = await _admit_and_claim(h, principal, conversation, claim=True)
        _make_stale(migrator_url, admitted.run_id, heartbeat="5 minutes")
        _execute(
            migrator_url,
            "UPDATE aiel.chat_runs SET status = 'completed', finished_at = now()",
        )

        report = await h.executor.recover_runs()

    assert report.runs == 0
    assert _run_row(migrator_url, admitted.run_id)[:2] == ("completed", None)
    assert _attempt_states(migrator_url, admitted.run_id) == [
        (1, "executing", None, None)
    ]


@pytest.mark.asyncio
async def test_a_run_that_crashed_between_attempts_is_closed_without_new_accounting(
    migrated: Config,
    app_url: SecretStr,
    migrator_url: SecretStr,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def hang(write: Callable[[], Any]) -> None:
        # The process "stalls" while admitting the retry, long enough to go stale,
        # and the write then fails without having committed anything.
        await asyncio.sleep(1.5)
        raise OperationalError("INSERT", {}, Exception("connection lost"))

    _retry_writes(monkeypatch, hang)
    principal = _demo()
    conversation = _conversation(migrator_url, principal)
    scripted = Scripted(Provider.OPENAI, _connect_failed(), _answer())
    async with _harness(app_url, adapters={Provider.OPENAI: scripted}) as h:
        admitted = await h.runs.admit(principal, conversation, _submission())
        binding = RunBinding(admitted.run_id, conversation, 2)

        async def run() -> None:
            async for _ in h.executor.execute(
                principal, admitted.attempt, admitted.request, binding=binding
            ):
                pass

        task = asyncio.create_task(run())
        await _until(
            lambda: _attempt_states(migrator_url, admitted.run_id)[0][1] == "finished",
            5,
        )
        before = (
            _attempt_states(migrator_url, admitted.run_id),
            _reservations(migrator_url, admitted.run_id),
            _usage_sources(migrator_url, admitted.run_id),
        )
        _make_stale(migrator_url, admitted.run_id, heartbeat="5 minutes")

        report = await h.executor.recover_runs()

        assert (report.runs, report.released, report.recovered) == (1, 0, 0)
        assert _run_row(migrator_url, admitted.run_id)[:2] == ("failed", "interrupted")
        assert before == (
            _attempt_states(migrator_url, admitted.run_id),
            _reservations(migrator_url, admitted.run_id),
            _usage_sources(migrator_url, admitted.run_id),
        )
        assert _messages(migrator_url, admitted.run_id) == [
            ("user", "complete", 1, "hello")
        ]
        await task  # its late work finds the run terminal and changes nothing
        assert before == (
            _attempt_states(migrator_url, admitted.run_id),
            _reservations(migrator_url, admitted.run_id),
            _usage_sources(migrator_url, admitted.run_id),
        )
        assert _run_row(migrator_url, admitted.run_id)[:2] == ("failed", "interrupted")


@pytest.mark.asyncio
async def test_recovery_is_bounded_and_repeating_it_changes_nothing(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _harness(app_url) as h:
        runs = []
        for _ in range(3):
            principal = _demo()
            conversation = _conversation(migrator_url, principal)
            runs.append(await _admit_and_claim(h, principal, conversation, claim=False))
        for admitted in runs:
            _make_stale(migrator_url, admitted.run_id, heartbeat=None)

        first = await h.executor.recover_runs(limit=2)
        second = await h.executor.recover_runs(limit=2)
        third = await h.executor.recover_runs(limit=2)
        settled = _counts(migrator_url)

        assert (first.runs, second.runs, third.runs) == (2, 1, 0)
        assert (await h.executor.recover_runs()).runs == 0
        assert settled == _counts(migrator_url)
    assert [_run_row(migrator_url, r.run_id)[0] for r in runs] == ["failed"] * 3
    assert [_reservations(migrator_url, r.run_id) for r in runs] == [
        [("released", None)]
    ] * 3


@pytest.mark.asyncio
async def test_a_persistence_failure_rolls_the_recovery_back_whole(
    migrated: Config,
    app_url: SecretStr,
    migrator_url: SecretStr,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    principal = _demo()
    conversation = _conversation(migrator_url, principal)
    calls = _failing_usage(monkeypatch, 1)
    async with _harness(app_url) as h:
        admitted = await _admit_and_claim(h, principal, conversation, claim=True)
        _make_stale(migrator_url, admitted.run_id, heartbeat="5 minutes")

        with pytest.raises(OperationalError):
            await h.executor.recover_runs()

        run_id = admitted.run_id
        assert len(calls) == 1
        # Run, attempt, reservation and usage all as before: nothing half done.
        assert _run_row(migrator_url, run_id)[:2] == ("streaming", None)
        assert _attempt_states(migrator_url, run_id) == [(1, "executing", None, None)]
        assert _reservations(migrator_url, run_id) == [("reserved", None)]
        assert _usage_sources(migrator_url, run_id) == []

        report = await h.executor.recover_runs()  # the next attempt succeeds, once

        assert report.runs == 1
        assert _reservations(migrator_url, run_id) == [
            ("settled_estimated", "estimated_unconfirmed")
        ]
        assert _usage_sources(migrator_url, run_id) == ["recovery"]


@pytest.mark.asyncio
async def test_late_authoritative_usage_reconciles_once_without_rewriting_the_run(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    principal = _demo()
    conversation = _conversation(migrator_url, principal)
    late = Script(Provider.OPENAI, 1.2, AttemptFinished(_answer("too late")))
    async with _harness(app_url, adapters={Provider.OPENAI: late}) as h:
        admitted = await h.runs.admit(principal, conversation, _submission())
        binding = RunBinding(admitted.run_id, conversation, 2)

        async def run() -> None:
            async for _ in h.executor.execute(
                principal, admitted.attempt, admitted.request, binding=binding
            ):
                pass

        task = asyncio.create_task(run())
        await asyncio.sleep(0.4)  # claimed, and the provider is still working
        _make_stale(migrator_url, admitted.run_id, heartbeat="5 minutes")
        report = await h.executor.recover_runs()
        assert report.recovered == 1
        await task  # the provider answers after recovery

        run_id = admitted.run_id
        # Terminal state and messages were not rewritten by the late finalizer.
        assert _run_row(migrator_url, run_id)[:2] == ("failed", "interrupted")
        assert _messages(migrator_url, run_id) == [("user", "complete", 1, "hello")]
        assert binding.finalized is not None
        assert not binding.finalized.won
        # The ledger was reconciled once, with the authoritative usage.
        assert _reservations(migrator_url, run_id) == [("settled", "provider_reported")]
        assert _usage_sources(migrator_url, run_id) == ["recovery", "reconciliation"]
        # The projection takes the reconciliation, never the sum.
        assert _query(
            migrator_url,
            "SELECT usage_basis, input_tokens, output_tokens "
            "FROM aiel.chat_run_usage WHERE run_id = :run",
            run=run_id,
        ) == [("provider_reported", 10, 5)]
        assert (await h.executor.recover_runs()).runs == 0
        assert _usage_sources(migrator_url, run_id) == ["recovery", "reconciliation"]


@pytest.mark.asyncio
async def test_attempt_only_recovery_cannot_bypass_the_run_protocol(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    principal = _demo()
    conversation = _conversation(migrator_url, principal)
    async with _harness(app_url) as h:
        attached = await _admit_and_claim(h, principal, conversation, claim=True)
        _make_stale(migrator_url, attached.run_id, heartbeat="5 minutes")
        # A standalone attempt (no run row), claimed and abandoned.
        standalone = await h.executor.admit(
            _demo(),
            await h.executor.route(_demo(), ManualSelection(LUNA), attached.request),
            attached.request,
            run_id=uuid.uuid4(),
        )
        del standalone

        report = await h.executor.recover_stale()

        # The attached run's attempt is untouched; only the run protocol moves it.
        assert _attempt_states(migrator_url, attached.run_id) == [
            (1, "executing", None, None)
        ]
        assert report.recovered == 0
        assert (await h.executor.recover_runs()).recovered == 1


@pytest.mark.asyncio
async def test_a_retry_cannot_be_authorized_after_the_run_deadline(
    migrated: Config,
    app_url: SecretStr,
    migrator_url: SecretStr,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def interleave(write: Callable[[], Any]) -> None:
        _execute(  # the deadline passes while the retry is being admitted
            migrator_url,
            "UPDATE aiel.chat_runs SET deadline_at = admitted_at + "
            "interval '1 millisecond'",
        )
        await write()

    _retry_writes(monkeypatch, interleave)
    scripted = Scripted(Provider.OPENAI, _connect_failed(), _answer())
    async with _serve(app_url, adapters={Provider.OPENAI: scripted}) as app:
        headers = await _demo_headers(app)
        conversation = await _new_conversation(app, headers)
        connection = Connection(_payload(), headers)
        await _call(app, conversation, connection)

        run_id = _run_id(connection)
        assert scripted.calls == 1  # no second attempt was authorized or sent
        assert _run_row(migrator_url, run_id)[:2] == ("failed", "deadline_exceeded")
        assert _attempt_states(migrator_url, run_id) == [
            (1, "finished", "failed", "provider_connection_failed")
        ]
        assert _reservations(migrator_url, run_id) == [("released", None)]
        assert connection.terminal_events == ["run.failed"]


@pytest.mark.asyncio
async def test_a_retry_for_a_terminal_run_authorizes_nothing(
    migrated: Config,
    app_url: SecretStr,
    migrator_url: SecretStr,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def interleave(write: Callable[[], Any]) -> None:
        _execute(
            migrator_url,
            "UPDATE aiel.chat_runs SET status = 'failed', terminal_code = "
            "'interrupted', finished_at = now()",
        )
        await write()

    _retry_writes(monkeypatch, interleave)
    scripted = Scripted(Provider.OPENAI, _connect_failed(), _answer())
    async with _serve(app_url, adapters={Provider.OPENAI: scripted}) as app:
        headers = await _demo_headers(app)
        conversation = await _new_conversation(app, headers)
        connection = Connection(_payload(), headers)
        await _call(app, conversation, connection)

        run_id = _run_id(connection)
        assert scripted.calls == 1
        assert _run_row(migrator_url, run_id)[:2] == ("failed", "interrupted")
        assert [a[0] for a in _attempt_states(migrator_url, run_id)] == [1]
        assert connection.terminal_events == []  # the other writer's state stands


# --- the three recovery triggers ---------------------------------------------------


@pytest.mark.asyncio
async def test_reading_a_stale_run_recovers_it_first_and_the_live_task_cannot_undo_it(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _serve(app_url, "hang", **QUICK) as app:
        headers = await _demo_headers(app)
        conversation = await _new_conversation(app, headers)
        connection = Connection(_payload(), headers)
        task = asyncio.create_task(_call(app, conversation, connection))
        await asyncio.sleep(0.4)
        run_id = _run_id(connection)
        other = await _demo_headers(app)
        _make_stale(migrator_url, run_id, heartbeat="5 minutes")

        # An owner-scoped read: the foreign caller recovers nothing.
        refused = await app.client.get(STATUS.format(run_id), headers=other)
        assert refused.status_code == 404
        assert _run_row(migrator_url, run_id)[0] == "streaming"

        body = (await app.client.get(STATUS.format(run_id), headers=headers)).json()

        assert (body["status"], body["terminal_code"]) == ("failed", "interrupted")
        assert body["message"] is None
        assert _reservations(migrator_url, run_id) == [
            ("settled_estimated", "estimated_unconfirmed")
        ]
        connection.disconnect()
        await task  # the live task finishes: it loses the transition

        assert _run_row(migrator_url, run_id)[:2] == ("failed", "interrupted")
        assert _messages(migrator_url, run_id) == [("user", "complete", 1, "hello")]
        assert _usage_sources(migrator_url, run_id) == ["recovery"]  # charged once
        assert connection.terminal_events == []


@pytest.mark.asyncio
async def test_a_new_submission_recovers_the_conversations_stale_run(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _serve(app_url, 1.2, AttemptFinished(_answer("fresh")), **QUICK) as app:
        headers = await _demo_headers(app)
        conversation = await _new_conversation(app, headers)
        stale_key = uuid.uuid4()
        first = Connection(_payload("old", stale_key), headers)
        task = asyncio.create_task(_call(app, conversation, first))
        await asyncio.sleep(0.4)
        old = _run_id(first)
        _make_stale(migrator_url, old, heartbeat="5 minutes")
        url = f"{CONVERSATIONS}/{conversation}/runs"

        # Idempotency precedes recovery: the stale run's own key is decided first.
        same = await app.client.post(
            url, json=_payload("old", stale_key), headers=headers
        )
        _json_refusal(same, 409, "run_exists")
        assert _run_row(migrator_url, old)[0] == "streaming"  # not recovered yet

        second = await app.client.post(url, json=_payload("new"), headers=headers)

        assert second.status_code == 200
        assert second.text.count("event: run.completed") == 1
        assert _run_row(migrator_url, old)[:2] == ("failed", "interrupted")
        # Settled as estimated by recovery, or already reconciled once by the
        # old task's late authoritative usage: never both charged.
        assert _reservations(migrator_url, old) in (
            [("settled_estimated", "estimated_unconfirmed")],
            [("settled", "provider_reported")],
        )
        await task
        # The conversation continued: the stale run's user message stays, in order.
        positions = [
            row[0]
            for row in _query(
                migrator_url,
                "SELECT position FROM aiel.chat_messages ORDER BY position",
            )
        ]
        assert positions == [1, 2, 3]


@pytest.mark.asyncio
async def test_a_submission_still_meets_a_live_run_in_the_conversation(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _serve(app_url, "hang", **QUICK) as app:
        headers = await _demo_headers(app)
        conversation = await _new_conversation(app, headers)
        first = Connection(_payload(), headers)
        task = asyncio.create_task(_call(app, conversation, first))
        await asyncio.sleep(0.4)
        # Fresh heartbeat and an unexpired deadline: recovery leaves it alone.
        refused = await app.client.post(
            f"{CONVERSATIONS}/{conversation}/runs", json=_payload("x"), headers=headers
        )
        _json_refusal(refused, 409, "run_in_progress")
        assert _run_row(migrator_url, _run_id(first))[0] == "streaming"
        first.disconnect()
        await task


def _seed_stale_runs(url: SecretStr, count: int, *, live: int = 0) -> None:
    """``count`` stale never-started runs and ``live`` fresh ones, one per
    conversation, inserted as the table owner."""
    _execute(
        url,
        "INSERT INTO aiel.conversations (id, owner_kind, owner_id) "
        "SELECT gen_random_uuid(), 'demo', gen_random_uuid() "
        "FROM generate_series(1, :total)",
        total=count + live,
    )
    _execute(
        url,
        "INSERT INTO aiel.chat_runs (id, conversation_id, client_request_id, "
        "request_fingerprint, selection_mode, requested_model_key, prompt_version, "
        "context_through_position, admitted_at, deadline_at, heartbeat_at) "
        "SELECT gen_random_uuid(), c.id, gen_random_uuid(), decode(repeat('ab', 32), "
        "'hex'), 'manual', 'openai:gpt-6-luna', 'chat.v0', 0, "
        "CASE WHEN n.i <= :stale THEN now() - interval '1 hour' ELSE now() END, "
        "CASE WHEN n.i <= :stale THEN now() - interval '10 minutes' "
        "ELSE now() + interval '1 minute' END, "
        "CASE WHEN n.i > :stale THEN now() END "
        "FROM (SELECT id, row_number() OVER (ORDER BY id) AS i "
        "FROM aiel.conversations) n JOIN aiel.conversations c ON c.id = n.id",
        stale=count,
    )


@pytest.mark.asyncio
async def test_startup_recovers_at_most_fifty_runs_once_and_spares_live_ones(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    _seed_stale_runs(migrator_url, 52, live=1)

    async with _serve(app_url, AttemptFinished(_answer())) as app:
        after = dict(
            _query(
                migrator_url, "SELECT status, count(*) FROM aiel.chat_runs GROUP BY 1"
            )
        )
        assert after == {
            "failed": 50,
            "admitted": 3,
        }  # 2 stale beyond the bound + 1 live
        await asyncio.sleep(0.3)  # no repeated loop or worker
        assert (
            dict(
                _query(
                    migrator_url,
                    "SELECT status, count(*) FROM aiel.chat_runs GROUP BY 1",
                )
            )
            == after
        )
        assert not _leaked()
        assert app.checked_out() == 0


@pytest.mark.asyncio
async def test_a_later_sweep_takes_the_rest(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    _seed_stale_runs(migrator_url, 3)
    async with _harness(app_url) as h:
        assert (await h.executor.recover_runs(limit=50)).runs == 3


# --- the usage projection and its privileges (I11) ---------------------------------


async def _as_runtime(url: SecretStr, sql: str) -> str | None:
    """The SQLSTATE a statement gets as ``aiel_app``, or None if it ran."""
    database = create_database(url)
    try:
        async with database.session_factory() as session:
            try:
                async with session.begin():
                    await session.execute(text(sql))
            except DBAPIError as error:
                return str(getattr(error.orig, "sqlstate", None))
        return None
    finally:
        await database.dispose()


@pytest.mark.asyncio
async def test_the_runtime_role_reads_the_projection_but_never_the_history(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    denied = "42501"
    for statement in (
        "SELECT count(*) FROM aiel.llm_usage_records",
        "SELECT input_tokens FROM aiel.llm_usage_records",
        "INSERT INTO aiel.chat_run_usage (attempt_id) VALUES (gen_random_uuid())",
        "UPDATE aiel.chat_run_usage SET model_key = 'x'",
        "DELETE FROM aiel.chat_run_usage",
        "DELETE FROM aiel.llm_usage_records",
        "UPDATE aiel.llm_usage_records SET outcome = 'x'",
    ):
        code = await _as_runtime(app_url, statement)
        if "chat_run_usage" in statement and not statement.startswith("SELECT"):
            # A join view is not updatable (55000), and the role has no privilege
            # either (42501): writing through it is impossible both ways.
            assert code in (denied, "55000"), statement
        else:
            assert code == denied, statement
    assert await _as_runtime(app_url, "SELECT * FROM aiel.chat_run_usage") is None
    grants = _query(
        migrator_url,
        "SELECT grantee, privilege_type FROM information_schema.table_privileges "
        "WHERE table_schema = 'aiel' AND table_name = 'chat_run_usage' "
        "AND grantee <> 'aiel_migrator'",
    )
    assert sorted(grants) == [("aiel_app", "SELECT")]  # nothing for PUBLIC either
    # The history table's grants did not change.
    history = _query(
        migrator_url,
        "SELECT privilege_type FROM information_schema.table_privileges "
        "WHERE table_schema = 'aiel' AND table_name = 'llm_usage_records' "
        "AND grantee = 'aiel_app'",
    )
    assert not {"SELECT", "UPDATE", "DELETE"} & {row[0] for row in history}
    # No SECURITY DEFINER function was introduced for it.
    assert _query(
        migrator_url,
        "SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
        "WHERE n.nspname = 'aiel' AND p.prosecdef",
    ) == [(0,)]


@pytest.mark.asyncio
async def test_the_projection_exposes_only_safe_fields(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    columns = [
        row[0]
        for row in _query(
            migrator_url,
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'aiel' AND table_name = 'chat_run_usage' "
            "ORDER BY ordinal_position",
        )
    ]

    assert columns == [
        "attempt_id",
        "run_id",
        "attempt_number",
        "principal_kind",
        "model_key",
        "usage_basis",
        "input_tokens",
        "cached_input_tokens",
        "cache_write_tokens",
        "cache_write_extended_tokens",
        "output_tokens",
        "reasoning_tokens",
        "exceeded_reservation",
    ]


@pytest.mark.asyncio
async def test_the_projection_covers_chat_runs_only_and_never_sums_history(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    principal = _demo()
    conversation = _conversation(migrator_url, principal)
    async with _harness(app_url) as h:
        admitted = await h.runs.admit(principal, conversation, _submission())
        binding = RunBinding(admitted.run_id, conversation, 2)
        async for _ in h.executor.execute(
            principal, admitted.attempt, admitted.request, binding=binding
        ):
            pass
        # A standalone attempt (the Block 3.6 verification path): no run row.
        solo = _demo()
        decision = await h.executor.route(solo, ManualSelection(LUNA), admitted.request)
        attempt = await h.executor.admit(
            solo, decision, admitted.request, run_id=uuid.uuid4()
        )
        async for _ in h.executor.execute(solo, attempt, admitted.request):
            pass

    rows = _query(
        migrator_url,
        "SELECT attempt_id, run_id, usage_basis, input_tokens, output_tokens, "
        "exceeded_reservation FROM aiel.chat_run_usage",
    )
    assert rows == [
        (
            admitted.attempt.attempt_id,
            admitted.run_id,
            "provider_reported",
            10,
            5,
            False,
        )
    ]
    # Both attempts have history, but only the chat run's is projected.
    assert _query(migrator_url, "SELECT count(*) FROM aiel.llm_usage_records") == [(2,)]


# --- lock waits and concurrent recovery (fix) ------------------


@contextmanager
def _holding_run_lock(
    url: SecretStr, run_id: uuid.UUID
) -> Iterator[Callable[[], None]]:
    """Hold ``FOR UPDATE`` on the run in another session; yields the release."""
    engine = create_migration_engine(url)
    connection = engine.connect()
    try:
        connection.execute(
            text("SELECT id FROM aiel.chat_runs WHERE id = :id FOR UPDATE"),
            {"id": run_id},
        )
        yield connection.commit
    finally:
        connection.close()
        engine.dispose()


@pytest.mark.asyncio
async def test_a_deadline_that_expires_while_waiting_for_the_run_lock_is_refused(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    principal = _demo()
    conversation = _conversation(migrator_url, principal)
    async with _harness(app_url) as h:
        admitted = await h.runs.admit(principal, conversation, _submission())
        run_id = admitted.run_id
        # Open for 1.5 s more: at the start of the retry's transaction it is.
        _execute(
            migrator_url,
            "UPDATE aiel.chat_runs SET deadline_at = now() + interval '1500 ms' "
            "WHERE id = :run",
            run=run_id,
        )

        async def admit_retry() -> str:
            async with h.database.session_factory() as session, session.begin():
                return await lock_open_run(session, run_id)

        with _holding_run_lock(migrator_url, run_id) as release:
            waiting = asyncio.create_task(admit_retry())
            await asyncio.sleep(2.5)  # the deadline passes during the wait
            assert not waiting.done()  # blocked on the lock, not decided early
            release()
            state = await asyncio.wait_for(waiting, 10)

        assert state == "expired"  # judged after the lock, not at transaction start

        # And when the run was still open after the wait, it is open.
        _execute(
            migrator_url,
            "UPDATE aiel.chat_runs SET deadline_at = now() + interval '1 hour' "
            "WHERE id = :run",
            run=run_id,
        )
        async with h.database.session_factory() as session, session.begin():
            assert await lock_open_run(session, run_id) == "open"


@pytest.mark.asyncio
async def test_concurrent_recovery_skips_locked_runs_and_settles_once(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _harness(app_url) as h:
        runs = []
        for _ in range(3):
            principal = _demo()
            conversation = _conversation(migrator_url, principal)
            runs.append(await _admit_and_claim(h, principal, conversation, claim=True))
        for admitted in runs:
            _make_stale(migrator_url, admitted.run_id, heartbeat="5 minutes")
        locked = runs[0].run_id

        with _holding_run_lock(migrator_url, locked) as release:
            # A run another transaction holds is skipped, not waited for.
            started = asyncio.get_running_loop().time()
            first = await asyncio.wait_for(h.executor.recover_runs(), 5)
            assert asyncio.get_running_loop().time() - started < 3
            assert first.runs == 2
            assert _run_row(migrator_url, locked)[0] == "streaming"
            release()

        # Competing recoverers over the rest: each run is recovered exactly once.
        reports = await asyncio.gather(*(h.executor.recover_runs() for _ in range(4)))

        assert sum(r.runs for r in reports) == 1  # only the previously locked run
        assert sum(r.recovered for r in reports) == 1
    for admitted in runs:
        run_id = admitted.run_id
        assert _run_row(migrator_url, run_id)[:2] == ("failed", "interrupted")
        assert _attempt_states(migrator_url, run_id) == [
            (1, "finished", "recovered", None)
        ]
        assert _reservations(migrator_url, run_id) == [
            ("settled_estimated", "estimated_unconfirmed")
        ]
        assert _usage_sources(migrator_url, run_id) == ["recovery"]  # once
    # The ledger charged each reservation once.
    assert _query(
        migrator_url,
        "SELECT count(*) FROM aiel.llm_usage_records WHERE source = 'recovery'",
    ) == [(3,)]


@pytest.mark.asyncio
async def test_simultaneous_recoverers_of_one_run_cannot_double_settle(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    principal = _demo()
    conversation = _conversation(migrator_url, principal)
    async with _harness(app_url) as h:
        admitted = await _admit_and_claim(h, principal, conversation, claim=True)
        _make_stale(migrator_url, admitted.run_id, heartbeat="5 minutes")

        reports = await asyncio.gather(
            *(h.executor.recover_runs(run_id=admitted.run_id) for _ in range(6))
        )

    assert sum(r.runs for r in reports) == 1
    assert sum(r.recovered for r in reports) == 1
    assert _usage_sources(migrator_url, admitted.run_id) == ["recovery"]
    assert _reservations(migrator_url, admitted.run_id) == [
        ("settled_estimated", "estimated_unconfirmed")
    ]
    windows = _query(
        migrator_url,
        "SELECT reserved_micro_usd, settled_micro_usd FROM aiel.budget_windows",
    )
    assert windows  # one window per scope
    assert all(row[0] == 0 for row in windows)  # nothing left reserved
    # Every scope was charged the reservation exactly once, not once per recoverer.
    assert {row[1] for row in windows} == {admitted.attempt.reserved_micro_usd}
