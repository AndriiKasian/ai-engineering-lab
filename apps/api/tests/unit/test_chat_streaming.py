"""Run streaming: events, lifecycle and cleanup (Task 3.8.3).

The stream layer runs here against a scripted executor and a hand-driven ASGI
connection (``receive`` and ``send`` callables), so the behavior of blocked
sends, disconnects and deadlines is that of the real ASGI contract, with no
database. The database guarantees (atomic finalization, commit before terminal
event, rollback, duplicate settlement) are tested on PostgreSQL in
``tests/integration/test_chat_runs.py``.
"""

import asyncio
import json
import uuid
from collections.abc import AsyncGenerator, Callable
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import pytest
from pydantic import TypeAdapter, ValidationError
from sqlalchemy.exc import OperationalError

from app.infrastructure.llm.contracts import (
    AttemptOutcome,
    ExecutionEvidence,
    LLMRequest,
    Message,
    OutcomeStatus,
    ProviderAccepted,
    ProviderErrorCode,
    TextDelta,
    TokenUsage,
    UsageBasis,
    UsageObserved,
)
from app.infrastructure.llm.registry import PrincipalKind
from app.infrastructure.llm.router import (
    RoutingDecision,
    RoutingPolicy,
    RoutingReason,
    SelectionMode,
)
from app.main_api import create_app
from app.modules.conversations.execution import (
    AdmittedAttempt,
    AttemptNotClaimableError,
    ExecutionFinished,
    FinalizedRun,
    RunAbort,
    RunBinding,
    StoredMessage,
    run_terminal,
)
from app.modules.conversations.runs import AdmittedRun
from app.modules.conversations.streaming import (
    DELTA_CHUNK_CHARACTERS,
    EVENT_TYPES,
    RunEventUnion,
    RunStreamer,
    StreamTiming,
    chunks,
    encode_event,
)
from app.modules.identity import PrivatePrincipal

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
LUNA = "openai:gpt-6-luna"
PRINCIPAL = PrivatePrincipal(user_id=uuid.uuid4())
# Fast supervision for tests; the defaults are asserted separately.
FAST = StreamTiming(
    cancel_check=0.02,
    heartbeat=0.05,
    deadline_slack=0.0,
    delivery_grace=0.3,
    check_timeout=0.2,
    queue_frames=4,
)


def _usage(output: int = 5) -> TokenUsage:
    return TokenUsage(
        input_tokens=10,
        cached_input_tokens=0,
        cache_write_tokens=0,
        cache_write_extended_tokens=0,
        output_tokens=output,
        reasoning_tokens=0,
    )


def _outcome(**changes: Any) -> AttemptOutcome:
    values: dict[str, Any] = {
        "status": OutcomeStatus.COMPLETED,
        "execution": ExecutionEvidence.POSSIBLY_EXECUTED,
        "usage_basis": UsageBasis.PROVIDER_REPORTED,
        "usage": _usage(),
        "text": "answer",
    }
    values.update(changes)
    return AttemptOutcome(**values)


def _admitted(deadline_in: float = 60.0) -> AdmittedRun:
    run_id = uuid.uuid4()
    decision = RoutingDecision(
        model_key=LUNA,
        mode=SelectionMode.AUTOMATIC,
        requested_model_key=None,
        policy=RoutingPolicy.COST_FIRST,
        reason=RoutingReason.CHEAPEST_ELIGIBLE,
        candidate_count=3,
        eligible_count=2,
        estimated_worst_case_micro_usd=1_000,
        registry_version="registry",
        policy_version="policy",
        budget_snapshot_micro_usd=None,
    )
    attempt = AdmittedAttempt(
        attempt_id=uuid.uuid4(),
        run_id=run_id,
        attempt_number=1,
        reservation_id=uuid.uuid4(),
        reserved_micro_usd=1_000,
        model_key=LUNA,
        registry_version="registry",
        pricing_version="pricing",
        estimated_input_tokens=10,
        max_output_tokens=100,
        principal_kind=PrincipalKind.PRIVATE,
        principal_id=PRINCIPAL.user_id,
        deadline_at=NOW + timedelta(seconds=deadline_in),
        routing=decision,
    )
    return AdmittedRun(
        run_id=run_id,
        conversation_id=uuid.uuid4(),
        user_message_id=uuid.uuid4(),
        context_through_position=4,
        prompt_version="chat.llm_only.v1",
        decision=decision,
        attempt=attempt,
        request=LLMRequest(instructions="s", messages=(Message("user", "hi"),)),
    )


