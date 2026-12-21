"""Anthropic provider adapter: native SDK, Messages API, streaming (Block 3.4).

ADR-0003 and ADR-0009 D2-D8, D18, D19:

- SDK retries off (``max_retries=0``), redirects off, bounded connect timeout,
  explicit key and base URL (no ``ANTHROPIC_API_KEY``, ``ANTHROPIC_AUTH_TOKEN``,
  profile, federation or ``ANTHROPIC_BASE_URL``), SDK tracing off (no
  ``ANTHROPIC_OPEN_TELEMETRY*``), SDK logger capped at ``WARNING`` (its debug
  log includes the request options). ``ANTHROPIC_CUSTOM_HEADERS`` would add
  headers to every request and can override ``anthropic-version``; the client
  factory refuses to start while it is set.
- Every request: ``stream: true``, no tools, no ``cache_control`` (Anthropic
  caches only on request), ``service_tier: "standard_only"`` and
  ``inference_geo`` from the registry's approved data handling (``global``).
  Thinking and effort come from the registry policy: Haiku 5.5 ``disabled`` at
  the provider-default effort, Sonnet 5.5 ``adaptive`` at the provider-default
  effort. Structured output uses ``output_config.format`` (``json_schema``).
- Usage: ``message_start`` carries the initial usage with the cache-write TTL
  breakdown; ``message_delta`` usage is cumulative. The usage is final only at
  ``message_stop`` after a ``message_delta``; anything earlier is ``PARTIAL``.
  The three input fields are separate (not nested), thinking is inside
  ``output_tokens``.
- A stream that ends without ``message_stop`` failed ("ends with no error").
- Only a transport failure to establish the connection is ``NOT_SENT``.

Provider messages, error bodies and request content are never logged, raised
or returned: only safe codes, HTTP status, error type, request IDs and
``Retry-After``.
"""

import logging
import os
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from dataclasses import replace
from typing import Any, Final, cast

import httpx2
from anthropic import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AsyncAnthropic,
    omit,
)
from anthropic.types import (
    MessageParam,
    OutputConfigParam,
    ThinkingConfigParam,
)
from pydantic import SecretStr

from app.infrastructure.llm.contracts import (
    AdapterEvent,
    AttemptFinished,
    AttemptOutcome,
    ExecutionEvidence,
    ExecutionGrant,
    LLMRequest,
    OutcomeStatus,
    ProviderAccepted,
    ProviderActivity,
    ProviderErrorCode,
    ReasoningObservation,
    StopReason,
    TextDelta,
    TokenUsage,
    UsageBasis,
    UsageFlag,
    UsageObserved,
)
from app.infrastructure.llm.provider_common import (
    attribute_cache_writes,
    build_http_client,
    cap_sdk_logger,
    connection_not_established,
    count,
    extra_fields,
    retry_after_seconds,
)
from app.infrastructure.llm.registry import ModelEntry, Provider

_logger = logging.getLogger(__name__)

ANTHROPIC_BASE_URL: Final = "https://api.anthropic.com"
_SDK_LOGGER: Final = "anthropic"
_CUSTOM_HEADERS_VARIABLE: Final = "ANTHROPIC_CUSTOM_HEADERS"
# Content blocks a chat response may contain; anything else is a tool call or
# a server tool that chat never executes (D18).
_ALLOWED_BLOCKS: Final = frozenset({"text", "thinking", "redacted_thinking"})
_TOOL_DELTAS: Final = frozenset({"input_json_delta"})
# Tier spend cap and credit errors (D8): provider_spend_blocked, never retried.
_SPEND_ERROR_CODES: Final = frozenset({"enforced_spend_limit_reached"})
# A reached workspace or user-set spend limit is a 400 identified only by its
# message ("You have reached your specified workspace API usage limits"). This
# is a heuristic on documented wording, not a provider contract: a reworded
# message falls back to provider_error, which is settled the same conservative
# way and is not retried either. The message is inspected and never kept.
_SPEND_MESSAGE_MARKERS: Final = ("usage limit", "spend limit")
_STANDARD_TERMS: Final = {"service_tier": "standard", "speed": "standard"}


class AmbientConfigurationError(RuntimeError):
    """Ambient SDK configuration would change the approved request setup."""


