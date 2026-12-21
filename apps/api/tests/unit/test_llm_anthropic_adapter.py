"""Anthropic adapter: the real SDK against an httpx2 mock transport (Block 3.4).

No request leaves the process: every test injects ``httpx2.MockTransport``.
"""

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Callable
from typing import Any

import httpx2
import pytest
from anthropic.types import Usage
from pydantic import BaseModel, ConfigDict, SecretStr

from app.infrastructure.llm import (
    AmbientConfigurationError,
    AnthropicAdapter,
    AttemptFinished,
    AttemptOutcome,
    ExecutionEvidence,
    GatewayEvent,
    LLMGateway,
    OutcomeStatus,
    Provider,
    ProviderAccepted,
    ProviderErrorCode,
    ReasoningObservation,
    StopReason,
    StructuredOutput,
    TextDelta,
    UsageBasis,
    UsageFlag,
    UsageObserved,
    create_anthropic_client,
)
from app.infrastructure.llm.anthropic_adapter import normalize_anthropic_usage
from tests.support.llm import (
    SECRET_CONTENT,
    SONNET,
    clock,
    enabled_registry,
    grant,
    request,
)

HAIKU = "anthropic:claude-haiku-5-5"
API_KEY = "placeholder-" + "1" * 24  # synthetic, not a credential
PROVIDER_SECRET = "SENSITIVE-PROVIDER-MESSAGE-5d7e"  # noqa: S105 - synthetic marker

Handler = Callable[[httpx2.Request], Any]


def start_usage(**overrides: Any) -> dict[str, Any]:
    value: dict[str, Any] = {
        "input_tokens": 120,
        "output_tokens": 1,
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": 0,
        "cache_creation": {
            "ephemeral_5m_input_tokens": 0,
            "ephemeral_1h_input_tokens": 0,
        },
        "service_tier": "standard",
        "inference_geo": "global",
    }
    value.update(overrides)
    return value


def message_start(**usage: Any) -> dict[str, Any]:
    return {
        "type": "message_start",
        "message": {
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "content": [],
            "model": "claude-haiku-5-5",
            "stop_reason": None,
            "usage": start_usage(**usage),
        },
    }


def block_start(kind: str = "text", index: int = 0) -> dict[str, Any]:
    block: dict[str, Any] = {"type": kind}
    if kind == "text":
        block["text"] = ""
    elif kind == "thinking":
        block.update(thinking="", signature="")
    else:
        block.update(id="toolu_1", name="lookup", input={})
    return {"type": "content_block_start", "index": index, "content_block": block}


def text(value: str) -> dict[str, Any]:
    return {
        "type": "content_block_delta",
        "index": 0,
        "delta": {"type": "text_delta", "text": value},
    }


def message_delta(stop_reason: str = "end_turn", **usage: Any) -> dict[str, Any]:
    return {
        "type": "message_delta",
        "delta": {"stop_reason": stop_reason, "stop_sequence": None},
        "usage": {"output_tokens": 40, **usage},
    }


STOP = {"type": "message_stop"}
PING = {"type": "ping"}


def sse(*events: dict[str, Any]) -> bytes:
    return "".join(
        f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events
    ).encode()


def happy(*middle: dict[str, Any], stop_reason: str = "end_turn") -> bytes:
    return sse(
        message_start(),
        PING,
        block_start(),
        *middle,
        {"type": "content_block_stop", "index": 0},
        message_delta(stop_reason),
        STOP,
    )


def stream_response(body: bytes | AsyncIterator[bytes]) -> httpx2.Response:
    return httpx2.Response(
        200,
        headers={"content-type": "text/event-stream", "request-id": "req_an"},
        content=body,
    )


class Recorder:
    def __init__(self, handler: Handler) -> None:
        self.handler = handler
        self.requests: list[httpx2.Request] = []

    async def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        result = self.handler(request)
        if asyncio.iscoroutine(result):
            result = await result
        assert isinstance(result, httpx2.Response)
        return result


