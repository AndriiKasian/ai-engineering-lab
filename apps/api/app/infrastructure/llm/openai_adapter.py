"""OpenAI provider adapter: native SDK, Responses API, streaming (Block 3.3).

ADR-0003 (native SDK behind the gateway) and ADR-0009 D8, D18, D19:

- SDK retries off (``max_retries=0``), redirects off, bounded connect timeout.
- Every request: ``stream: true``, ``store: false``, ``background: false``,
  ``service_tier: "default"``, ``truncation: "disabled"``, no tools, and
  ``prompt_cache_options.mode: "explicit"`` with no breakpoints. For GPT-5.6
  and later the default mode is ``implicit`` (one automatic breakpoint, with
  cache writes); in explicit mode with no breakpoints "the request does not use
  prompt caching or create cache writes" (prompt-caching guide and SDK types,
  read 2026-12-15).
- Usage arrives only in the ``response`` object of the terminal
  ``response.completed`` / ``response.incomplete`` / ``response.failed``
  events (SDK types 3.66.0; the streaming guide does not say where usage is).
  ``error`` events and streams that end without a terminal event have no usage.
- Cache writes: ``usage.input_tokens_details.cache_write_tokens`` with the
  ``cache_write_tokens_details.ttl_30m_tokens`` / ``ttl_12h_tokens`` breakdown;
  cached reads and writes are inside ``input_tokens``; reasoning is inside
  ``output_tokens``.
- Only a transport failure to establish the connection (``httpx2.ConnectError``
  or ``httpx2.ConnectTimeout`` under the SDK's connection errors) is
  ``NOT_SENT``. Every other failure is possibly executed.

Provider error messages and bodies are never logged, raised or returned: only
safe codes, HTTP status, request IDs and ``Retry-After``.
"""

import logging
from collections.abc import AsyncIterator, Iterable
from typing import Any, Final, cast

import httpx2
from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AsyncOpenAI,
    OpenAIError,
    omit,
)
from openai.types.responses import (
    ResponseInputParam,
    ResponseTextConfigParam,
    ResponseUsage,
)
from openai.types.shared_params import Reasoning
from pydantic import SecretStr

from app.infrastructure.llm.contracts import (
    AttemptFinished,
    AttemptOutcome,
    ExecutionEvidence,
    ExecutionGrant,
    GatewayEvent,
    LLMRequest,
    OutcomeStatus,
    ProviderAccepted,
    ProviderErrorCode,
    StopReason,
    TextDelta,
    TokenUsage,
    UsageBasis,
    UsageFlag,
)
from app.infrastructure.llm.registry import ModelEntry, Provider

_logger = logging.getLogger(__name__)

OPENAI_BASE_URL: Final = "https://api.openai.com/v1"
# The SDK fills these headers from OPENAI_ORG_ID / OPENAI_PROJECT_ID when the
# client gets no value; omitting them on every request keeps ambient variables
# from changing the account context. The project-scoped key decides it.
_NO_AMBIENT_ACCOUNT_HEADERS: Final = {
    "OpenAI-Organization": omit,
    "OpenAI-Project": omit,
}
# OPENAI_LOG, read when the SDK is imported, can lower this logger to DEBUG.
_SDK_LOGGER: Final = "openai"

# OpenAI error codes for exhausted credit or reached spend limits (D8):
# classified as provider_spend_blocked, never retried.
_SPEND_CODES: Final = frozenset(
    {
        "insufficient_quota",
        "credit_balance_exhausted",
        "organization_usage_limit_exceeded",
    }
)
_SPEND_CODE_SUFFIX: Final = "_spend_limit_exceeded"
_MAX_RETRY_AFTER_SECONDS: Final = 86_400
# Output items a chat request may produce; anything else is a tool or hosted
# action that chat never executes (D18).
_ALLOWED_OUTPUT_ITEMS: Final = frozenset({"message", "reasoning"})
_INCOMPLETE_REASONS: Final = {
    "max_output_tokens": StopReason.MAX_OUTPUT_TOKENS,
    "content_filter": StopReason.CONTENT_FILTER,
}


