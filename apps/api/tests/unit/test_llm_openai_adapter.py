"""OpenAI adapter: the real SDK against an httpx2 mock transport (Block 3.3).

No request leaves the process: every test injects ``httpx2.MockTransport``.
"""

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Callable
from typing import Any

import httpx2
import pytest
from openai.types.responses import ResponseUsage
from pydantic import BaseModel, ConfigDict, SecretStr

from app.infrastructure.llm import (
    AttemptFinished,
    AttemptOutcome,
    ExecutionEvidence,
    GatewayEvent,
    LLMGateway,
    OpenAIAdapter,
    OutcomeStatus,
    Provider,
    ProviderAccepted,
    ProviderErrorCode,
    StopReason,
    StructuredOutput,
    TextDelta,
    UsageBasis,
    UsageFlag,
    create_openai_client,
)
from app.infrastructure.llm.openai_adapter import normalize_openai_usage
from tests.support.llm import (
    SECRET_CONTENT,
    SOL,
    clock,
    enabled_registry,
    grant,
    request,
)

API_KEY = "placeholder-" + "0" * 24  # synthetic, not a credential
PROVIDER_SECRET = "SENSITIVE-PROVIDER-MESSAGE-91c2"  # noqa: S105 - synthetic marker

Handler = Callable[[httpx2.Request], Any]


def usage(**overrides: Any) -> dict[str, Any]:
    value: dict[str, Any] = {
        "input_tokens": 120,
        "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0},
        "output_tokens": 40,
        "output_tokens_details": {"reasoning_tokens": 0},
        "total_tokens": 160,
    }
    value.update(overrides)
    return value


def response(status: str = "completed", **fields: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "id": "resp_1",
        "object": "response",
        "status": status,
        "output": [{"type": "message", "id": "msg_1", "role": "assistant"}],
    }
    body.update(fields)
    return body