async def run(
    handler: Handler, key: str = HAIKU, **kwargs: Any
) -> tuple[list[GatewayEvent], AttemptOutcome, Recorder]:
    recorder = Recorder(handler)
    http_client = httpx2.AsyncClient(transport=httpx2.MockTransport(recorder))
    adapter = AnthropicAdapter(
        create_anthropic_client(SecretStr(API_KEY), http_client=http_client)
    )
    registry = enabled_registry()
    gateway = LLMGateway(registry, {Provider.ANTHROPIC: adapter}, clock=clock)
    structured = kwargs.pop("structured", None)
    g = grant(
        registry,
        key,
        structured_output_name=structured.name if structured else None,
        **kwargs,
    )
    events = [e async for e in gateway.stream(g, request(structured=structured))]
    final = events[-1]
    assert isinstance(final, AttemptFinished)
    return events, final.outcome, recorder


# --- request shape --------------------------------------------------------------


@pytest.mark.asyncio
async def test_haiku_request_disables_thinking_caching_tools_and_retries() -> None:
    body = happy(text("Hel"), text("lo"))
    events, outcome, recorder = await run(lambda _: stream_response(body))
    assert len(recorder.requests) == 1
    sent = recorder.requests[0]
    assert str(sent.url) == "https://api.anthropic.com/v1/messages"
    assert sent.headers["authorization"] == f"Bearer {API_KEY}"
    assert "x-api-key" not in sent.headers
    assert sent.headers["anthropic-version"] == "2026-10-21"
    assert "traceparent" not in sent.headers
    payload = json.loads(sent.content)
    assert payload == {
        "model": "claude-haiku-5-5",
        "max_tokens": 512,
        "system": "You are a test assistant.",
        "messages": [{"role": "user", "content": f"hello {SECRET_CONTENT}"}],
        "thinking": {"type": "disabled"},
        "service_tier": "standard_only",
        "inference_geo": "global",
        "stream": True,
    }
    assert [type(e) for e in events] == [
        ProviderAccepted,
        UsageObserved,
        TextDelta,
        TextDelta,
        UsageObserved,
        AttemptFinished,
    ]
    assert events[0] == ProviderAccepted("req_an")
    assert outcome.status is OutcomeStatus.COMPLETED
    assert outcome.stop_reason is StopReason.END_TURN
    assert outcome.text == "Hello"
    assert outcome.provider_response_id == "msg_1"
    assert outcome.usage_basis is UsageBasis.PROVIDER_REPORTED
    assert outcome.usage is not None
    assert (outcome.usage.input_tokens, outcome.usage.output_tokens) == (120, 40)
    assert outcome.usage.flags == frozenset()


@pytest.mark.asyncio
async def test_sonnet_uses_adaptive_thinking_and_thinking_keeps_the_stream_alive() -> (
    None
):
    async def body() -> AsyncIterator[bytes]:
        yield sse(message_start(), block_start("thinking"))
        for _ in range(5):  # longer than the idle timeout in total
            await asyncio.sleep(0.03)
            yield sse(
                {
                    "type": "content_block_delta",
                    "index": 0,
                    "delta": {"type": "thinking_delta", "thinking": "..."},
                }
            )
        yield sse(block_start("text", 1), text("ok"), message_delta(), STOP)

    events, outcome, recorder = await run(
        lambda _: stream_response(body()),
        SONNET,
        max_output_tokens=4_096,
        idle_seconds=0.1,
    )
    payload = json.loads(recorder.requests[0].content)
    assert payload["thinking"] == {"type": "adaptive"}
    assert payload["max_tokens"] == 4_096
    assert "output_config" not in payload  # provider-default effort
    assert outcome.status is OutcomeStatus.COMPLETED
    # Thinking is never passed on as text.
    assert [e.text for e in events if isinstance(e, TextDelta)] == ["ok"]


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answer: str


@pytest.mark.asyncio
async def test_structured_output_uses_output_config_format() -> None:
    structured = StructuredOutput.from_model(Answer)
    body = happy(text('{"answer": "ok"}'))
    _, outcome, recorder = await run(
        lambda _: stream_response(body), structured=structured
    )
    payload = json.loads(recorder.requests[0].content)
    assert payload["output_config"] == {
        "format": {"type": "json_schema", "schema": structured.schema}
    }
    assert outcome.structured == Answer(answer="ok")