def create_openai_client(
    api_key: SecretStr,
    *,
    connect_timeout_seconds: float = 5.0,
    read_timeout_seconds: float = 30.0,
    http_client: httpx2.AsyncClient | None = None,
) -> AsyncOpenAI:
    """The SDK client: no SDK retries, no redirects, bounded timeouts.

    ``read_timeout_seconds`` is a transport backstop for one read; the gateway
    enforces the first-delta, idle and deadline timeouts. ``http_client`` lets
    tests inject a mock transport. The base URL is explicit so ``OPENAI_BASE_URL``
    cannot redirect requests.

    Ambient SDK configuration cannot change the approved setup: the key is
    explicit (``OPENAI_API_KEY`` and ``OPENAI_ADMIN_KEY`` are not used for
    Responses requests), the organization and project headers are omitted on
    every request, and the SDK logger is capped at ``WARNING`` whatever
    ``OPENAI_LOG`` says.
    """
    logging.getLogger(_SDK_LOGGER).setLevel(logging.WARNING)
    timeout = httpx2.Timeout(
        connect=connect_timeout_seconds,
        read=read_timeout_seconds,
        write=read_timeout_seconds,
        pool=connect_timeout_seconds,
    )
    client = http_client or httpx2.AsyncClient(timeout=timeout, follow_redirects=False)
    return AsyncOpenAI(
        api_key=api_key.get_secret_value(),
        base_url=OPENAI_BASE_URL,
        max_retries=0,
        timeout=timeout,
        http_client=client,
    )


def _not_sent(exc: BaseException) -> bool:
    """True only if the transport failed to establish the connection."""
    cause = exc.__cause__
    return isinstance(cause, httpx2.ConnectError | httpx2.ConnectTimeout)


def _retry_after(headers: httpx2.Headers) -> int | None:
    value = headers.get("retry-after", "").strip()
    if value.isascii() and value.isdigit():
        return min(int(value), _MAX_RETRY_AFTER_SECONDS)
    return None


def _error_code_for(code: str | None, status: int | None) -> ProviderErrorCode:
    if code is not None and (code in _SPEND_CODES or code.endswith(_SPEND_CODE_SUFFIX)):
        return ProviderErrorCode.SPEND_BLOCKED
    if code == "rate_limit_exceeded" or status == 429:
        return ProviderErrorCode.RATE_LIMITED
    if code == "server_is_overloaded" or status == 503:
        return ProviderErrorCode.OVERLOADED
    return ProviderErrorCode.PROVIDER_ERROR