def sse(*events: dict[str, Any]) -> bytes:
    lines = []
    for number, event in enumerate(events):
        event = {"sequence_number": number, **event}
        lines.append(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n")
    return "".join(lines).encode()


def delta(text: str) -> dict[str, Any]:
    return {
        "type": "response.output_text.delta",
        "delta": text,
        "item_id": "msg_1",
        "output_index": 0,
        "content_index": 0,
        "logprobs": [],
    }


CREATED = {"type": "response.created", "response": response("in_progress")}


def stream_response(body: bytes | AsyncIterator[bytes]) -> httpx2.Response:
    return httpx2.Response(
        200,
        headers={"content-type": "text/event-stream", "x-request-id": "req_abc"},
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


def adapter_for(recorder: Recorder) -> OpenAIAdapter:
    http_client = httpx2.AsyncClient(transport=httpx2.MockTransport(recorder))
    return OpenAIAdapter(
        create_openai_client(SecretStr(API_KEY), http_client=http_client)
    )


async def run(
    handler: Handler, key: str = "openai:gpt-6-luna", **kwargs: Any
) -> tuple[list[GatewayEvent], AttemptOutcome, Recorder]:
    recorder = Recorder(handler)
    registry = enabled_registry()
    gateway = LLMGateway(
        registry, {Provider.OPENAI: adapter_for(recorder)}, clock=clock
    )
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
async def test_request_body_disables_storage_caching_tools_and_retries() -> None:
    body = sse(
        CREATED,
        delta("Hel"),
        delta("lo"),
        {"type": "response.completed", "response": response(usage=usage())},
    )
    events, outcome, recorder = await run(lambda _: stream_response(body))
    assert len(recorder.requests) == 1
    sent = recorder.requests[0]
    assert sent.method == "POST"
    assert str(sent.url) == "https://api.openai.com/v1/responses"
    assert sent.headers["authorization"] == f"Bearer {API_KEY}"
    payload = json.loads(sent.content)
    assert payload["model"] == "gpt-6-luna"
    assert payload["stream"] is True
    assert payload["store"] is False
    assert payload["background"] is False
    assert payload["service_tier"] == "default"
    assert payload["truncation"] == "disabled"
    assert payload["prompt_cache_options"] == {"mode": "explicit"}
    assert payload["max_output_tokens"] == 512
    assert payload["reasoning"] == {"effort": "none"}
    assert payload["instructions"] == "You are a test assistant."
    assert payload["input"] == [
        {"type": "message", "role": "user", "content": f"hello {SECRET_CONTENT}"}
    ]
    for absent in ("tools", "tool_choice", "text", "prompt_cache_key", "include"):
        assert absent not in payload
    assert "prompt_cache_breakpoint" not in sent.content.decode()

    assert [type(e) for e in events] == [
        ProviderAccepted,
        TextDelta,
        TextDelta,
        AttemptFinished,
    ]
    assert events[0] == ProviderAccepted("req_abc")
    assert outcome.status is OutcomeStatus.COMPLETED
    assert outcome.stop_reason is StopReason.END_TURN
    assert outcome.text == "Hello"
    assert outcome.provider_request_id == "req_abc"
    assert outcome.provider_response_id == "resp_1"
    assert outcome.usage_basis is UsageBasis.PROVIDER_REPORTED
    assert outcome.usage is not None
    assert outcome.usage.input_tokens == 120
    assert outcome.usage.output_tokens == 40
    assert outcome.usage.flags == frozenset()


@pytest.mark.asyncio
async def test_sol_sends_its_registry_effort() -> None:
    body = sse({"type": "response.completed", "response": response(usage=usage())})
    _, _, recorder = await run(lambda _: stream_response(body), SOL)
    payload = json.loads(recorder.requests[0].content)
    assert payload["model"] == "gpt-6.2-sol"
    assert payload["reasoning"] == {"effort": "low"}


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answer: str


@pytest.mark.asyncio
async def test_structured_output_sends_a_strict_json_schema() -> None:
    structured = StructuredOutput.from_model(Answer)
    body = sse(
        delta('{"answer": "ok"}'),
        {"type": "response.completed", "response": response(usage=usage())},
    )
    _, outcome, recorder = await run(
        lambda _: stream_response(body), structured=structured
    )
    payload = json.loads(recorder.requests[0].content)
    assert payload["text"]["format"]["type"] == "json_schema"
    assert payload["text"]["format"]["strict"] is True
    assert payload["text"]["format"]["name"] == "Answer"
    assert payload["text"]["format"]["schema"]["additionalProperties"] is False
    assert outcome.structured == Answer(answer="ok")


# --- terminal events and usage -------------------------------------------------


@pytest.mark.asyncio
async def test_incomplete_response_keeps_reported_usage() -> None:
    body = sse(
        delta("partial"),
        {
            "type": "response.incomplete",
            "response": response(
                "incomplete",
                incomplete_details={"reason": "max_output_tokens"},
                usage=usage(output_tokens=512, total_tokens=632),
            ),
        },
    )
    _, outcome, _ = await run(lambda _: stream_response(body))
    assert outcome.status is OutcomeStatus.INCOMPLETE
    assert outcome.stop_reason is StopReason.MAX_OUTPUT_TOKENS
    assert outcome.usage_basis is UsageBasis.PROVIDER_REPORTED
    assert outcome.text == "partial"


@pytest.mark.asyncio
async def test_refusal_is_reported_separately() -> None:
    body = sse(
        {
            "type": "response.refusal.delta",
            "delta": "I can't help with that.",
            "item_id": "msg_1",
            "output_index": 0,
            "content_index": 0,
        },
        {"type": "response.completed", "response": response(usage=usage())},
    )
    _, outcome, _ = await run(lambda _: stream_response(body))
    assert outcome.status is OutcomeStatus.COMPLETED
    assert outcome.stop_reason is StopReason.REFUSAL
    assert outcome.refusal == "I can't help with that."
    assert outcome.text == ""


@pytest.mark.asyncio
async def test_failed_response_maps_the_error_code_without_its_message() -> None:
    body = sse(
        {
            "type": "response.failed",
            "response": response(
                "failed",
                error={"code": "rate_limit_exceeded", "message": PROVIDER_SECRET},
            ),
        }
    )
    _, outcome, _ = await run(lambda _: stream_response(body))
    assert outcome.status is OutcomeStatus.FAILED
    assert outcome.error_code is ProviderErrorCode.RATE_LIMITED
    assert outcome.usage_basis is UsageBasis.MISSING
    assert outcome.execution is ExecutionEvidence.POSSIBLY_EXECUTED
    assert PROVIDER_SECRET not in repr(outcome)


@pytest.mark.asyncio
async def test_error_event_after_http_200_fails_without_usage() -> None:
    body = sse(
        delta("a"),
        {"type": "error", "code": "server_error", "message": PROVIDER_SECRET},
    )
    _, outcome, _ = await run(lambda _: stream_response(body))
    assert outcome.error_code is ProviderErrorCode.PROVIDER_ERROR
    assert outcome.usage is None
    assert outcome.text == "a"


@pytest.mark.asyncio
async def test_stream_without_terminal_event_is_interrupted() -> None:
    body = sse(CREATED, delta("a"))
    _, outcome, _ = await run(lambda _: stream_response(body))
    assert outcome.error_code is ProviderErrorCode.STREAM_INTERRUPTED
    assert outcome.usage_basis is UsageBasis.MISSING
    assert outcome.text == "a"
    assert outcome.provider_request_id == "req_abc"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "item_type", ["function_call", "custom_tool_call", "web_search_call"]
)
async def test_tool_requests_fail_the_attempt(item_type: str) -> None:
    body = sse(
        {
            "type": "response.output_item.added",
            "output_index": 0,
            "item": {"type": item_type, "id": "it_1"},
        },
        {"type": "response.completed", "response": response(usage=usage())},
    )
    _, outcome, _ = await run(lambda _: stream_response(body))
    assert outcome.error_code is ProviderErrorCode.UNEXPECTED_TOOL_REQUEST


@pytest.mark.asyncio
async def test_tool_item_only_in_the_final_response_fails_the_attempt() -> None:
    final = response(usage=usage(), output=[{"type": "function_call", "id": "f"}])
    body = sse({"type": "response.completed", "response": final})
    _, outcome, _ = await run(lambda _: stream_response(body))
    assert outcome.error_code is ProviderErrorCode.UNEXPECTED_TOOL_REQUEST
    assert outcome.usage_basis is UsageBasis.PROVIDER_REPORTED


def test_usage_normalization_resolves_cache_writes_into_disjoint_categories() -> None:
    reported = ResponseUsage.model_validate(
        usage(
            input_tokens=1_000,
            input_tokens_details={
                "cached_tokens": 300,
                "cache_write_tokens": 250,
                "cache_write_tokens_details": {
                    "ttl_30m_tokens": 200,
                    "ttl_12h_tokens": 50,
                },
            },
            output_tokens=90,
            output_tokens_details={"reasoning_tokens": 60},
            total_tokens=1_090,
        )
    )
    normalized = normalize_openai_usage(reported)
    assert normalized.input_tokens == 450
    assert normalized.cached_input_tokens == 300
    assert normalized.cache_write_tokens == 200
    assert normalized.cache_write_extended_tokens == 50
    assert normalized.total_input_tokens == 1_000
    assert normalized.output_tokens == 90
    assert normalized.reasoning_tokens == 60
    # Caching is disabled on every request, so any cache usage is flagged.
    assert normalized.flags == {
        UsageFlag.CACHE_READ_WHILE_DISABLED,
        UsageFlag.CACHE_WRITE_WHILE_DISABLED,
    }


def test_unattributed_cache_writes_count_as_the_expensive_category() -> None:
    reported = ResponseUsage.model_validate(
        usage(input_tokens_details={"cached_tokens": 0, "cache_write_tokens": 30})
    )
    normalized = normalize_openai_usage(reported)
    assert normalized.cache_write_extended_tokens == 30
    assert normalized.cache_write_tokens == 0
    assert normalized.input_tokens == 90
    assert UsageFlag.CACHE_WRITE_UNATTRIBUTED in normalized.flags


def test_inconsistent_and_unknown_usage_is_flagged_not_dropped() -> None:
    reported = ResponseUsage.model_validate(
        usage(
            input_tokens=10,
            input_tokens_details={"cached_tokens": 20, "cache_write_tokens": 0},
            total_tokens=999,
            audio_tokens=7,
        )
    )
    normalized = normalize_openai_usage(reported)
    assert normalized.input_tokens == 0
    assert normalized.cached_input_tokens == 20
    assert UsageFlag.INCONSISTENT_TOTALS in normalized.flags
    assert UsageFlag.UNKNOWN_FIELDS in normalized.flags
    assert normalized.unknown_fields == ("audio_tokens",)


# --- failures before and during the stream -------------------------------------


def raising(error: type[httpx2.TransportError]) -> Handler:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise error("transport detail", request=request)

    return handler


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [httpx2.ConnectError, httpx2.ConnectTimeout])
async def test_connection_establishment_failure_is_not_sent(
    error: type[httpx2.TransportError],
) -> None:
    events, outcome, recorder = await run(raising(error))
    assert len(events) == 1
    assert outcome.error_code is ProviderErrorCode.CONNECTION_FAILED
    assert outcome.execution is ExecutionEvidence.NOT_SENT
    assert len(recorder.requests) == 1  # no SDK retry


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error", "code"),
    [
        (httpx2.ReadTimeout, ProviderErrorCode.TIMEOUT),
        (httpx2.WriteTimeout, ProviderErrorCode.TIMEOUT),
        (httpx2.PoolTimeout, ProviderErrorCode.TIMEOUT),
        (httpx2.ReadError, ProviderErrorCode.PROVIDER_ERROR),
        (httpx2.WriteError, ProviderErrorCode.PROVIDER_ERROR),
        (httpx2.RemoteProtocolError, ProviderErrorCode.PROVIDER_ERROR),
    ],
)
async def test_other_transport_failures_are_possibly_executed(
    error: type[httpx2.TransportError], code: ProviderErrorCode
) -> None:
    _, outcome, recorder = await run(raising(error))
    assert outcome.error_code is code
    assert outcome.execution is ExecutionEvidence.POSSIBLY_EXECUTED
    assert len(recorder.requests) == 1