# --- stop reasons and usage ------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("stop_reason", "status", "expected"),
    [
        ("max_tokens", OutcomeStatus.INCOMPLETE, StopReason.MAX_OUTPUT_TOKENS),
        (
            "model_context_window_exceeded",
            OutcomeStatus.INCOMPLETE,
            StopReason.CONTEXT_WINDOW_EXCEEDED,
        ),
        ("refusal", OutcomeStatus.COMPLETED, StopReason.REFUSAL),
        ("pause_turn", OutcomeStatus.INCOMPLETE, StopReason.OTHER),
    ],
)
async def test_stop_reasons_are_normalized(
    stop_reason: str, status: OutcomeStatus, expected: StopReason
) -> None:
    body = happy(text("partial"), stop_reason=stop_reason)
    _, outcome, _ = await run(lambda _: stream_response(body))
    assert outcome.status is status
    assert outcome.stop_reason is expected
    assert outcome.usage_basis is UsageBasis.PROVIDER_REPORTED
    if expected is StopReason.REFUSAL:
        assert outcome.refusal == "partial"


@pytest.mark.asyncio
async def test_refusal_is_not_validated_as_structured_output() -> None:
    structured = StructuredOutput.from_model(Answer)
    body = happy(text("I can't help with that."), stop_reason="refusal")
    _, outcome, _ = await run(lambda _: stream_response(body), structured=structured)
    assert outcome.status is OutcomeStatus.COMPLETED
    assert outcome.structured is None


@pytest.mark.asyncio
async def test_stream_without_message_stop_keeps_partial_usage() -> None:
    body = sse(message_start(), block_start(), text("a"), message_delta())
    _, outcome, _ = await run(lambda _: stream_response(body))
    assert outcome.error_code is ProviderErrorCode.STREAM_INTERRUPTED
    assert outcome.usage_basis is UsageBasis.PARTIAL
    assert outcome.usage is not None
    assert outcome.usage.output_tokens == 40
    assert outcome.text == "a"


@pytest.mark.asyncio
async def test_message_stop_without_message_delta_is_only_partial_usage() -> None:
    body = sse(message_start(), block_start(), text("a"), STOP)
    _, outcome, _ = await run(lambda _: stream_response(body))
    assert outcome.usage_basis is UsageBasis.PARTIAL


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body",
    [
        sse(message_start(), block_start("tool_use"), message_delta("tool_use"), STOP),
        sse(
            message_start(),
            block_start("server_tool_use"),
            message_delta("end_turn"),
            STOP,
        ),
        sse(message_start(), block_start(), message_delta("tool_use"), STOP),
    ],
)
async def test_tool_requests_fail_the_attempt(body: bytes) -> None:
    _, outcome, _ = await run(lambda _: stream_response(body))
    assert outcome.error_code is ProviderErrorCode.UNEXPECTED_TOOL_REQUEST


def test_usage_merges_start_and_cumulative_delta_with_cache_breakdown() -> None:
    start = Usage.model_validate(
        start_usage(
            input_tokens=100,
            cache_creation_input_tokens=30,
            cache_read_input_tokens=20,
            cache_creation={
                "ephemeral_5m_input_tokens": 10,
                "ephemeral_1h_input_tokens": 20,
            },
        )
    )
    delta = message_delta(
        output_tokens=90, output_tokens_details={"thinking_tokens": 60}
    )
    from anthropic.types import MessageDeltaUsage

    normalized = normalize_anthropic_usage(
        start,
        MessageDeltaUsage.model_validate(delta["usage"]),
        inference_geo="global",
    )
    assert normalized.input_tokens == 100
    assert normalized.cached_input_tokens == 20
    assert normalized.cache_write_tokens == 10
    assert normalized.cache_write_extended_tokens == 20
    assert normalized.total_input_tokens == 150
    assert normalized.output_tokens == 90
    assert normalized.reasoning_tokens == 60
    assert normalized.flags == {
        UsageFlag.CACHE_READ_WHILE_DISABLED,
        UsageFlag.CACHE_WRITE_WHILE_DISABLED,
    }


def test_unattributed_writes_and_unexpected_terms_are_flagged() -> None:
    start = Usage.model_validate(
        start_usage(
            cache_creation_input_tokens=25,
            cache_creation=None,
            inference_geo="us",
            surprise_tokens=3,
        )
    )
    normalized = normalize_anthropic_usage(start, None, inference_geo="global")
    assert normalized.cache_write_extended_tokens == 25
    assert {
        UsageFlag.CACHE_WRITE_UNATTRIBUTED,
        UsageFlag.UNEXPECTED_SERVICE_TERMS,
        UsageFlag.UNKNOWN_FIELDS,
    } <= normalized.flags
    assert normalized.unknown_fields == ("surprise_tokens",)


# --- failures ------------------------------------------------------------------