def create_anthropic_client(
    api_key: SecretStr,
    *,
    connect_timeout_seconds: float = 5.0,
    read_timeout_seconds: float = 30.0,
    http_client: httpx2.AsyncClient | None = None,
) -> AsyncAnthropic:
    """The SDK client: no SDK retries, no redirects, bounded timeouts.

    Raises ``AmbientConfigurationError`` if ``ANTHROPIC_CUSTOM_HEADERS`` is set.
    ``http_client`` lets tests inject a mock transport.
    """
    if os.environ.get(_CUSTOM_HEADERS_VARIABLE) is not None:
        raise AmbientConfigurationError(
            f"{_CUSTOM_HEADERS_VARIABLE} must not be set for the Anthropic adapter"
        )
    cap_sdk_logger(_SDK_LOGGER)
    timeout, default_client = build_http_client(
        connect_timeout_seconds, read_timeout_seconds
    )
    return AsyncAnthropic(
        api_key=api_key.get_secret_value(),
        base_url=ANTHROPIC_BASE_URL,
        max_retries=0,
        timeout=timeout,
        http_client=http_client or default_client,
        # Given explicitly, so no ANTHROPIC_OPEN_TELEMETRY* variable applies.
        open_telemetry={"traces": False, "propagation": False},
    )


def _is_spend_error(exc: APIStatusError) -> bool:
    if exc.status_code == 402 or exc.type == "billing_error":
        return True
    if exc.error_code in _SPEND_ERROR_CODES:
        return True
    message = (exc.api_message or "").lower()
    return exc.status_code in (400, 429) and any(
        marker in message for marker in _SPEND_MESSAGE_MARKERS
    )


def _status_error_code(exc: APIStatusError) -> ProviderErrorCode:
    if _is_spend_error(exc):
        return ProviderErrorCode.SPEND_BLOCKED
    if exc.status_code == 429 or exc.type == "rate_limit_error":
        return ProviderErrorCode.RATE_LIMITED
    if exc.status_code in (503, 529) or exc.type == "overloaded_error":
        return ProviderErrorCode.OVERLOADED
    if exc.status_code == 504 or exc.type == "timeout_error":
        return ProviderErrorCode.TIMEOUT
    return ProviderErrorCode.PROVIDER_ERROR


def outcome_from_exception(
    exc: BaseException, *, request_id: str | None = None
) -> AttemptOutcome:
    """A failed outcome for an SDK or transport exception; no message is kept."""
    retry_after = None
    execution = ExecutionEvidence.POSSIBLY_EXECUTED
    if isinstance(exc, APIConnectionError) and connection_not_established(exc):
        code = ProviderErrorCode.CONNECTION_FAILED
        execution = ExecutionEvidence.NOT_SENT
    elif isinstance(exc, APITimeoutError):
        code = ProviderErrorCode.TIMEOUT
    elif isinstance(exc, APIStatusError):
        code = _status_error_code(exc)
        request_id = exc.request_id or request_id
        retry_after = retry_after_seconds(exc.response.headers)
    else:
        code = ProviderErrorCode.PROVIDER_ERROR
    _logger.warning(
        "anthropic attempt failed code=%s error_type=%s status=%s request_id=%s",
        code.value,
        type(exc).__name__,
        getattr(exc, "status_code", None),
        request_id,
    )
    return AttemptOutcome(
        status=OutcomeStatus.FAILED,
        execution=execution,
        usage_basis=UsageBasis.MISSING,
        usage=None,
        error_code=code,
        provider_request_id=request_id,
        retry_after_seconds=retry_after,
    )


def normalize_anthropic_usage(
    start: object | None, delta: object | None, *, inference_geo: str
) -> TokenUsage:
    """Merge ``message_start`` and cumulative ``message_delta`` usage.

    A field present in the delta replaces the start value (cumulative). The
    5-minute and 1-hour write breakdown is only in ``message_start``. Input
    categories are separate and already disjoint. Anomalies are flagged.
    """
    flags: set[UsageFlag] = set()

    def latest(name: str) -> int:
        for source in (delta, start):
            if getattr(source, name, None) is not None:
                return count(source, name)
        return 0

    breakdown = getattr(start, "cache_creation", None)
    write_5m, write_1h = attribute_cache_writes(
        latest("cache_creation_input_tokens"),
        count(breakdown, "ephemeral_5m_input_tokens"),
        count(breakdown, "ephemeral_1h_input_tokens"),
        flags,
    )
    cached = latest("cache_read_input_tokens")
    if cached:
        flags.add(UsageFlag.CACHE_READ_WHILE_DISABLED)
    output = latest("output_tokens")
    details = getattr(delta, "output_tokens_details", None) or getattr(
        start, "output_tokens_details", None
    )
    thinking = count(details, "thinking_tokens")
    if thinking > output:
        flags.add(UsageFlag.INCONSISTENT_TOTALS)
    expected_terms = {**_STANDARD_TERMS, "inference_geo": inference_geo}
    for name, expected in expected_terms.items():
        reported = getattr(start, name, None)
        if reported is not None and reported != expected:
            flags.add(UsageFlag.UNEXPECTED_SERVICE_TERMS)
    unknown = (
        extra_fields("", start)
        + extra_fields("cache_creation.", breakdown)
        + extra_fields("", delta)
        + extra_fields("output_tokens_details.", details)
    )
    if unknown:
        flags.add(UsageFlag.UNKNOWN_FIELDS)
    return TokenUsage(
        input_tokens=latest("input_tokens"),
        cached_input_tokens=cached,
        cache_write_tokens=write_5m,
        cache_write_extended_tokens=write_1h,
        output_tokens=output,
        reasoning_tokens=thinking,
        flags=frozenset(flags),
        unknown_fields=tuple(dict.fromkeys(unknown)),
    )