def status(
    code: int, error_code: str | None = None, headers: dict[str, str] | None = None
) -> Handler:
    body = {"error": {"message": PROVIDER_SECRET, "type": "x", "code": error_code}}
    return lambda _: httpx2.Response(
        code, json=body, headers={"x-request-id": "req_err", **(headers or {})}
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("handler", "expected", "retry_after"),
    [
        (
            status(429, "rate_limit_exceeded", {"retry-after": "7"}),
            "provider_rate_limited",
            7,
        ),
        (status(429, "insufficient_quota"), "provider_spend_blocked", None),
        (status(429, "credit_balance_exhausted"), "provider_spend_blocked", None),
        (status(429, "project_spend_limit_exceeded"), "provider_spend_blocked", None),
        (
            status(429, "organization_usage_limit_exceeded"),
            "provider_spend_blocked",
            None,
        ),
        (
            status(503, "server_is_overloaded", {"retry-after": "x"}),
            "provider_overloaded",
            None,
        ),
        (status(500), "provider_error", None),
        (status(401), "provider_error", None),
        (status(400), "provider_error", None),
        (
            status(307, headers={"location": "https://example.invalid/"}),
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
    assert outcome.provider_request_id == "req_err"
    assert len(recorder.requests) == 1  # no retry and no redirect followed


@pytest.mark.asyncio
async def test_transport_failure_mid_stream_is_possibly_executed() -> None:
    async def body() -> AsyncIterator[bytes]:
        yield sse(delta("a"))
        raise httpx2.ReadError("connection reset")

    _, outcome, _ = await run(lambda _: stream_response(body()))
    assert outcome.error_code is ProviderErrorCode.PROVIDER_ERROR
    assert outcome.execution is ExecutionEvidence.POSSIBLY_EXECUTED
    assert outcome.text == "a"
    assert outcome.provider_request_id == "req_abc"


@pytest.mark.asyncio
async def test_silent_provider_hits_the_idle_timeout_and_closes_the_stream() -> None:
    closed = asyncio.Event()

    async def body() -> AsyncIterator[bytes]:
        try:
            yield sse(delta("a"))
            await asyncio.sleep(10)
            yield b""
        finally:
            closed.set()

    _, outcome, _ = await run(lambda _: stream_response(body()), idle_seconds=0.05)
    assert outcome.error_code is ProviderErrorCode.TIMEOUT
    assert closed.is_set()


@pytest.mark.asyncio
async def test_no_secret_or_content_reaches_logs(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    await run(status(429, "rate_limit_exceeded"))
    await run(
        lambda _: stream_response(
            sse({"type": "error", "code": "x", "message": PROVIDER_SECRET})
        )
    )
    text = caplog.text
    assert "provider_rate_limited" in text
    for secret in (API_KEY, PROVIDER_SECRET, SECRET_CONTENT):
        assert secret not in text


# --- ambient SDK environment (Block 3.3 review) ---------------------------------


@pytest.mark.asyncio
async def test_ambient_openai_variables_do_not_change_the_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name, value in {
        "OPENAI_ORG_ID": "org-ambient",
        "OPENAI_PROJECT_ID": "proj-ambient",
        "OPENAI_API_KEY": "ambient-api-key-value",
        "OPENAI_ADMIN_KEY": "ambient-admin-key-value",
        "OPENAI_BASE_URL": "https://example.invalid/v1",
    }.items():
        monkeypatch.setenv(name, value)
    body = sse({"type": "response.completed", "response": response(usage=usage())})
    _, outcome, recorder = await run(lambda _: stream_response(body))
    assert outcome.status is OutcomeStatus.COMPLETED
    sent = recorder.requests[0]
    assert str(sent.url) == "https://api.openai.com/v1/responses"
    assert sent.headers["authorization"] == f"Bearer {API_KEY}"
    assert "openai-organization" not in sent.headers
    assert "openai-project" not in sent.headers
    assert "ambient" not in str(sent.headers).lower()


@pytest.mark.asyncio
async def test_openai_log_cannot_enable_sdk_debug_logging(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # What OPENAI_LOG=debug does when the SDK is imported.
    sdk_logger = logging.getLogger("openai")
    sdk_logger.setLevel(logging.DEBUG)
    caplog.set_level(logging.DEBUG)
    try:
        await run(status(429, "rate_limit_exceeded"))
        assert sdk_logger.level == logging.WARNING
        assert not [r for r in caplog.records if r.name.startswith("openai")]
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
            yield sse(delta("a"))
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
    adapter = OpenAIAdapter(
        create_openai_client(SecretStr(API_KEY), http_client=http_client)
    )
    registry = enabled_registry()
    gateway = LLMGateway(registry, {Provider.OPENAI: adapter}, clock=clock)
    return gateway.stream(grant(registry, "openai:gpt-6-luna"), request())


# --- lifecycle factory (Task 3.8.3 fix) -----------------------------------------------


@pytest.mark.asyncio
async def test_the_lifecycle_factory_builds_nothing_without_a_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from contextlib import AsyncExitStack

    from app.infrastructure.llm import openai_adapter as module

    def forbidden(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("a client was constructed without a key")

    monkeypatch.setattr(module, "create_openai_client", forbidden)
    async with AsyncExitStack() as stack:
        assert (
            module.open_openai_adapter(None, stack, connect_timeout_seconds=1.0) is None
        )


@pytest.mark.asyncio
async def test_the_lifecycle_factory_owns_and_closes_its_client() -> None:
    from contextlib import AsyncExitStack

    from app.infrastructure.llm.openai_adapter import OpenAIAdapter, open_openai_adapter

    stack = AsyncExitStack()
    adapter = open_openai_adapter(
        SecretStr("synthetic-key-0123456789abcdef"), stack, connect_timeout_seconds=1.0
    )

    assert isinstance(adapter, OpenAIAdapter)
    client = adapter._client
    assert not client.is_closed()
    await stack.aclose()  # shutdown, or a later startup failure
    assert client.is_closed()