def raising(error: type[httpx2.TransportError]) -> Handler:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise error("transport detail", request=request)

    return handler


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error", "code", "execution"),
    [
        (httpx2.ConnectError, "provider_connection_failed", ExecutionEvidence.NOT_SENT),
        (
            httpx2.ConnectTimeout,
            "provider_connection_failed",
            ExecutionEvidence.NOT_SENT,
        ),
        (httpx2.ReadTimeout, "provider_timeout", ExecutionEvidence.POSSIBLY_EXECUTED),
        (httpx2.ReadError, "provider_error", ExecutionEvidence.POSSIBLY_EXECUTED),
        (httpx2.WriteError, "provider_error", ExecutionEvidence.POSSIBLY_EXECUTED),
    ],
)
async def test_transport_failures(
    error: type[httpx2.TransportError], code: str, execution: ExecutionEvidence
) -> None:
    _, outcome, recorder = await run(raising(error))
    assert outcome.error_code == code
    assert outcome.execution is execution
    assert len(recorder.requests) == 1  # no SDK retry


def status(
    code: int,
    error_type: str,
    message: str = PROVIDER_SECRET,
    error_code: str | None = None,
    headers: dict[str, str] | None = None,
) -> Handler:
    error: dict[str, Any] = {"type": error_type, "message": message}
    if error_code:
        error["details"] = {"error_code": error_code}
    body = {"type": "error", "error": error, "request_id": "req_body"}
    return lambda _: httpx2.Response(
        code, json=body, headers={"request-id": "req_err", **(headers or {})}
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("handler", "expected", "retry_after"),
    [
        (
            status(429, "rate_limit_error", headers={"retry-after": "9"}),
            "provider_rate_limited",
            9,
        ),
        (
            status(429, "rate_limit_error", error_code="enforced_spend_limit_reached"),
            "provider_spend_blocked",
            None,
        ),
        (
            status(
                400,
                "invalid_request_error",
                "You have reached your specified workspace API usage limits.",
            ),
            "provider_spend_blocked",
            None,
        ),
        (status(402, "billing_error"), "provider_spend_blocked", None),
        (status(529, "overloaded_error"), "provider_overloaded", None),
        (status(504, "timeout_error"), "provider_timeout", None),
        (status(500, "api_error"), "provider_error", None),
        (status(401, "authentication_error"), "provider_error", None),
        (status(400, "invalid_request_error"), "provider_error", None),
        (
            lambda _: httpx2.Response(
                307, headers={"location": "https://example.invalid/"}
            ),
            "provider_error",
            None,
        ),
    ],
)
async def test_http_errors_are_classified_and_never_retried(
    handler: Handler, expected: str, retry_after: int | None
) -> None:
    _, outcome, recorder = await run(handler)
    assert outcome.error_code == expected
    assert outcome.execution is ExecutionEvidence.POSSIBLY_EXECUTED
    assert outcome.usage_basis is UsageBasis.MISSING
    assert outcome.retry_after_seconds == retry_after
    assert len(recorder.requests) == 1


@pytest.mark.asyncio
async def test_error_event_after_http_200_keeps_partial_usage() -> None:
    body = sse(
        message_start(),
        block_start(),
        text("a"),
        {
            "type": "error",
            "error": {"type": "overloaded_error", "message": PROVIDER_SECRET},
        },
    )
    _, outcome, _ = await run(lambda _: stream_response(body))
    assert outcome.error_code is ProviderErrorCode.OVERLOADED
    assert outcome.execution is ExecutionEvidence.POSSIBLY_EXECUTED
    assert outcome.usage_basis is UsageBasis.PARTIAL
    assert outcome.text == "a"
    assert outcome.provider_request_id == "req_an"
    assert PROVIDER_SECRET not in repr(outcome)


@pytest.mark.asyncio
async def test_transport_failure_mid_stream_is_possibly_executed() -> None:
    async def body() -> AsyncIterator[bytes]:
        yield sse(message_start(), block_start(), text("a"))
        raise httpx2.ReadError("connection reset")

    _, outcome, _ = await run(lambda _: stream_response(body()))
    assert outcome.error_code is ProviderErrorCode.PROVIDER_ERROR
    assert outcome.execution is ExecutionEvidence.POSSIBLY_EXECUTED
    assert outcome.usage_basis is UsageBasis.PARTIAL


