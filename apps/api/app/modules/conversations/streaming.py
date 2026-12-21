"""SSE streaming of chat runs: request-scoped execution and delivery (Task 3.8.3).

ADR-0009 D9, D14 and the Block 3.8 requirements A and F. ``POST
/conversations/{id}/runs`` admits the run (transaction 1) before any response
header; ``RunEventResponse`` then owns everything that follows for as long as
the request lives. It is an ASGI response, not a generator behind
``StreamingResponse``: a generator that is never iterated, or suspended in a
blocked ``send``, can neither enforce a deadline nor clean up, so no part of
the lifecycle lives in one.

Three tasks, all created, supervised and awaited inside ``serve`` (no detached
execution, no background platform):

- the **producer** drives ``ChatExecutor.execute`` and puts SSE frames into a
  bounded queue; when the queue is full it waits, which stops reading the
  provider (backpressure) but never the supervisor;
- the **sender** takes frames from the queue and awaits ``send``; a client that
  does not read blocks only this task;
- the **supervisor** (``serve`` itself) enforces, independently of both: the
  run deadline, the cancel flag (a short read at most once a second), the
  heartbeat (a short write every ten seconds) and the client's disconnect. To
  stop a run it records the reason (``RunBinding.abort``) and cancels the
  producer, whose executor finalizes in a shielded transaction.

Terminal events (D9, F): the run's terminal state, its assistant message, the
attempt, the usage record and the settlement commit in one transaction first
(``RunBinding.finalized``); only then is one terminal frame offered to the
sender, for a bounded grace period. Delivery is best effort; the persisted
state is authoritative. A finalization that fails twice leaves the run
non-terminal and closes the stream without a terminal event (recovery, Task
3.8.4). A client that disconnects before the first iteration never causes a
provider request: the run is closed as ``cancelled`` (``client_disconnected``)
and its reservation is released.

Events (``RunEvent``) are published in OpenAPI as ``text/event-stream``.
Deltas are provisional; only the persisted message is the record. There is no
replay: a client that missed events reads the run.
"""

import asyncio
import logging
import uuid
from collections.abc import AsyncGenerator, Callable
from contextlib import aclosing
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Any, Final, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, RootModel
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.responses import Response
from starlette.types import Receive, Scope, Send

from app.config import Settings
from app.infrastructure.llm.contracts import (
    GatewayRefusalError,
    LLMRequest,
    TextDelta,
    TokenUsage,
    UsageObserved,
)
from app.modules.conversations.execution import (
    AdmissionRefusedError,
    AdmittedAttempt,
    AttemptNotClaimableError,
    ChatExecutor,
    ExecutionEvent,
    ExecutionPolicy,
    FinalizedRun,
    Principal,
    RunAbort,
    RunBinding,
)
from app.modules.conversations.infrastructure.runs import (
    cancel_requested,
    touch_heartbeat,
)
from app.modules.conversations.runs import AdmittedRun, ChatRunAdmission, RunLimits

_logger = logging.getLogger(__name__)

# Longest text of one ``message.delta`` event, in characters; longer provider
# chunks are split so that every queued frame stays small.
DELTA_CHUNK_CHARACTERS: Final = 4_096


# --- events (the published contract) -----------------------------------------------


class _Envelope(BaseModel):
    """Common fields of every event (D14): type, run, order and time."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    run_id: uuid.UUID
    sequence: int = Field(
        ge=1, description="Starts at 1 and increases by 1 within a stream."
    )
    timestamp: datetime


class RunDecision(BaseModel):
    """How the model was chosen (never budget or routing internals)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    mode: Literal["manual", "automatic"]
    requested_model_key: str | None
    policy: str | None
    reason: str