def _finalized(
    binding: RunBinding,
    status: str = "completed",
    code: str | None = None,
    text: str | None = "answer",
    *,
    won: bool = True,
) -> None:
    """What the executor records after its finalization commits."""
    message = (
        None
        if text is None
        else StoredMessage(
            id=uuid.uuid4(),
            position=binding.assistant_position,
            status="complete" if status == "completed" else "incomplete",
            content=text,
            created_at=NOW,
        )
    )
    binding.finalized = FinalizedRun(
        status=status,  # type: ignore[arg-type]
        terminal_code=code,
        message=message,
        usage=_usage(),
        won=won,
    )


Script = Callable[[RunBinding], AsyncGenerator[Any]]


class ScriptedExecutor:
    """An executor whose ``execute`` runs a script; records what it was asked."""

    def __init__(self, script: Script) -> None:
        self._script = script
        self.executions = 0
        self.closed = 0
        self.abandoned: list[RunAbort | None] = []

    def execute(
        self, principal: Any, attempt: Any, request: Any, *, binding: Any = None
    ) -> AsyncGenerator[Any]:
        self.executions += 1
        return self._guard(self._script(binding))

    async def _guard(self, inner: AsyncGenerator[Any]) -> AsyncGenerator[Any]:
        try:
            async for event in inner:
                yield event
        finally:
            self.closed += 1

    async def abandon(
        self, principal: Any, attempt: Any, request: Any, binding: RunBinding
    ) -> None:
        self.abandoned.append(binding.abort)


class FakeChecks:
    def __init__(self) -> None:
        self.cancel = False
        self.cancel_checks = 0
        self.heartbeats = 0
        self.fail = False
        self.hang = False
        self.delay = 0.0

    async def cancel_requested(self, run_id: uuid.UUID) -> bool:
        self.cancel_checks += 1
        if self.hang:
            await asyncio.sleep(3_600)
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.fail:
            raise OperationalError("SELECT 1", {}, Exception("down"))
        return self.cancel

    async def heartbeat(self, run_id: uuid.UUID) -> None:
        self.heartbeats += 1


class Wire:
    """A hand-driven ASGI connection."""

    def __init__(
        self,
        *,
        disconnected: bool = False,
        block_sends_after: int | None = None,
        block_start: bool = False,
    ) -> None:
        self.block_start = block_start
        self.disconnected = disconnected
        self._disconnect = asyncio.Event()
        if disconnected:
            self._disconnect.set()
        self._block_after = block_sends_after
        self.unblock = asyncio.Event()
        self.messages: list[dict[str, Any]] = []
        self.on_body: Callable[[bytes], None] | None = None

    def disconnect(self) -> None:
        self._disconnect.set()

    async def receive(self) -> dict[str, Any]:
        await self._disconnect.wait()
        return {"type": "http.disconnect"}

    async def send(self, message: dict[str, Any]) -> None:
        bodies = sum(m["type"] == "http.response.body" for m in self.messages)
        if message["type"] == "http.response.start" and self.block_start:
            await self.unblock.wait()
        if (
            message["type"] == "http.response.body"
            and self._block_after is not None
            and bodies >= self._block_after
        ):
            await self.unblock.wait()
        self.messages.append(message)
        if (
            message["type"] == "http.response.body"
            and message["body"]
            and self.on_body is not None
        ):
            self.on_body(message["body"])

    @property
    def started(self) -> dict[str, Any] | None:
        return next(
            (m for m in self.messages if m["type"] == "http.response.start"), None
        )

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


async def _serve(
    executor: ScriptedExecutor,
    wire: Wire,
    *,
    checks: FakeChecks | None = None,
    timing: StreamTiming = FAST,
    admitted: AdmittedRun | None = None,
    limit: float = 5.0,
) -> tuple[AdmittedRun, FakeChecks]:
    run = admitted or _admitted()
    used = checks or FakeChecks()
    streamer = RunStreamer(executor, used, timing, clock=lambda: NOW)
    response = streamer.response(PRINCIPAL, run)
    async with asyncio.timeout(limit):
        await response({"type": "http"}, wire.receive, wire.send)  # type: ignore[arg-type]
    return run, used


async def _success(binding: RunBinding) -> AsyncGenerator[Any]:
    yield ProviderAccepted("req-1")
    yield TextDelta("ans")
    yield TextDelta("wer")
    yield UsageObserved(_usage(3))
    _finalized(binding)
    yield ExecutionFinished(
        outcome=_outcome(),
        cost=cast(Any, None),
        attempt_id=uuid.uuid4(),
        attempts=1,
    )


async def _silent_forever(binding: RunBinding) -> AsyncGenerator[Any]:
    """A pending provider read: nothing arrives, nothing ends."""
    yield ProviderAccepted("req-1")
    await asyncio.sleep(3_600)