# --- ambient SDK configuration and logging -------------------------------------


@pytest.mark.asyncio
async def test_ambient_anthropic_variables_do_not_change_the_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name, value in {
        "ANTHROPIC_API_KEY": "ambient-api-key-value",
        "ANTHROPIC_AUTH_TOKEN": "ambient-auth-token-value",
        "ANTHROPIC_BASE_URL": "https://example.invalid",
        "ANTHROPIC_PROFILE": "ambient",
        "ANTHROPIC_OPEN_TELEMETRY_TRACES": "true",
        "ANTHROPIC_OPEN_TELEMETRY_CONTENT_MODE": "full",
    }.items():
        monkeypatch.setenv(name, value)
    _, outcome, recorder = await run(lambda _: stream_response(happy(text("x"))))
    assert outcome.status is OutcomeStatus.COMPLETED
    sent = recorder.requests[0]
    assert str(sent.url) == "https://api.anthropic.com/v1/messages"
    assert sent.headers["authorization"] == f"Bearer {API_KEY}"
    assert "x-api-key" not in sent.headers
    assert "ambient" not in str(sent.headers).lower()


def test_custom_headers_variable_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_CUSTOM_HEADERS", "anthropic-version: 2020-01-01")
    with pytest.raises(AmbientConfigurationError):
        create_anthropic_client(SecretStr(API_KEY))


@pytest.mark.asyncio
async def test_sdk_debug_logging_cannot_expose_request_content(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # What ANTHROPIC_LOG=debug, or a debug root logger, does to the SDK logger.
    sdk_logger = logging.getLogger("anthropic")
    sdk_logger.setLevel(logging.DEBUG)
    caplog.set_level(logging.DEBUG)
    try:
        await run(status(429, "rate_limit_error"))
        await run(lambda _: stream_response(happy(text("x"))))
        assert sdk_logger.level == logging.WARNING
        assert not [r for r in caplog.records if r.name.startswith("anthropic")]
        assert "provider_rate_limited" in caplog.text
        for secret in (API_KEY, PROVIDER_SECRET, SECRET_CONTENT):
            assert secret not in caplog.text
    finally:
        sdk_logger.setLevel(logging.NOTSET)


# --- cancellation (Block 3.4 closure) -------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("during", ["request", "stream"])
async def test_cancellation_propagates_and_is_not_a_provider_failure(
    during: str,
) -> None:
    started = asyncio.Event()
    closed = asyncio.Event()

    async def body() -> AsyncIterator[bytes]:
        try:
            yield sse(message_start(), block_start(), text("a"))
            started.set()
            await asyncio.sleep(10)
            yield b""
        finally:
            closed.set()

    async def handler(_: httpx2.Request) -> httpx2.Response:
        if during == "request":
            started.set()
            await asyncio.sleep(10)
        return stream_response(body())

    events: list[GatewayEvent] = []

    async def consume() -> None:
        async for event in await _gateway_stream(handler):
            events.append(event)

    task = asyncio.create_task(consume())
    await started.wait()
    await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    # No failed outcome is produced: the application settles a cancelled
    # attempt itself (ADR-0009 D14), never as a provider failure.
    assert not any(isinstance(e, AttemptFinished) for e in events)
    if during == "stream":
        assert closed.is_set()


async def _gateway_stream(handler: Handler) -> AsyncIterator[GatewayEvent]:
    recorder = Recorder(handler)
    http_client = httpx2.AsyncClient(transport=httpx2.MockTransport(recorder))
    adapter = AnthropicAdapter(
        create_anthropic_client(SecretStr(API_KEY), http_client=http_client)
    )
    registry = enabled_registry()
    gateway = LLMGateway(registry, {Provider.ANTHROPIC: adapter}, clock=clock)
    return gateway.stream(grant(registry, HAIKU), request())


# --- reasoning observation (Block 3.6 review) ---------------------------------


THINKING_SECRET = "SENSITIVE-THINKING-TEXT-5d1e"  # noqa: S105 - synthetic marker


def _thinking_stream(
    thinking_text: str, *, thinking_tokens: int | None, redacted: bool = False
) -> bytes:
    usage: dict[str, Any] = {"output_tokens": 300}
    if thinking_tokens is not None:
        usage["output_tokens_details"] = {"thinking_tokens": thinking_tokens}
    first: dict[str, Any] = (
        {
            "type": "content_block_start",
            "index": 0,
            "content_block": {"type": "redacted_thinking", "data": "opaque"},
        }
        if redacted
        else block_start("thinking")
    )
    deltas: list[dict[str, Any]] = (
        []
        if redacted
        else [
            {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "thinking_delta", "thinking": thinking_text},
            },
            {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "signature_delta", "signature": "sig-opaque"},
            },
        ]
    )
    return sse(
        message_start(),
        first,
        *deltas,
        {"type": "content_block_stop", "index": 0},
        block_start("text", index=1),
        {
            "type": "content_block_delta",
            "index": 1,
            "delta": {"type": "text_delta", "text": "240"},
        },
        {"type": "content_block_stop", "index": 1},
        {
            "type": "message_delta",
            "delta": {"stop_reason": "end_turn", "stop_sequence": None},
            "usage": usage,
        },
        STOP,
    )