def _messages(request: LLMRequest) -> list[MessageParam]:
    return [
        cast(MessageParam, {"role": m.role, "content": m.content})
        for m in request.messages
    ]


def _output_config(grant: ExecutionGrant, request: LLMRequest) -> Any:
    config: dict[str, Any] = {}
    if grant.reasoning.effort is not None:
        config["effort"] = grant.reasoning.effort
    if request.structured_output is not None:
        config["format"] = {
            "type": "json_schema",
            "schema": dict(request.structured_output.schema),
        }
    return cast(OutputConfigParam, config) if config else omit


def _thinking(grant: ExecutionGrant) -> Any:
    mode = grant.reasoning.thinking
    if mode is None:
        return omit
    return cast(ThinkingConfigParam, {"type": mode.value})


_STOP_REASONS: Final = {
    "end_turn": (OutcomeStatus.COMPLETED, StopReason.END_TURN),
    "stop_sequence": (OutcomeStatus.COMPLETED, StopReason.OTHER),
    "refusal": (OutcomeStatus.COMPLETED, StopReason.REFUSAL),
    "max_tokens": (OutcomeStatus.INCOMPLETE, StopReason.MAX_OUTPUT_TOKENS),
    "model_context_window_exceeded": (
        OutcomeStatus.INCOMPLETE,
        StopReason.CONTEXT_WINDOW_EXCEEDED,
    ),
    "pause_turn": (OutcomeStatus.INCOMPLETE, StopReason.OTHER),
}


class _StreamState:
    """Accumulates one Messages stream and builds the terminal outcome."""

    def __init__(self, request_id: str | None, inference_geo: str) -> None:
        self.request_id = request_id
        self.inference_geo = inference_geo
        self.response_id: str | None = None
        self.text: list[str] = []
        self.start_usage: object | None = None
        self.delta_usage: object | None = None
        self.stop_reason: str | None = None
        # Reasoning metadata only; thinking text and signatures are never kept.
        self.thinking_blocks = 0
        self.redacted_thinking_blocks = 0
        self.signatures = 0

    def reasoning(self) -> ReasoningObservation:
        reported = any(
            isinstance(
                getattr(
                    getattr(u, "output_tokens_details", None), "thinking_tokens", None
                ),
                int,
            )
            for u in (self.delta_usage, self.start_usage)
        )
        return ReasoningObservation(
            blocks=self.thinking_blocks,
            redacted_blocks=self.redacted_thinking_blocks,
            signatures=self.signatures,
            tokens_reported=reported,
        )

    def usage(self) -> TokenUsage | None:
        if self.start_usage is None and self.delta_usage is None:
            return None
        return normalize_anthropic_usage(
            self.start_usage, self.delta_usage, inference_geo=self.inference_geo
        )

    def outcome(
        self,
        status: OutcomeStatus,
        *,
        stop_reason: StopReason | None = None,
        error_code: ProviderErrorCode | None = None,
        final: bool = False,
    ) -> AttemptOutcome:
        usage = self.usage()
        if usage is None:
            basis = UsageBasis.MISSING
        elif final and self.delta_usage is not None:
            basis = UsageBasis.PROVIDER_REPORTED
        else:
            basis = UsageBasis.PARTIAL
        text = "".join(self.text)
        return AttemptOutcome(
            status=status,
            execution=ExecutionEvidence.POSSIBLY_EXECUTED,
            usage_basis=basis,
            usage=usage,
            stop_reason=stop_reason,
            error_code=error_code,
            text=text,
            # Anthropic has no separate refusal channel: the streamed text is
            # the refusal, and it is never validated as structured output.
            refusal=text if stop_reason is StopReason.REFUSAL else None,
            provider_request_id=self.request_id,
            provider_response_id=self.response_id,
            reasoning=self.reasoning(),
        )

    def tool_request(self) -> AttemptOutcome:
        return self.outcome(
            OutcomeStatus.FAILED, error_code=ProviderErrorCode.UNEXPECTED_TOOL_REQUEST
        )

    def handle(self, event: object) -> AdapterEvent | AttemptOutcome:
        kind = getattr(event, "type", None)
        if kind == "message_start":
            message = getattr(event, "message", None)
            if isinstance(getattr(message, "id", None), str):
                self.response_id = getattr(message, "id", None)
            self.start_usage = getattr(message, "usage", None)
            usage = self.usage()
            return UsageObserved(usage) if usage else ProviderActivity()
        if kind == "content_block_start":
            block = getattr(event, "content_block", None)
            block_type = getattr(block, "type", None)
            if block_type not in _ALLOWED_BLOCKS:
                return self.tool_request()
            if block_type == "thinking":
                self.thinking_blocks += 1
            elif block_type == "redacted_thinking":
                self.redacted_thinking_blocks += 1
            return ProviderActivity()
        if kind == "content_block_delta":
            delta = getattr(event, "delta", None)
            delta_type = getattr(delta, "type", None)
            if delta_type == "text_delta":
                text = getattr(delta, "text", "")
                self.text.append(text)
                return TextDelta(text)
            if delta_type in _TOOL_DELTAS:
                return self.tool_request()
            if delta_type == "signature_delta":
                self.signatures += 1
            return ProviderActivity()  # thinking, signature, citations
        if kind == "message_delta":
            self.stop_reason = getattr(
                getattr(event, "delta", None), "stop_reason", None
            )
            self.delta_usage = getattr(event, "usage", None)
            if self.stop_reason == "tool_use":
                return self.tool_request()
            usage = self.usage()
            return UsageObserved(usage) if usage else ProviderActivity()
        if kind == "message_stop":
            status, stop_reason = _STOP_REASONS.get(
                self.stop_reason or "", (OutcomeStatus.INCOMPLETE, StopReason.OTHER)
            )
            return self.outcome(status, stop_reason=stop_reason, final=True)
        return ProviderActivity()