def _finalizing_on_cancel(
    script: Script,
) -> Script:
    """Wrap a script so that cancellation finalizes the run like the executor."""

    async def wrapped(binding: RunBinding) -> AsyncGenerator[Any]:
        try:
            async for event in script(binding):
                yield event
        except BaseException:
            abort = binding.abort
            if abort is None:
                _finalized(binding, "cancelled", "client_disconnected", None)
            else:
                _finalized(binding, abort.status, abort.code, None)
            raise

    return wrapped


def _leaked_tasks(before: set[asyncio.Task[Any]]) -> list[asyncio.Task[Any]]:
    return [
        task
        for task in asyncio.all_tasks() - before
        if task is not asyncio.current_task() and not task.done()
    ]


# --- the success path and the wire format -------------------------------------------


@pytest.mark.asyncio
async def test_success_streams_ordered_events_and_one_terminal_event() -> None:
    wire = Wire()
    executor = ScriptedExecutor(_success)
    run, _ = await _serve(executor, wire)

    assert wire.started == {
        "type": "http.response.start",
        "status": 200,
        "headers": [
            (b"content-type", b"text/event-stream; charset=utf-8"),
            (b"cache-control", b"no-store"),
            (b"x-accel-buffering", b"no"),
        ],
    }
    events = wire.events
    assert [e["event"] for e in events] == [
        "run.started",
        "message.delta",
        "message.delta",
        "usage.updated",
        "run.completed",
    ]
    assert [e["type"] for e in events] == [e["event"] for e in events]
    assert [e["sequence"] for e in events] == [1, 2, 3, 4, 5]
    assert {e["run_id"] for e in events} == {str(run.run_id)}
    assert all(e["timestamp"] == "2026-12-18T12:00:00Z" for e in events)
    assert events[0]["data"] == {
        "model_key": LUNA,
        "decision": {
            "mode": "automatic",
            "requested_model_key": None,
            "policy": "rule.cost_first",
            "reason": "cheapest_eligible",
        },
    }
    assert [e["data"]["text"] for e in events[1:3]] == ["ans", "wer"]
    assert events[3]["data"] == {
        "input_tokens": 10,
        "output_tokens": 3,
        "provisional": True,
    }
    completed = events[4]["data"]
    assert completed["message"]["role"] == "assistant"
    assert completed["message"]["status"] == "complete"
    assert completed["message"]["content"] == "answer"
    # The assistant message follows the user message of the run (context + 2).
    assert completed["message"]["position"] == 6
    assert completed["usage"] == {
        "input_tokens": 10,
        "cached_input_tokens": 0,
        "output_tokens": 5,
        "reasoning_tokens": 0,
    }
    assert wire.complete
    assert executor.executions == 1
    assert executor.closed == 1


def test_event_frames_are_sse_and_the_union_validates_every_event() -> None:
    adapter = TypeAdapter(RunEventUnion)
    run_id = uuid.uuid4()
    payloads = [
        {
            "type": "run.started",
            "data": {
                "model_key": LUNA,
                "decision": {
                    "mode": "manual",
                    "requested_model_key": LUNA,
                    "policy": None,
                    "reason": "manual_selection",
                },
            },
        },
        {"type": "message.delta", "data": {"text": "x"}},
        {
            "type": "usage.updated",
            "data": {"input_tokens": 1, "output_tokens": 2, "provisional": True},
        },
        {
            "type": "run.cancelled",
            "data": {"code": "cancel_requested", "message": None},
        },
        {"type": "run.failed", "data": {"code": "provider_error", "message": None}},
    ]
    for payload in payloads:
        event = adapter.validate_python(
            {**payload, "run_id": run_id, "sequence": 1, "timestamp": NOW}
        )
        frame = encode_event(event.root).decode()
        assert frame.startswith(f"event: {payload['type']}\ndata: {{")
        assert frame.endswith("}\n\n")
        assert frame.count("\n") == 3
    assert {p["type"] for p in payloads} <= set(EVENT_TYPES)