@pytest.mark.parametrize(
    ("display_text", "thinking_tokens"),
    [("", 250), (THINKING_SECRET, 250)],
    ids=["display-omitted", "display-summarized"],
)
@pytest.mark.asyncio
async def test_thinking_blocks_are_observed_without_their_content(
    display_text: str, thinking_tokens: int
) -> None:
    body = _thinking_stream(display_text, thinking_tokens=thinking_tokens)
    _, outcome, _ = await run(
        lambda _: stream_response(body), key=SONNET, max_output_tokens=4_096
    )
    assert outcome.reasoning == ReasoningObservation(
        blocks=1, redacted_blocks=0, signatures=1, tokens_reported=True
    )
    assert outcome.usage is not None
    assert outcome.usage.reasoning_tokens == thinking_tokens
    assert outcome.text == "240"
    assert THINKING_SECRET not in repr(outcome)
    assert THINKING_SECRET not in outcome.text


@pytest.mark.asyncio
async def test_missing_thinking_count_is_not_reported_as_zero_evidence() -> None:
    body = _thinking_stream("", thinking_tokens=None)
    _, outcome, _ = await run(
        lambda _: stream_response(body), key=SONNET, max_output_tokens=4_096
    )
    assert outcome.usage is not None
    assert outcome.usage.reasoning_tokens == 0
    # The block was streamed, but no count was reported: 0 is not evidence.
    assert outcome.reasoning == ReasoningObservation(
        blocks=1, redacted_blocks=0, signatures=1, tokens_reported=False
    )


@pytest.mark.asyncio
async def test_redacted_thinking_blocks_are_counted() -> None:
    body = _thinking_stream("", thinking_tokens=120, redacted=True)
    _, outcome, _ = await run(
        lambda _: stream_response(body), key=SONNET, max_output_tokens=4_096
    )
    assert outcome.reasoning == ReasoningObservation(
        blocks=0, redacted_blocks=1, signatures=0, tokens_reported=True
    )


@pytest.mark.asyncio
async def test_no_thinking_reports_no_blocks() -> None:
    _, outcome, _ = await run(lambda _: stream_response(happy(text("ok"))))
    assert outcome.reasoning == ReasoningObservation(
        blocks=0, redacted_blocks=0, signatures=0, tokens_reported=False
    )


# --- lifecycle factory (Task 3.8.3 fix) -----------------------------------------------


@pytest.mark.asyncio
async def test_the_lifecycle_factory_builds_nothing_without_a_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from contextlib import AsyncExitStack

    from app.infrastructure.llm import anthropic_adapter as module

    def forbidden(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("a client was constructed without a key")

    monkeypatch.setattr(module, "create_anthropic_client", forbidden)
    async with AsyncExitStack() as stack:
        assert (
            module.open_anthropic_adapter(None, stack, connect_timeout_seconds=1.0)
            is None
        )


@pytest.mark.asyncio
async def test_the_lifecycle_factory_owns_and_closes_its_client() -> None:
    from contextlib import AsyncExitStack

    from app.infrastructure.llm.anthropic_adapter import (
        AnthropicAdapter,
        open_anthropic_adapter,
    )

    stack = AsyncExitStack()
    adapter = open_anthropic_adapter(
        SecretStr("synthetic-key-0123456789abcdef"), stack, connect_timeout_seconds=1.0
    )

    assert isinstance(adapter, AnthropicAdapter)
    client = adapter._client
    assert not client.is_closed()
    await stack.aclose()  # shutdown, or a later startup failure
    assert client.is_closed()