def open_anthropic_adapter(
    api_key: SecretStr | None,
    stack: AsyncExitStack,
    *,
    connect_timeout_seconds: float,
) -> "AnthropicAdapter | None":
    """The adapter for a configured key, whose client ``stack`` closes (lifecycle).

    Without a key nothing is constructed and ``None`` is returned. The client is
    registered on ``stack`` the moment it exists, so the caller's ``stack`` closes
    it on shutdown and on a later startup failure. No request is sent here.
    """
    if api_key is None:
        return None
    client = create_anthropic_client(
        api_key, connect_timeout_seconds=connect_timeout_seconds
    )
    stack.push_async_callback(client.close)
    return AnthropicAdapter(client)


class AnthropicAdapter:
    """Executes a revalidated grant with the Messages API (streaming)."""

    def __init__(self, client: AsyncAnthropic) -> None:
        self._client = client

    @property
    def provider(self) -> Provider:
        return Provider.ANTHROPIC

    async def stream(
        self, grant: ExecutionGrant, entry: ModelEntry, request: LLMRequest
    ) -> AsyncIterator[AdapterEvent]:
        inference_geo = entry.data_handling.inference_geography
        try:
            stream = await self._client.messages.create(
                model=entry.spec.provider_model_id,
                max_tokens=grant.max_output_tokens,
                system=request.instructions,
                messages=_messages(request),
                thinking=_thinking(grant),
                output_config=_output_config(grant, request),
                service_tier="standard_only",
                inference_geo=inference_geo,
                stream=True,
            )
        except Exception as exc:  # every failure becomes a safe outcome
            yield AttemptFinished(outcome_from_exception(exc))
            return

        state = _StreamState(stream.response.headers.get("request-id"), inference_geo)
        try:
            yield ProviderAccepted(state.request_id)
            async for event in stream:
                result = state.handle(event)
                if isinstance(result, AttemptOutcome):
                    if result.error_code is not None:
                        _logger.warning(
                            "anthropic attempt ended code=%s request_id=%s",
                            result.error_code.value,
                            state.request_id,
                        )
                    yield AttemptFinished(result)
                    return
                yield result
            # The server can close the stream "with no error"; without
            # message_stop the response is unfinished.
            yield AttemptFinished(
                state.outcome(
                    OutcomeStatus.FAILED,
                    error_code=ProviderErrorCode.STREAM_INTERRUPTED,
                )
            )
        except Exception as exc:  # SDK error event, transport or parsing
            failed = outcome_from_exception(exc, request_id=state.request_id)
            partial = state.outcome(OutcomeStatus.FAILED, error_code=failed.error_code)
            # After HTTP 200 the request was sent: never NOT_SENT.
            yield AttemptFinished(
                replace(
                    partial,
                    error_code=(
                        ProviderErrorCode.PROVIDER_ERROR
                        if failed.error_code is ProviderErrorCode.CONNECTION_FAILED
                        else failed.error_code
                    ),
                    retry_after_seconds=failed.retry_after_seconds,
                )
            )
        finally:
            await stream.close()