@pytest.mark.parametrize(
    "bad",
    [
        {"type": "message.delta", "data": {"text": "x", "extra": 1}},
        {
            "type": "usage.updated",
            "data": {"input_tokens": 1, "output_tokens": 2, "provisional": False},
        },
        {"type": "run.cancelled", "data": {"code": "other", "message": None}},
        {"type": "tool.called", "data": {}},
        {"type": "message.delta", "data": {"text": "x"}, "unexpected": True},
    ],
)
def test_the_event_union_is_closed(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        TypeAdapter(RunEventUnion).validate_python(
            {**bad, "run_id": uuid.uuid4(), "sequence": 1, "timestamp": NOW}
        )


def test_long_text_is_split_into_bounded_deltas() -> None:
    text = "é" * (DELTA_CHUNK_CHARACTERS * 2 + 7)
    pieces = chunks(text)

    assert "".join(pieces) == text
    assert [len(p) for p in pieces] == [DELTA_CHUNK_CHARACTERS] * 2 + [7]
    assert chunks("") == []


@pytest.mark.asyncio
async def test_a_long_provider_chunk_becomes_several_deltas() -> None:
    async def script(binding: RunBinding) -> AsyncGenerator[Any]:
        yield TextDelta("a" * (DELTA_CHUNK_CHARACTERS + 1))
        _finalized(binding)

    wire = Wire()
    await _serve(ScriptedExecutor(script), wire)

    deltas = [e["data"]["text"] for e in wire.events if e["event"] == "message.delta"]
    assert [len(d) for d in deltas] == [DELTA_CHUNK_CHARACTERS, 1]


def test_default_supervision_follows_the_adr() -> None:
    defaults = StreamTiming()

    assert defaults.cancel_check == 1.0  # D14: a 1-second timer
    assert defaults.heartbeat == 10.0  # D14: every 10 seconds
    assert defaults.queue_frames > 0  # a bounded queue, never unbounded


# --- commit before terminal ---------------------------------------------------------


@pytest.mark.asyncio
async def test_the_terminal_event_is_sent_only_after_the_state_is_committed() -> None:
    seen: list[tuple[str, bool]] = []
    captured: list[RunBinding] = []

    async def script(binding: RunBinding) -> AsyncGenerator[Any]:
        captured.append(binding)
        yield TextDelta("partial")
        await asyncio.sleep(0.05)  # the commit happens here, after the deltas
        _finalized(binding)

    wire = Wire()

    def on_body(body: bytes) -> None:
        kind = body.decode().split("\n", 1)[0].removeprefix("event: ")
        seen.append((kind, captured[0].finalized is not None))

    wire.on_body = on_body
    await _serve(ScriptedExecutor(script), wire)

    assert seen[-1] == ("run.completed", True)
    assert all(not committed for kind, committed in seen if kind != "run.completed")


@pytest.mark.asyncio
async def test_a_failed_finalization_closes_the_stream_without_a_terminal_event() -> (
    None
):
    async def script(binding: RunBinding) -> AsyncGenerator[Any]:
        yield TextDelta("partial")
        raise OperationalError("UPDATE", {}, Exception("down"))

    wire = Wire()
    await _serve(ScriptedExecutor(script), wire)

    assert [e["event"] for e in wire.events] == ["run.started", "message.delta"]
    assert wire.complete


@pytest.mark.asyncio
async def test_a_finalization_that_lost_the_race_emits_no_terminal_event() -> None:
    async def script(binding: RunBinding) -> AsyncGenerator[Any]:
        yield TextDelta("partial")
        _finalized(binding, "failed", "interrupted", None, won=False)

    wire = Wire()
    await _serve(ScriptedExecutor(script), wire)

    assert "run.failed" not in [e["event"] for e in wire.events]
    assert wire.complete


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "code", "event"),
    [
        ("failed", "provider_error", "run.failed"),
        ("failed", "deadline_exceeded", "run.failed"),
        ("cancelled", "cancel_requested", "run.cancelled"),
    ],
)
async def test_each_terminal_state_is_announced_once_with_its_partial_message(
    status: str, code: str, event: str
) -> None:
    async def script(binding: RunBinding) -> AsyncGenerator[Any]:
        yield TextDelta("part")
        _finalized(binding, status, code, "part")

    wire = Wire()
    await _serve(ScriptedExecutor(script), wire)

    terminal = [e for e in wire.events if e["event"] in EVENT_TYPES[3:]]
    assert [e["event"] for e in terminal] == [event]
    assert terminal[0]["data"]["code"] == code
    assert terminal[0]["data"]["message"]["status"] == "incomplete"
    assert terminal[0]["data"]["message"]["content"] == "part"


# --- executor refusals --------------------------------------------------------------


@pytest.mark.asyncio
async def test_an_unclaimable_attempt_ends_the_stream_cleanly() -> None:
    async def script(binding: RunBinding) -> AsyncGenerator[Any]:
        raise AttemptNotClaimableError("past the deadline")
        yield  # pragma: no cover

    wire = Wire()
    await _serve(ScriptedExecutor(script), wire)

    assert [e["event"] for e in wire.events] == ["run.started"]
    assert wire.complete