class RunStartedData(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    model_key: str = Field(description="The model that actually runs.")
    decision: RunDecision


class RunStartedEvent(_Envelope):
    """First event of every stream."""

    type: Literal["run.started"]
    data: RunStartedData


class MessageDeltaData(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    text: str


class MessageDeltaEvent(_Envelope):
    """Provisional text; only the persisted message is the record."""

    type: Literal["message.delta"]
    data: MessageDeltaData


class UsageUpdatedData(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    input_tokens: int
    output_tokens: int
    provisional: Literal[True] = Field(
        description="Usage seen so far; final figures come with the terminal event."
    )


class UsageUpdatedEvent(_Envelope):
    """Optional cumulative usage observed mid-stream (provisional)."""

    type: Literal["usage.updated"]
    data: UsageUpdatedData


class FinalMessage(BaseModel):
    """The persisted assistant message."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: uuid.UUID
    role: Literal["assistant"]
    status: Literal["complete", "incomplete"]
    position: int
    content: str
    created_at: datetime


class FinalUsage(BaseModel):
    """Usage of the final attempt as the provider reported it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    input_tokens: int
    cached_input_tokens: int
    output_tokens: int
    reasoning_tokens: int


class RunCompletedData(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    message: FinalMessage
    usage: FinalUsage | None


class RunCompletedEvent(_Envelope):
    """Terminal: the run completed; emitted after its commit."""

    type: Literal["run.completed"]
    data: RunCompletedData


class RunCancelledData(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    code: Literal["cancel_requested", "client_disconnected"]
    message: FinalMessage | None = Field(
        description="Partial text received so far, persisted as `incomplete`."
    )


class RunCancelledEvent(_Envelope):
    """Terminal: the run was cancelled; emitted after its commit."""

    type: Literal["run.cancelled"]
    data: RunCancelledData


class RunFailedData(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    code: str = Field(description="A safe, stable failure code.")
    message: FinalMessage | None = Field(
        description="Partial text received so far, persisted as `incomplete`."
    )


class RunFailedEvent(_Envelope):
    """Terminal: the run failed; emitted after its commit."""

    type: Literal["run.failed"]
    data: RunFailedData


RunEvent = Annotated[
    RunStartedEvent
    | MessageDeltaEvent
    | UsageUpdatedEvent
    | RunCompletedEvent
    | RunCancelledEvent
    | RunFailedEvent,
    Field(discriminator="type"),
]
TERMINAL_EVENT_TYPES: Final = ("run.completed", "run.cancelled", "run.failed")
EVENT_TYPES: Final = (
    "run.started",
    "message.delta",
    "usage.updated",
    *TERMINAL_EVENT_TYPES,
)


class RunEventUnion(RootModel[RunEvent]):
    """Any event of a run stream: the JSON `data` of each server-sent event, its
    `event` name being the envelope's `type`."""


def _final_message(run: FinalizedRun) -> FinalMessage | None:
    message = run.message
    if message is None:
        return None
    return FinalMessage(
        id=message.id,
        role="assistant",
        status=message.status,
        position=message.position,
        content=message.content,
        created_at=message.created_at,
    )


def _final_usage(usage: TokenUsage | None) -> FinalUsage | None:
    if usage is None:
        return None
    return FinalUsage(
        input_tokens=usage.input_tokens,
        cached_input_tokens=usage.cached_input_tokens,
        output_tokens=usage.output_tokens,
        reasoning_tokens=usage.reasoning_tokens,
    )


def encode_event(event: BaseModel) -> bytes:
    """One SSE frame: the event type and its JSON envelope."""
    kind = getattr(event, "type", "message")
    return f"event: {kind}\ndata: {event.model_dump_json()}\n\n".encode()


def chunks(text: str) -> list[str]:
    """``text`` in pieces of at most ``DELTA_CHUNK_CHARACTERS`` characters."""
    return [
        text[start : start + DELTA_CHUNK_CHARACTERS]
        for start in range(0, len(text), DELTA_CHUNK_CHARACTERS)
    ]


# --- collaborators ----------------------------------------------------------------


class RunExecutor(Protocol):
    """What the stream needs of ``ChatExecutor`` (a double in unit tests)."""

    def execute(
        self,
        principal: Principal,
        attempt: AdmittedAttempt,
        request: LLMRequest,
        *,
        binding: RunBinding | None = None,
    ) -> AsyncGenerator[ExecutionEvent]: ...

    async def abandon(
        self,
        principal: Principal,
        attempt: AdmittedAttempt,
        request: LLMRequest,
        binding: RunBinding,
    ) -> None: ...


class RunChecks(Protocol):
    """The supervisor's short database operations (D14)."""

    async def cancel_requested(self, run_id: uuid.UUID) -> bool: ...

    async def heartbeat(self, run_id: uuid.UUID) -> None: ...


class DatabaseRunChecks:
    """One pooled connection per check, returned at once; no transaction spans
    the provider's execution."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = session_factory

    async def cancel_requested(self, run_id: uuid.UUID) -> bool:
        async with self._sessions() as session:
            return await cancel_requested(session, run_id)

    async def heartbeat(self, run_id: uuid.UUID) -> None:
        async with self._sessions() as session, session.begin():
            await touch_heartbeat(session, run_id)


@dataclass(frozen=True, slots=True)
class StreamTiming:
    """Supervision intervals (D14). Seconds."""

    cancel_check: float = 1.0
    heartbeat: float = 10.0
    # The gateway enforces the same absolute deadline while it is being read;
    # this slack lets it report its own outcome first. The supervisor's
    # enforcement is the one that holds when nothing is being read.
    deadline_slack: float = 1.0
    # How long a committed terminal frame may wait for a client that reads slowly.
    delivery_grace: float = 5.0
    # A supervisor database check that takes longer is skipped, not awaited.
    check_timeout: float = 5.0
    queue_frames: int = 16


def _utc_now() -> datetime:
    return datetime.now(UTC)


async def _already_disconnected(receive: Receive) -> bool:
    """Whether the server already reports the client gone (no waiting)."""
    try:
        async with asyncio.timeout(0):
            message = await receive()
    except TimeoutError:
        return False
    return bool(message["type"] == "http.disconnect")


# --- one stream ----------------------------------------------------------------------


class _RunStream:
    """One run's execution and delivery; created per request, never reused."""

    def __init__(
        self,
        principal: Principal,
        admitted: AdmittedRun,
        executor: RunExecutor,
        checks: RunChecks,
        timing: StreamTiming,
        clock: Callable[[], datetime],
    ) -> None:
        self._principal = principal
        self._admitted = admitted
        self._executor = executor
        self._checks = checks
        self._timing = timing
        self._clock = clock
        self._binding = RunBinding(
            admitted.run_id,
            admitted.conversation_id,
            admitted.context_through_position + 2,
        )
        self._sequence = 0
        self._entered = False

    @property
    def binding(self) -> RunBinding:
        return self._binding

    # frames

    def _frame(self, build: Callable[[int], BaseModel]) -> bytes:
        self._sequence += 1
        return encode_event(build(self._sequence))

    def _started(self) -> bytes:
        decision = self._admitted.decision
        return self._frame(
            lambda sequence: RunStartedEvent(
                type="run.started",
                run_id=self._admitted.run_id,
                sequence=sequence,
                timestamp=self._clock(),
                data=RunStartedData(
                    model_key=self._admitted.attempt.model_key,
                    decision=RunDecision(
                        mode=decision.mode.value,
                        requested_model_key=decision.requested_model_key,
                        policy=decision.policy.value if decision.policy else None,
                        reason=decision.reason.value,
                    ),
                ),
            )
        )

    def _delta(self, text: str) -> bytes:
        return self._frame(
            lambda sequence: MessageDeltaEvent(
                type="message.delta",
                run_id=self._admitted.run_id,
                sequence=sequence,
                timestamp=self._clock(),
                data=MessageDeltaData(text=text),
            )
        )

    def _usage(self, usage: TokenUsage) -> bytes:
        return self._frame(
            lambda sequence: UsageUpdatedEvent(
                type="usage.updated",
                run_id=self._admitted.run_id,
                sequence=sequence,
                timestamp=self._clock(),
                data=UsageUpdatedData(
                    input_tokens=usage.input_tokens,
                    output_tokens=usage.output_tokens,
                    provisional=True,
                ),
            )
        )

    def _terminal(self, run: FinalizedRun) -> bytes:
        """The one terminal frame of a committed run."""
        run_id = self._admitted.run_id
        timestamp = self._clock()
        message = _final_message(run)
        if run.status == "completed" and message is not None:
            return self._frame(
                lambda sequence: RunCompletedEvent(
                    type="run.completed",
                    sequence=sequence,
                    data=RunCompletedData(
                        message=message, usage=_final_usage(run.usage)
                    ),
                    run_id=run_id,
                    timestamp=timestamp,
                )
            )
        if run.status == "cancelled" and run.terminal_code in (
            "cancel_requested",
            "client_disconnected",
        ):
            code: Literal["cancel_requested", "client_disconnected"] = (
                "cancel_requested"
                if run.terminal_code == "cancel_requested"
                else "client_disconnected"
            )
            return self._frame(
                lambda sequence: RunCancelledEvent(
                    type="run.cancelled",
                    sequence=sequence,
                    data=RunCancelledData(code=code, message=message),
                    run_id=run_id,
                    timestamp=timestamp,
                )
            )
        return self._frame(
            lambda sequence: RunFailedEvent(
                type="run.failed",
                sequence=sequence,
                data=RunFailedData(
                    code=run.terminal_code or "interrupted", message=message
                ),
                run_id=run_id,
                timestamp=timestamp,
            )
        )

    # tasks

    async def _produce(self, queue: "asyncio.Queue[bytes | None]") -> None:
        self._entered = True
        await queue.put(self._started())
        generator = self._executor.execute(
            self._principal,
            self._admitted.attempt,
            self._admitted.request,
            binding=self._binding,
        )
        try:
            async with aclosing(generator):
                async for event in generator:
                    if isinstance(event, TextDelta):
                        for piece in chunks(event.text):
                            await queue.put(self._delta(piece))
                    elif isinstance(event, UsageObserved):
                        await queue.put(self._usage(event.usage))
        except (AttemptNotClaimableError, GatewayRefusalError, AdmissionRefusedError):
            # Already settled or refused: the committed state, if any, decides.
            _logger.warning("chat run not executed run_id=%s", self._admitted.run_id)

    @staticmethod
    async def _pump(queue: "asyncio.Queue[bytes | None]", send: Send) -> None:
        # The response start is sent here, under the same supervision as every
        # later frame: a client that never reads even the headers blocks only
        # this task, never the deadline or the cleanup.
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [
                    (b"content-type", b"text/event-stream; charset=utf-8"),
                    (b"cache-control", b"no-store"),
                    (b"x-accel-buffering", b"no"),
                ],
            }
        )
        while True:
            frame = await queue.get()
            if frame is None:
                await send(
                    {"type": "http.response.body", "body": b"", "more_body": False}
                )
                return
            await send({"type": "http.response.body", "body": frame, "more_body": True})

    @staticmethod
    async def _watch(receive: Receive) -> None:
        while (await receive())["type"] != "http.disconnect":
            continue

    # supervision

    async def _check(self, kind: Literal["cancel", "heartbeat"]) -> bool:
        """One supervisor database check; True only for a requested cancel.

        Bounded by ``check_timeout`` and failure-tolerant: a check that is slow
        or fails changes nothing, and the next one is tried at its interval.
        """
        try:
            async with asyncio.timeout(self._timing.check_timeout):
                if kind == "cancel":
                    return await self._checks.cancel_requested(self._admitted.run_id)
                await self._checks.heartbeat(self._admitted.run_id)
        except (TimeoutError, SQLAlchemyError, OSError) as error:
            _logger.warning("%s check failed error_type=%s", kind, type(error).__name__)
        return False

    async def _supervise(
        self,
        producer: "asyncio.Task[None]",
        sender: "asyncio.Task[None]",
        watcher: "asyncio.Task[None]",
    ) -> bool:
        """Until the producer ends; True if the client is gone.

        The database checks run as their own tasks, never awaited inline, so a
        slow or hung check cannot postpone the deadline, a disconnect or the end
        of the producer; at most one is in flight, and it is cancelled on exit.
        """
        loop = asyncio.get_running_loop()
        timing = self._timing
        started = loop.time()
        remaining = (self._admitted.attempt.deadline_at - self._clock()).total_seconds()
        deadline = started + max(remaining, 0.0) + timing.deadline_slack
        next_check = started + timing.cancel_check
        next_beat = started + timing.heartbeat
        check: asyncio.Task[bool] | None = None
        kind: Literal["cancel", "heartbeat"] = "cancel"
        try:
            while not producer.done():
                waiting: set[asyncio.Future[Any]] = {producer, sender, watcher}
                if check is not None:
                    waiting.add(check)
                # A check in flight is waited for, or the deadline: the due
                # times of checks that cannot start yet never shorten the wait.
                wake = (
                    deadline
                    if check is not None
                    else min(deadline, next_check, next_beat)
                )
                await asyncio.wait(
                    waiting,
                    timeout=max(wake - loop.time(), 0.0),
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if producer.done():
                    break
                abort: RunAbort | None = None
                gone = watcher.done() or sender.done()
                now = loop.time()
                if check is not None and check.done():
                    if kind == "cancel" and not check.cancelled() and check.result():
                        abort = RunAbort("cancelled", "cancel_requested")
                    check = None
                if gone:
                    abort = RunAbort("cancelled", "client_disconnected")
                elif now >= deadline:
                    abort = RunAbort("failed", "deadline_exceeded")
                elif abort is None and check is None:
                    # The earliest due check goes first, so repeated cancel
                    # checks cannot starve the heartbeat.
                    due = sorted(
                        (when, name)
                        for when, name in (
                            (next_check, "cancel"),
                            (next_beat, "heartbeat"),
                        )
                        if when <= now
                    )
                    if due:
                        kind = "cancel" if due[0][1] == "cancel" else "heartbeat"
                        if kind == "cancel":
                            next_check = now + timing.cancel_check
                        else:
                            next_beat = now + timing.heartbeat
                        check = loop.create_task(
                            self._check(kind), name="chat-run-check"
                        )
                if abort is not None:
                    # The reason first, then the cancellation: the executor reads
                    # it in its shielded finalization.
                    self._binding.abort = abort
                    producer.cancel()
                    await asyncio.wait({producer})
                    return gone
            return False
        finally:
            if check is not None and not check.done():
                check.cancel()
                await asyncio.wait({check})

    async def _await_finalization(self) -> None:
        pending = self._binding.pending
        if pending is None:
            return
        await asyncio.wait({pending})
        if not pending.cancelled() and pending.exception() is not None:
            _logger.error(
                "chat run finalization failed run_id=%s error_type=%s",
                self._admitted.run_id,
                type(pending.exception()).__name__,
            )

    def _log_producer(self, producer: "asyncio.Task[None]") -> None:
        if producer.cancelled():
            return
        error = producer.exception()
        if error is not None:
            _logger.error(
                "chat run execution failed run_id=%s error_type=%s",
                self._admitted.run_id,
                type(error).__name__,
            )

    async def _deliver(
        self, queue: "asyncio.Queue[bytes | None]", sender: "asyncio.Task[None]"
    ) -> None:
        """Offer the committed terminal frame, then end the stream (best effort)."""
        final = self._binding.finalized
        frame = self._terminal(final) if final is not None and final.won else None
        try:
            async with asyncio.timeout(self._timing.delivery_grace):
                if frame is not None:
                    await queue.put(frame)
                await queue.put(None)
                await asyncio.wait({sender})
        except TimeoutError:
            _logger.warning(
                "chat run delivery timed out run_id=%s", self._admitted.run_id
            )

    async def _abandon(self) -> None:
        try:
            await self._executor.abandon(
                self._principal,
                self._admitted.attempt,
                self._admitted.request,
                self._binding,
            )
        except (
            AttemptNotClaimableError,
            AdmissionRefusedError,
            SQLAlchemyError,
            OSError,
        ) as error:
            _logger.error(
                "chat run abandon failed run_id=%s error_type=%s",
                self._admitted.run_id,
                type(error).__name__,
            )

    async def serve(self, receive: Receive, send: Send) -> None:
        """Run the request-scoped lifecycle; nothing outlives this call."""
        tasks: list[asyncio.Task[None]] = []
        producer: asyncio.Task[None] | None = None
        try:
            if await _already_disconnected(receive):
                return  # finally: no provider request, the run is closed
            loop = asyncio.get_running_loop()
            queue: asyncio.Queue[bytes | None] = asyncio.Queue(
                maxsize=self._timing.queue_frames
            )
            producer = loop.create_task(self._produce(queue), name="chat-run-execute")
            sender = loop.create_task(self._pump(queue, send), name="chat-run-send")
            watcher = loop.create_task(self._watch(receive), name="chat-run-watch")
            tasks = [watcher, sender, producer]
            gone = await self._supervise(producer, sender, watcher)
            await self._await_finalization()
            self._log_producer(producer)
            if not gone and not watcher.done() and not sender.done():
                await self._deliver(queue, sender)
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
            await self._await_finalization()
            if not self._entered:
                # Never iterated: the executor's cleanup never ran, so close
                # the run here (cancelled, reservation released).
                await self._abandon()


class RunEventResponse(Response):
    """The ``text/event-stream`` response of a run; owns the run's lifecycle."""

    media_type = "text/event-stream"

    def __init__(self, stream: _RunStream) -> None:
        super().__init__(None, media_type=self.media_type)
        self._stream = stream

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        await self._stream.serve(receive, send)


class RunStreamer:
    """Builds the stream of an admitted run (one per application)."""

    def __init__(
        self,
        executor: RunExecutor,
        checks: RunChecks,
        timing: StreamTiming = StreamTiming(),
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._executor = executor
        self._checks = checks
        self._timing = timing
        self._clock = clock

    def response(self, principal: Principal, admitted: AdmittedRun) -> RunEventResponse:
        return RunEventResponse(
            _RunStream(
                principal,
                admitted,
                self._executor,
                self._checks,
                self._timing,
                self._clock,
            )
        )


@dataclass(frozen=True, slots=True)
class ChatRuntime:
    """The lifespan-managed chat services (composition root, ADR-0009 D1)."""

    admission: ChatRunAdmission
    streamer: RunStreamer


def create_chat_runtime(
    session_factory: async_sessionmaker[AsyncSession],
    executor: ChatExecutor,
    policy: ExecutionPolicy,
    settings: Settings,
) -> ChatRuntime:
    """Wire admission and streaming around one executor (composition root)."""
    admission = ChatRunAdmission(
        session_factory,
        executor,
        policy,
        RunLimits(
            private_message_max_bytes=settings.chat_private_message_max_bytes,
            demo_message_max_bytes=settings.chat_demo_message_max_bytes,
            private_active_runs=settings.chat_private_active_runs_per_user,
            demo_active_runs=settings.chat_demo_active_runs_per_session,
        ),
    )
    return ChatRuntime(
        admission=admission,
        streamer=RunStreamer(executor, DatabaseRunChecks(session_factory)),
    )
