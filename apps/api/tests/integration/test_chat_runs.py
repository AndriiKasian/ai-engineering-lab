"""Run admission on a real PostgreSQL (Block 3.8, Task 3.8.2).

``ChatRunAdmission`` runs as the runtime role ``aiel_app`` with a real
``ChatExecutor`` (scripted adapters; no request leaves the process). The run
route is registered with streaming in Task 3.8.3, so these tests call the use
case directly; database guarantees (locks, uniqueness, rollback) are real.
"""

import asyncio
import dataclasses
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from alembic.config import Config
from pydantic import SecretStr
from sqlalchemy import text

from app.config import Settings
from app.infrastructure.database import Database, create_database
from app.infrastructure.database.migrations import create_migration_engine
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
from app.modules.conversations import ChatExecutor, ExecutionFinished, ExecutionPolicy
from app.modules.conversations.infrastructure.conversations import Owner
from app.modules.conversations.prompts import CHAT_PROMPT_VERSION, CHAT_SYSTEM_PROMPT
from app.modules.conversations.runs import (
    ChatRunAdmission,
    RunAdmissionRefusedError,
    RunLimits,
    RunSubmission,
    request_fingerprint,
)
from app.modules.identity import BudgetLimits, DemoPrincipal, PrivatePrincipal
from tests.support.llm import enabled_registry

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


# --- successful admission ------------------------------------------------------------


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


# --- idempotency ----------------------------------------------------------------------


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


# --- concurrency limits --------------------------------------------------------------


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


# --- context assembly and consistency -------------------------------------------------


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


# --- atomicity and refusals -----------------------------------------------------------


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


# --- attempts of a run ----------------------------------------------------------------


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