# --- disconnects --------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_disconnect_before_the_first_iteration_makes_no_provider_request() -> (
    None
):
    before = set(asyncio.all_tasks())
    executor = ScriptedExecutor(_success)
    wire = Wire(disconnected=True)
    await _serve(executor, wire)

    assert executor.executions == 0  # the provider is never reached
    assert executor.abandoned == [None]  # the run is closed (client_disconnected)
    assert wire.events == []
    assert not _leaked_tasks(before)


@pytest.mark.asyncio
async def test_a_disconnect_while_the_provider_is_silent_stops_the_run() -> None:
    before = set(asyncio.all_tasks())
    executor = ScriptedExecutor(_finalizing_on_cancel(_silent_forever))
    wire = Wire()
    task = asyncio.create_task(_serve(executor, wire))
    await asyncio.sleep(0.1)
    assert executor.executions == 1
    assert executor.closed == 0
    wire.disconnect()
    run, _ = await task

    assert executor.closed == 1  # the provider stream was closed
    assert executor.abandoned == []
    assert [e["event"] for e in wire.events] == ["run.started"]  # nothing announced
    assert not _leaked_tasks(before)
    assert run.run_id


@pytest.mark.asyncio
async def test_a_failing_send_is_treated_as_a_disconnect() -> None:
    executor = ScriptedExecutor(_finalizing_on_cancel(_silent_forever))
    wire = Wire()
    original = wire.send

    async def broken(message: dict[str, Any]) -> None:
        if message["type"] == "http.response.body":
            raise OSError("connection reset")
        await original(message)

    streamer = RunStreamer(executor, FakeChecks(), FAST, clock=lambda: NOW)
    response = streamer.response(PRINCIPAL, _admitted())
    async with asyncio.timeout(5):
        await response({"type": "http"}, wire.receive, broken)  # type: ignore[arg-type]

    assert executor.closed == 1


# --- deadlines, backpressure and cleanup --------------------------------------------


@pytest.mark.asyncio
async def test_the_deadline_stops_a_silent_provider_without_client_reads() -> None:
    before = set(asyncio.all_tasks())
    executor = ScriptedExecutor(_finalizing_on_cancel(_silent_forever))
    wire = Wire()
    run, _ = await _serve(executor, wire, admitted=_admitted(deadline_in=0.15))

    events = wire.events
    assert [e["event"] for e in events] == ["run.started", "run.failed"]
    assert events[-1]["data"]["code"] == "deadline_exceeded"
    assert executor.closed == 1
    assert not _leaked_tasks(before)
    assert run.run_id


@pytest.mark.asyncio
async def test_blocked_sends_cannot_postpone_the_deadline_or_the_cleanup() -> None:
    """The client never reads: the queue fills, the provider is no longer read,
    and the deadline still ends the run (the sender is cancelled, not awaited)."""
    before = set(asyncio.all_tasks())
    produced = 0

    async def flood(binding: RunBinding) -> AsyncGenerator[Any]:
        nonlocal produced
        while True:
            produced += 1
            yield TextDelta("x")
            await asyncio.sleep(0)

    executor = ScriptedExecutor(_finalizing_on_cancel(flood))
    wire = Wire(block_sends_after=0)  # the first body send never returns
    captured: list[RunBinding] = []
    original = executor.execute

    def capture(*args: Any, **kwargs: Any) -> AsyncGenerator[Any]:
        captured.append(kwargs["binding"])
        return original(*args, **kwargs)

    executor.execute = capture  # type: ignore[method-assign]
    started = asyncio.get_running_loop().time()
    await _serve(executor, wire, admitted=_admitted(deadline_in=0.2))
    elapsed = asyncio.get_running_loop().time() - started

    assert captured[0].abort == RunAbort("failed", "deadline_exceeded")
    assert captured[0].finalized is not None
    assert captured[0].finalized.terminal_code == "deadline_exceeded"
    assert executor.closed == 1
    # Bounded buffer: the queue, the frame held by the sender and the put that
    # was waiting; nothing grows without bound while the client is stalled.
    assert produced <= FAST.queue_frames + 4
    # The deadline plus the delivery grace, not the (infinite) client's pace.
    assert elapsed < 0.2 + FAST.delivery_grace + 1.0
    assert wire.events == []  # the stalled client received nothing
    assert not _leaked_tasks(before)


@pytest.mark.asyncio
async def test_a_stalled_client_does_not_hold_the_stream_open_after_the_run_ends() -> (
    None
):
    before = set(asyncio.all_tasks())
    wire = Wire(block_sends_after=1)  # the first event is delivered, then it stalls
    executor = ScriptedExecutor(_success)
    started = asyncio.get_running_loop().time()
    await _serve(executor, wire)
    elapsed = asyncio.get_running_loop().time() - started

    assert elapsed < FAST.delivery_grace + 1.0
    assert not wire.complete  # the connection is abandoned, not completed
    assert not _leaked_tasks(before)