def outcome_from_exception(
    exc: BaseException, *, request_id: str | None = None
) -> AttemptOutcome:
    """A failed outcome for an SDK or transport exception; no message is kept."""
    retry_after = None
    execution = ExecutionEvidence.POSSIBLY_EXECUTED
    if isinstance(exc, APIConnectionError) and _not_sent(exc):
        code = ProviderErrorCode.CONNECTION_FAILED
        execution = ExecutionEvidence.NOT_SENT
    elif isinstance(exc, APITimeoutError):
        code = ProviderErrorCode.TIMEOUT
    elif isinstance(exc, APIStatusError):
        code = _error_code_for(exc.code, exc.status_code)
        request_id = exc.request_id or request_id
        retry_after = _retry_after(exc.response.headers)
    else:
        code = ProviderErrorCode.PROVIDER_ERROR
    _logger.warning(
        "openai attempt failed code=%s error_type=%s status=%s request_id=%s",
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


def _extra_fields(prefix: str, model: object) -> list[str]:
    extra = getattr(model, "model_extra", None) or {}
    return [f"{prefix}{name}" for name in sorted(extra)]


def _count(model: object, name: str) -> int:
    value = getattr(model, name, None)
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def normalize_openai_usage(usage: ResponseUsage) -> TokenUsage:
    """Map OpenAI's nested usage to disjoint categories; flag every anomaly.

    Cached reads and cache writes are subsets of ``input_tokens``. Writes that
    the TTL breakdown does not attribute are counted as 12-hour writes, the more
    expensive category. Nothing reported is dropped.
    """
    flags: set[UsageFlag] = set()
    input_details = getattr(usage, "input_tokens_details", None)
    output_details = getattr(usage, "output_tokens_details", None)
    write_details = getattr(input_details, "cache_write_tokens_details", None)
    total_input = _count(usage, "input_tokens")
    output = _count(usage, "output_tokens")
    cached = _count(input_details, "cached_tokens")
    writes = _count(input_details, "cache_write_tokens")
    reasoning = _count(output_details, "reasoning_tokens")
    writes_30m = _count(write_details, "ttl_30m_tokens")
    writes_12h = _count(write_details, "ttl_12h_tokens")
    if writes_30m + writes_12h != writes:
        flags.add(UsageFlag.CACHE_WRITE_UNATTRIBUTED)
        writes_12h += max(0, writes - writes_30m - writes_12h)
    if cached:
        flags.add(UsageFlag.CACHE_READ_WHILE_DISABLED)
    if writes_30m or writes_12h:
        flags.add(UsageFlag.CACHE_WRITE_WHILE_DISABLED)
    uncached = total_input - cached - writes_30m - writes_12h
    if (
        uncached < 0
        or reasoning > output
        or _count(usage, "total_tokens") != total_input + output
    ):
        flags.add(UsageFlag.INCONSISTENT_TOTALS)
    unknown = (
        _extra_fields("", usage)
        + _extra_fields("input_tokens_details.", input_details)
        + _extra_fields(
            "input_tokens_details.cache_write_tokens_details.", write_details
        )
        + _extra_fields("output_tokens_details.", output_details)
    )
    if unknown:
        flags.add(UsageFlag.UNKNOWN_FIELDS)
    return TokenUsage(
        input_tokens=max(uncached, 0),
        cached_input_tokens=cached,
        cache_write_tokens=writes_30m,
        cache_write_extended_tokens=writes_12h,
        output_tokens=output,
        reasoning_tokens=reasoning,
        flags=frozenset(flags),
        unknown_fields=tuple(unknown),
    )


def _input_items(request: LLMRequest) -> ResponseInputParam:
    return [
        {"type": "message", "role": message.role, "content": message.content}
        for message in request.messages
    ]


def _text_config(request: LLMRequest) -> ResponseTextConfigParam | Any:
    structured = request.structured_output
    if structured is None:
        return omit
    return {
        "format": {
            "type": "json_schema",
            "name": structured.name,
            "schema": dict(structured.schema),
            "strict": True,
        }
    }


def _reasoning(grant: ExecutionGrant) -> Reasoning | Any:
    if grant.reasoning.effort is None:
        return omit
    return cast(Reasoning, {"effort": grant.reasoning.effort})


def _has_tool_items(items: Iterable[object]) -> bool:
    return any(
        getattr(item, "type", None) not in _ALLOWED_OUTPUT_ITEMS for item in items
    )


class _StreamState:
    """Accumulates one Responses stream and builds the terminal outcome."""

    def __init__(self, request_id: str | None) -> None:
        self.request_id = request_id
        self.response_id: str | None = None
        self.text: list[str] = []
        self.refusal: list[str] = []

    def outcome(
        self,
        status: OutcomeStatus,
        *,
        response: object | None = None,
        stop_reason: StopReason | None = None,
        error_code: ProviderErrorCode | None = None,
    ) -> AttemptOutcome:
        usage_object = getattr(response, "usage", None)
        usage = (
            normalize_openai_usage(usage_object)
            if isinstance(usage_object, ResponseUsage)
            else None
        )
        refusal = "".join(self.refusal) if self.refusal else None
        if refusal is not None and status is OutcomeStatus.COMPLETED:
            stop_reason = StopReason.REFUSAL
        return AttemptOutcome(
            status=status,
            execution=ExecutionEvidence.POSSIBLY_EXECUTED,
            usage_basis=(UsageBasis.PROVIDER_REPORTED if usage else UsageBasis.MISSING),
            usage=usage,
            stop_reason=stop_reason,
            error_code=error_code,
            text="".join(self.text),
            refusal=refusal,
            provider_request_id=self.request_id,
            provider_response_id=self.response_id,
        )

    def handle(self, event: object) -> TextDelta | AttemptOutcome | None:
        kind = getattr(event, "type", None)
        response = getattr(event, "response", None)
        if response is not None and isinstance(getattr(response, "id", None), str):
            self.response_id = response.id
        if kind == "response.output_text.delta":
            delta = getattr(event, "delta", "")
            self.text.append(delta)
            return TextDelta(delta)
        if kind == "response.refusal.delta":
            self.refusal.append(getattr(event, "delta", ""))
            return None
        if kind == "response.output_item.added":
            if _has_tool_items([getattr(event, "item", None)]):
                return self.outcome(
                    OutcomeStatus.FAILED,
                    error_code=ProviderErrorCode.UNEXPECTED_TOOL_REQUEST,
                )
            return None
        if kind == "response.completed":
            if _has_tool_items(getattr(response, "output", ()) or ()):
                return self.outcome(
                    OutcomeStatus.FAILED,
                    response=response,
                    error_code=ProviderErrorCode.UNEXPECTED_TOOL_REQUEST,
                )
            return self.outcome(
                OutcomeStatus.COMPLETED,
                response=response,
                stop_reason=StopReason.END_TURN,
            )
        if kind == "response.incomplete":
            details = getattr(response, "incomplete_details", None)
            reason = getattr(details, "reason", None)
            return self.outcome(
                OutcomeStatus.INCOMPLETE,
                response=response,
                stop_reason=_INCOMPLETE_REASONS.get(str(reason), StopReason.OTHER),
            )
        if kind == "response.failed":
            error = getattr(response, "error", None)
            return self.outcome(
                OutcomeStatus.FAILED,
                response=response,
                error_code=_error_code_for(getattr(error, "code", None), None),
            )
        if kind == "error":
            return self.outcome(
                OutcomeStatus.FAILED,
                error_code=_error_code_for(getattr(event, "code", None), None),
            )
        return None


class OpenAIAdapter:
    """Executes a revalidated grant with the Responses API (streaming)."""

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    @property
    def provider(self) -> Provider:
        return Provider.OPENAI

    async def stream(
        self, grant: ExecutionGrant, entry: ModelEntry, request: LLMRequest
    ) -> AsyncIterator[GatewayEvent]:
        try:
            stream = await self._client.responses.create(
                model=entry.spec.provider_model_id,
                instructions=request.instructions,
                input=_input_items(request),
                max_output_tokens=grant.max_output_tokens,
                reasoning=_reasoning(grant),
                text=_text_config(request),
                stream=True,
                store=False,
                background=False,
                service_tier="default",
                truncation="disabled",
                prompt_cache_options={"mode": "explicit"},
                extra_headers=_NO_AMBIENT_ACCOUNT_HEADERS,
            )
        except Exception as exc:  # every failure becomes a safe outcome
            yield AttemptFinished(outcome_from_exception(exc))
            return

        state = _StreamState(stream.response.headers.get("x-request-id"))
        try:
            yield ProviderAccepted(state.request_id)
            async for event in stream:
                result = state.handle(event)
                if isinstance(result, TextDelta):
                    yield result
                elif result is not None:
                    if result.error_code is not None:
                        _logger.warning(
                            "openai attempt ended code=%s request_id=%s",
                            result.error_code.value,
                            state.request_id,
                        )
                    yield AttemptFinished(result)
                    return
            # "The iterator can return without an exception even when the
            # response is unfinished" (streaming guide).
            yield AttemptFinished(
                state.outcome(
                    OutcomeStatus.FAILED,
                    error_code=ProviderErrorCode.STREAM_INTERRUPTED,
                )
            )
        except OpenAIError as exc:
            failed = outcome_from_exception(exc, request_id=state.request_id)
            # After HTTP 200 the request was sent: never NOT_SENT.
            yield AttemptFinished(
                AttemptOutcome(
                    status=OutcomeStatus.FAILED,
                    execution=ExecutionEvidence.POSSIBLY_EXECUTED,
                    usage_basis=UsageBasis.MISSING,
                    usage=None,
                    error_code=(
                        ProviderErrorCode.TIMEOUT
                        if isinstance(exc, APITimeoutError)
                        else ProviderErrorCode.PROVIDER_ERROR
                        if failed.error_code is ProviderErrorCode.CONNECTION_FAILED
                        else failed.error_code
                    ),
                    text="".join(state.text),
                    provider_request_id=state.request_id,
                    provider_response_id=state.response_id,
                )
            )
        finally:
            await stream.close()