@pytest.mark.asyncio
async def test_an_explicit_cancel_request_is_detected_by_the_supervisor() -> None:
    checks = FakeChecks()
    executor = ScriptedExecutor(_finalizing_on_cancel(_silent_forever))
    wire = Wire()

    async def request_cancel() -> None:
        await asyncio.sleep(0.1)
        checks.cancel = True

    asyncio.get_running_loop().create_task(request_cancel())
    await _serve(executor, wire, checks=checks)

    events = wire.events
    assert [e["event"] for e in events] == ["run.started", "run.cancelled"]
    assert events[-1]["data"]["code"] == "cancel_requested"
    assert checks.cancel_checks >= 3
    assert executor.closed == 1


@pytest.mark.asyncio
async def test_the_heartbeat_runs_while_the_provider_is_silent() -> None:
    checks = FakeChecks()
    executor = ScriptedExecutor(_finalizing_on_cancel(_silent_forever))
    wire = Wire()
    await _serve(executor, wire, checks=checks, admitted=_admitted(deadline_in=0.3))

    assert checks.heartbeats >= 3


@pytest.mark.asyncio
async def test_failing_supervisor_checks_do_not_stop_the_run() -> None:
    checks = FakeChecks()
    checks.fail = True

    async def script(binding: RunBinding) -> AsyncGenerator[Any]:
        yield TextDelta("a")
        await asyncio.sleep(0.15)
        yield TextDelta("b")
        _finalized(binding)

    wire = Wire()
    await _serve(ScriptedExecutor(script), wire, checks=checks)

    assert checks.cancel_checks >= 2
    assert [e["event"] for e in wire.events][-1] == "run.completed"


@pytest.mark.asyncio
async def test_the_stream_awaits_a_finalization_in_flight() -> None:
    """A cancelled run's shielded finalization completes before the stream ends,
    and its committed result is announced."""
    captured: list[RunBinding] = []

    async def script(binding: RunBinding) -> AsyncGenerator[Any]:
        captured.append(binding)
        try:
            yield ProviderAccepted("req-1")
            await asyncio.sleep(3_600)
        except asyncio.CancelledError:

            async def commit() -> None:
                await asyncio.sleep(0.1)
                _finalized(binding, "failed", "deadline_exceeded", None)

            binding.pending = asyncio.ensure_future(commit())
            await asyncio.shield(binding.pending)
            raise

    wire = Wire()
    await _serve(ScriptedExecutor(script), wire, admitted=_admitted(deadline_in=0.1))

    assert captured[0].pending is not None
    assert captured[0].pending.done()
    assert wire.events[-1]["event"] == "run.failed"


@pytest.mark.asyncio
async def test_cancelling_the_request_closes_the_run_and_leaks_nothing() -> None:
    before = set(asyncio.all_tasks())
    executor = ScriptedExecutor(_finalizing_on_cancel(_silent_forever))
    wire = Wire()
    task = asyncio.create_task(_serve(executor, wire))
    await asyncio.sleep(0.1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert executor.closed == 1
    assert not _leaked_tasks(before)


# --- pure terminal decision ---------------------------------------------------------


@pytest.mark.parametrize(
    ("outcome", "label", "partial", "abort", "expected"),
    [
        (_outcome(), "completed", "x", None, ("completed", None, "answer", "complete")),
        (
            _outcome(text=""),
            "completed",
            "",
            None,
            ("failed", "empty_response", "", "incomplete"),
        ),
        (
            _outcome(refusal="no"),
            "completed",
            "p",
            None,
            ("failed", "model_refused", "p", "incomplete"),
        ),
        (
            _outcome(
                status=OutcomeStatus.FAILED,
                error_code=ProviderErrorCode.TIMEOUT,
                text="",
            ),
            "failed",
            "part",
            None,
            ("failed", "provider_timeout", "part", "incomplete"),
        ),
        (
            _outcome(status=OutcomeStatus.INCOMPLETE, text=""),
            "incomplete",
            "part",
            None,
            ("failed", "incomplete_output", "part", "incomplete"),
        ),
        (
            _outcome(),
            "cancelled",
            "part",
            RunAbort("cancelled", "cancel_requested"),
            ("cancelled", "cancel_requested", "part", "incomplete"),
        ),
        (
            _outcome(),
            "cancelled",
            "part",
            RunAbort("failed", "deadline_exceeded"),
            ("failed", "deadline_exceeded", "part", "incomplete"),
        ),
        (
            _outcome(),
            "cancelled",
            "",
            None,
            ("cancelled", "client_disconnected", "", "incomplete"),
        ),
        (
            _outcome(),
            "interrupted",
            "",
            None,
            ("failed", "interrupted", "", "incomplete"),
        ),
        # A complete provider answer wins over a concurrent abort (D9 races).
        (
            _outcome(),
            "completed",
            "x",
            RunAbort("cancelled", "cancel_requested"),
            ("completed", None, "answer", "complete"),
        ),
    ],
)
def test_run_terminal_decision(
    outcome: AttemptOutcome,
    label: str,
    partial: str,
    abort: RunAbort | None,
    expected: tuple[str, str | None, str, str],
) -> None:
    terminal = run_terminal(outcome, label, partial, abort)

    assert (
        terminal.status,
        terminal.code,
        terminal.text,
        terminal.message_status,
    ) == expected


def test_a_refused_grant_fails_the_run_with_the_refusal_code() -> None:
    terminal = run_terminal(_outcome(), "refused", "", None, "model_not_enabled")

    assert (terminal.status, terminal.code, terminal.text) == (
        "failed",
        "model_not_enabled",
        "",
    )


def test_oversized_text_is_never_stored_as_a_complete_message() -> None:
    huge = "é" * 140_000  # 280,000 bytes, above the stored-message limit
    done = run_terminal(_outcome(text=huge), "completed", "é" * 10, None)
    cut = run_terminal(_outcome(), "cancelled", huge, None)

    assert (done.status, done.code, done.message_status) == (
        "failed",
        "output_too_large",
        "incomplete",
    )
    assert len(cut.text.encode()) <= 262_144


# --- the published contract ---------------------------------------------------------


RUN_PATH = "/api/v1/conversations/{conversation_id}/runs"


def test_openapi_publishes_the_run_events_as_text_event_stream() -> None:
    document = create_app().openapi()
    operation = document["paths"][RUN_PATH]["post"]
    ok = operation["responses"]["200"]["content"]
    schemas = document["components"]["schemas"]

    assert list(ok) == ["text/event-stream"]  # not JSON
    # The document is OpenAPI 3.1: itemSchema (3.2) is not used.
    assert document["openapi"].startswith("3.1.")
    assert ok["text/event-stream"] == {
        "schema": {"$ref": "#/components/schemas/RunEventUnion"}
    }
    union = schemas["RunEventUnion"]
    assert union["discriminator"]["propertyName"] == "type"
    assert set(union["discriminator"]["mapping"]) == set(EVENT_TYPES)
    for name in (
        "RunStartedEvent",
        "MessageDeltaEvent",
        "UsageUpdatedEvent",
        "RunCompletedEvent",
        "RunCancelledEvent",
        "RunFailedEvent",
        "FinalMessage",
    ):
        assert schemas[name]["additionalProperties"] is False
    assert operation["requestBody"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/RunCreateRequest"
    }


def test_openapi_documents_every_refusal_as_a_json_error() -> None:
    operation = create_app().openapi()["paths"][RUN_PATH]["post"]

    for status_code in ("404", "409", "413", "422", "429"):
        content = operation["responses"][status_code]["content"]
        assert list(content) == ["application/json"]
        assert content["application/json"]["schema"] == {
            "$ref": "#/components/schemas/ChatErrorResponse"
        }
    assert operation["responses"]["429"]["headers"]["Retry-After"]["required"]


def test_openapi_is_stable_when_built_twice() -> None:
    application = create_app()

    assert application.openapi() is application.openapi()


@pytest.mark.asyncio
async def test_an_unauthenticated_run_request_is_refused_before_anything_else() -> None:
    import httpx

    application = create_app()
    transport = httpx.ASGITransport(app=application, raise_app_exceptions=False)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as client:
        response = await client.post(
            f"/api/v1/conversations/{uuid.uuid4()}/runs",
            json={
                "client_request_id": str(uuid.uuid4()),
                "message": "hi",
                "selection": {"mode": "manual", "model_key": LUNA},
            },
        )

    # Authentication comes first; no chat runtime is needed to refuse it.
    assert response.status_code == 401
    assert response.headers["content-type"].startswith("application/json")


# --- blocked headers and slow supervisor checks (fix) ----------


@pytest.mark.asyncio
async def test_blocked_response_headers_cannot_postpone_deadline_or_cleanup() -> None:
    before = set(asyncio.all_tasks())
    executor = ScriptedExecutor(_finalizing_on_cancel(_silent_forever))
    wire = Wire(block_start=True)  # the client never reads even the headers
    started = asyncio.get_running_loop().time()
    await _serve(executor, wire, admitted=_admitted(deadline_in=0.2))
    elapsed = asyncio.get_running_loop().time() - started

    assert wire.messages == []  # nothing was ever accepted by the client
    assert executor.closed == 1
    assert elapsed < 0.2 + FAST.delivery_grace + 1.0
    assert not _leaked_tasks(before)


@pytest.mark.asyncio
async def test_a_disconnect_is_seen_while_the_headers_are_blocked() -> None:
    executor = ScriptedExecutor(_finalizing_on_cancel(_silent_forever))
    wire = Wire(block_start=True)
    task = asyncio.create_task(_serve(executor, wire))
    await asyncio.sleep(0.1)
    wire.disconnect()
    await task

    assert executor.closed == 1
    assert wire.messages == []


@pytest.mark.asyncio
async def test_a_hung_supervisor_check_cannot_postpone_the_deadline() -> None:
    before = set(asyncio.all_tasks())
    checks = FakeChecks()
    checks.hang = True  # the database read never returns
    slow = StreamTiming(
        cancel_check=0.02,
        heartbeat=10.0,
        deadline_slack=0.0,
        delivery_grace=0.3,
        check_timeout=60.0,  # far longer than the deadline
        queue_frames=4,
    )
    executor = ScriptedExecutor(_finalizing_on_cancel(_silent_forever))
    wire = Wire()
    started = asyncio.get_running_loop().time()
    await _serve(
        executor,
        wire,
        checks=checks,
        timing=slow,
        admitted=_admitted(deadline_in=0.2),
        limit=5.0,
    )
    elapsed = asyncio.get_running_loop().time() - started

    assert checks.cancel_checks == 1  # one in flight, never stacked
    assert [e["event"] for e in wire.events] == ["run.started", "run.failed"]
    assert wire.events[-1]["data"]["code"] == "deadline_exceeded"
    assert elapsed < 1.5
    assert not _leaked_tasks(before)  # the hung check was cancelled


@pytest.mark.asyncio
async def test_a_hung_check_cannot_postpone_a_disconnect() -> None:
    checks = FakeChecks()
    checks.hang = True
    executor = ScriptedExecutor(_finalizing_on_cancel(_silent_forever))
    wire = Wire()
    task = asyncio.create_task(_serve(executor, wire, checks=checks))
    await asyncio.sleep(0.15)
    wire.disconnect()
    await asyncio.wait_for(task, 2.0)

    assert executor.closed == 1


# --- supervision scheduling (fix 2) -----------------------------


@pytest.mark.asyncio
async def test_a_slow_check_does_not_make_the_supervisor_spin() -> None:
    """While a check is in flight the supervisor sleeps until it ends or the
    deadline; expired check intervals must not turn the wait into a busy loop."""
    checks = FakeChecks()
    checks.hang = True
    spin = StreamTiming(
        cancel_check=0.01,
        heartbeat=0.01,
        deadline_slack=0.0,
        delivery_grace=0.3,
        check_timeout=60.0,
        queue_frames=4,
    )
    waits = 0
    real_wait = asyncio.wait

    async def counting(*args: Any, **kwargs: Any) -> Any:
        nonlocal waits
        waits += 1
        return await real_wait(*args, **kwargs)

    executor = ScriptedExecutor(_finalizing_on_cancel(_silent_forever))
    wire = Wire()
    original = asyncio.wait
    asyncio.wait = counting
    try:
        await _serve(
            executor,
            wire,
            checks=checks,
            timing=spin,
            admitted=_admitted(deadline_in=0.5),
        )
    finally:
        asyncio.wait = original

    assert checks.cancel_checks == 1
    # A busy loop would wake thousands of times in half a second.
    assert waits < 25


@pytest.mark.asyncio
async def test_repeated_cancel_checks_cannot_starve_the_heartbeat() -> None:
    checks = FakeChecks()
    checks.delay = 0.02  # each check outlasts its interval: always due again
    tight = StreamTiming(
        cancel_check=0.01,  # due again as soon as one finishes
        heartbeat=0.05,
        deadline_slack=0.0,
        delivery_grace=0.3,
        check_timeout=1.0,
        queue_frames=4,
    )
    executor = ScriptedExecutor(_finalizing_on_cancel(_silent_forever))
    await _serve(
        executor,
        Wire(),
        checks=checks,
        timing=tight,
        admitted=_admitted(deadline_in=0.5),
    )

    assert checks.cancel_checks > 5
    assert checks.heartbeats >= 3
