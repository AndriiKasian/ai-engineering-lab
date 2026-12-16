"""Provider-independent LLM Gateway contract (ADR-0009 D1, D8, D15, D18; Block 3.3).

Values exchanged between the application (Conversations, from Block 3.8), the
gateway and the provider adapters:

- ``LLMRequest``: what the model reads (instructions, messages, optional
  structured-output model). Content never appears in logs, exceptions or
  ``repr`` output.
- ``ExecutionGrant``: the immutable authorization of exactly one provider
  attempt, built by the application after its budget reservation and attempt
  claim commit (Block 3.6). The gateway revalidates it before any provider call.
- Stream events: ``ProviderAccepted``, ``TextDelta``, ``UsageObserved``
  (provisional cumulative usage) and exactly one terminal ``AttemptFinished``
  carrying the normalized ``AttemptOutcome``. Adapters may also yield
  ``ProviderActivity``, which only resets the gateway's idle timer.
- ``GatewayRefusalError``: raised before any provider call when revalidation fails.

Provider failures are not raised: they end the stream with a failed outcome and
a safe code, so usage, request IDs and execution evidence are never lost.
"""

import enum
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel

from app.infrastructure.llm.registry import PrincipalKind, Provider, ReasoningSetting

# --- request ---------------------------------------------------------------


class DataClass(enum.StrEnum):
    """Classification of the content an attempt sends to a provider.

    ``PRIVATE``: a private principal's own content; requires the model's
    ``private_data_approved``. ``DEMO``: anonymous demo content (D11).
    """

    PRIVATE = "private"
    DEMO = "demo"


# The data class each principal kind must use; a grant pairing them differently
# is refused, so demo grants can never carry private content or vice versa.
DATA_CLASS_FOR_PRINCIPAL: Mapping[PrincipalKind, DataClass] = {
    PrincipalKind.PRIVATE: DataClass.PRIVATE,
    PrincipalKind.DEMO: DataClass.DEMO,
}


@dataclass(frozen=True, slots=True)
class Message:
    """One conversation turn. ``content`` is excluded from ``repr``."""

    role: Literal["user", "assistant"]
    content: str = field(repr=False)

    def __post_init__(self) -> None:
        if self.role not in ("user", "assistant"):
            raise ValueError("role must be 'user' or 'assistant'")
        if not isinstance(self.content, str):
            raise TypeError("content must be a string")


class StructuredOutputError(ValueError):
    """The structured-output model cannot be expressed as a strict schema."""


def _check_strict_schema(node: object) -> None:
    """Every object forbids extra properties and requires all of them.

    Both providers' strict structured outputs require this shape; a Pydantic
    model with ``extra="forbid"`` and no defaults produces it.
    """
    if isinstance(node, dict):
        if "properties" in node:
            properties = node["properties"]
            if node.get("additionalProperties") is not False:
                raise StructuredOutputError("objects must forbid extra properties")
            if set(node.get("required", ())) != set(properties):
                raise StructuredOutputError("every property must be required")
        for value in node.values():
            _check_strict_schema(value)
    elif isinstance(node, list):
        for value in node:
            _check_strict_schema(value)


@dataclass(frozen=True, slots=True)
class StructuredOutput:
    """A requested structured output: a Pydantic model and its strict schema.

    The schema is sent to the provider; the final text is validated with the
    model (D18). ``name`` is the reference recorded on the grant.
    """

    name: str
    model: type[BaseModel]
    schema: Mapping[str, Any] = field(repr=False)

    @classmethod
    def from_model(
        cls, model: type[BaseModel], name: str | None = None
    ) -> "StructuredOutput":
        schema = model.model_json_schema()
        _check_strict_schema(schema)
        resolved = name or model.__name__
        if not resolved.replace("_", "").replace("-", "").isalnum():
            raise StructuredOutputError("name must be [A-Za-z0-9_-]")
        return cls(name=resolved, model=model, schema=schema)


@dataclass(frozen=True, slots=True)
class LLMRequest:
    """The content of one attempt. Built by the application's prompt assembly."""

    instructions: str = field(repr=False)
    messages: tuple[Message, ...] = field(repr=False)
    structured_output: StructuredOutput | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.instructions, str):
            raise TypeError("instructions must be a string")
        if not self.messages or not all(isinstance(m, Message) for m in self.messages):
            raise ValueError("messages must be a non-empty tuple of Message")
        if self.messages[-1].role != "user":
            raise ValueError("the last message must be a user message")

    def serialized_size_bytes(self) -> int:
        """UTF-8 bytes of everything the model reads (D5 estimation basis).

        Excludes provider framing; the admission estimate adds the framing
        allowances (Block 3.5), so the estimate must be at least this size.
        """
        size = len(self.instructions.encode())
        size += sum(len(m.content.encode()) for m in self.messages)
        if self.structured_output is not None:
            size += len(
                json.dumps(
                    self.structured_output.schema, separators=(",", ":")
                ).encode()
            )
        return size


# --- grant -----------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class AttemptTimeouts:
    """Per-attempt timeouts in seconds (D8 proposed values are configuration)."""

    first_delta_seconds: float
    idle_seconds: float

    def __post_init__(self) -> None:
        for value in (self.first_delta_seconds, self.idle_seconds):
            if isinstance(value, bool) or not isinstance(value, int | float):
                raise TypeError("timeouts must be numbers")
            if not 0 < value <= 600:
                raise ValueError("timeouts must be in (0, 600] seconds")


@dataclass(frozen=True, slots=True)
class ExecutionGrant:
    """Authorization of exactly one provider attempt (ADR-0009 D1).

    Created only by the application after the reservation and the attempt claim
    commit. The deadline is an aware UTC datetime. The gateway revalidates every
    field against the registry before the provider request.
    """

    attempt_id: UUID
    claimed_at: datetime
    reservation_id: UUID
    reserved_micro_usd: int
    model_key: str
    provider: Provider
    model_id: str
    registry_version: str
    pricing_version: str
    max_output_tokens: int
    estimated_input_tokens: int
    reasoning: ReasoningSetting
    structured_output_name: str | None
    timeouts: AttemptTimeouts
    deadline_at: datetime
    principal_kind: PrincipalKind
    data_class: DataClass


# --- usage and outcome -----------------------------------------------------


class UsageBasis(enum.StrEnum):
    """Where an outcome's token counts come from.

    ``PROVIDER_REPORTED``: the provider's final usage. ``PARTIAL``: cumulative
    usage observed before the stream ended early; it is recorded but never
    lowers the charge (ADR-0009 D7). ``MISSING``: no usage was received.
    Settlement of ``PARTIAL`` and ``MISSING`` uses the reserved (estimated)
    amount, which lives on the grant and the reservation, never in
    ``TokenUsage``.
    """

    PROVIDER_REPORTED = "provider_reported"
    PARTIAL = "partial"
    MISSING = "missing"


class UsageFlag(enum.StrEnum):
    """Anomalies found while normalizing provider usage (D2: never dropped)."""

    CACHE_READ_WHILE_DISABLED = "cache_read_while_disabled"
    CACHE_WRITE_WHILE_DISABLED = "cache_write_while_disabled"
    CACHE_WRITE_UNATTRIBUTED = "cache_write_unattributed"
    INCONSISTENT_TOTALS = "inconsistent_totals"
    UNKNOWN_FIELDS = "unknown_fields"
    # Reported service tier, speed or inference geography differs from the
    # standard terms the registry prices (for example Anthropic ``us`` = 1.1x).
    UNEXPECTED_SERVICE_TERMS = "unexpected_service_terms"


@dataclass(frozen=True, slots=True)
class TokenUsage:
    """Provider-reported usage in disjoint, priceable categories.

    ``input_tokens`` is uncached input only; the four input categories sum to
    the total input. ``cache_write_tokens`` is the short-lived write (OpenAI 30
    minutes, Anthropic 5 minutes) and ``cache_write_extended_tokens`` the long
    one (OpenAI 12 hours, Anthropic 1 hour), matching ``PriceTier``.
    ``output_tokens`` includes reasoning; ``reasoning_tokens`` is informational.
    """

    input_tokens: int
    cached_input_tokens: int
    cache_write_tokens: int
    cache_write_extended_tokens: int
    output_tokens: int
    reasoning_tokens: int
    flags: frozenset[UsageFlag] = frozenset()
    unknown_fields: tuple[str, ...] = ()

    @property
    def total_input_tokens(self) -> int:
        return (
            self.input_tokens
            + self.cached_input_tokens
            + self.cache_write_tokens
            + self.cache_write_extended_tokens
        )


class OutcomeStatus(enum.StrEnum):
    COMPLETED = "completed"
    INCOMPLETE = "incomplete"
    FAILED = "failed"


class StopReason(enum.StrEnum):
    END_TURN = "end_turn"
    MAX_OUTPUT_TOKENS = "max_output_tokens"
    CONTENT_FILTER = "content_filter"
    REFUSAL = "refusal"
    CONTEXT_WINDOW_EXCEEDED = "context_window_exceeded"
    OTHER = "other"


class ProviderErrorCode(enum.StrEnum):
    """Safe failure codes; never a provider message (D8, D18)."""

    # Connection establishment failed before any request bytes were sent.
    CONNECTION_FAILED = "provider_connection_failed"
    TIMEOUT = "provider_timeout"
    RATE_LIMITED = "provider_rate_limited"
    OVERLOADED = "provider_overloaded"
    SPEND_BLOCKED = "provider_spend_blocked"
    PROVIDER_ERROR = "provider_error"
    STREAM_INTERRUPTED = "provider_stream_interrupted"
    DEADLINE_EXCEEDED = "deadline_exceeded"
    UNEXPECTED_TOOL_REQUEST = "unexpected_tool_request"
    STRUCTURED_OUTPUT_INVALID = "structured_output_invalid"


class ExecutionEvidence(enum.StrEnum):
    """What is known about provider-side execution (D7, D8).

    ``NOT_SENT`` only when the transport failed to establish the connection, so
    no request bytes were sent; only then may a reservation be released and the
    attempt retried. Everything else is ``POSSIBLY_EXECUTED``.
    """

    NOT_SENT = "not_sent"
    POSSIBLY_EXECUTED = "possibly_executed"


@dataclass(frozen=True, slots=True)
class ReasoningObservation:
    """Safe metadata about reasoning seen in a stream; never its content.

    Anthropic adaptive thinking decides per request whether to think, and on
    Claude Sonnet 5.5 thinking text is omitted by default while the blocks still
    stream. Zero reported thinking tokens alone therefore does not show that no
    thinking happened: ``blocks`` counts streamed thinking blocks and
    ``tokens_reported`` says whether the provider reported a count at all.
    """

    blocks: int
    redacted_blocks: int
    signatures: int
    tokens_reported: bool


@dataclass(frozen=True, slots=True)
class AttemptOutcome:
    """The normalized result of one attempt. ``text`` is excluded from ``repr``."""

    status: OutcomeStatus
    execution: ExecutionEvidence
    usage_basis: UsageBasis
    usage: TokenUsage | None
    stop_reason: StopReason | None = None
    error_code: ProviderErrorCode | None = None
    text: str = field(default="", repr=False)
    refusal: str | None = field(default=None, repr=False)
    structured: BaseModel | None = field(default=None, repr=False)
    provider_request_id: str | None = None
    provider_response_id: str | None = None
    retry_after_seconds: int | None = None
    latency_ms: int | None = None
    first_delta_ms: int | None = None
    # Set by adapters that can observe reasoning in the stream (Anthropic).
    reasoning: ReasoningObservation | None = None


# --- stream events ---------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ProviderAccepted:
    """The provider accepted the request (HTTP 200); execution may proceed."""

    provider_request_id: str | None


@dataclass(frozen=True, slots=True)
class TextDelta:
    """Provisional visible text (ADR-0009 D14); never the record."""

    text: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class UsageObserved:
    """Provisional cumulative usage seen mid-stream; never the final record."""

    usage: TokenUsage


@dataclass(frozen=True, slots=True)
class ProviderActivity:
    """A provider event without content (for example thinking).

    Adapter-to-gateway only: it resets the idle timer and is not passed on.
    """


@dataclass(frozen=True, slots=True)
class AttemptFinished:
    """The single terminal event of an attempt."""

    outcome: AttemptOutcome


GatewayEvent = ProviderAccepted | TextDelta | UsageObserved | AttemptFinished
AdapterEvent = GatewayEvent | ProviderActivity


# --- refusals --------------------------------------------------------------


class RefusalCode(enum.StrEnum):
    """Why the gateway refused a grant before any provider request."""

    INVALID_GRANT = "invalid_grant"
    GRANT_MISMATCH = "grant_mismatch"
    GRANT_ALREADY_USED = "grant_already_used"
    MODEL_NOT_ALLOWED = "model_not_allowed"
    MODEL_NOT_ENABLED = "model_not_enabled"
    PROVIDER_NOT_APPROVED_FOR_DATA = "provider_not_approved_for_data"
    CAPABILITY_MISSING = "capability_missing"
    OUTPUT_LIMIT_EXCEEDED = "output_limit_exceeded"
    CONTEXT_EXCEEDED = "context_exceeded"
    ESTIMATE_BELOW_REQUEST = "estimate_below_request"
    RESERVATION_INSUFFICIENT = "reservation_insufficient"
    DEADLINE_EXCEEDED = "deadline_exceeded"
    PROVIDER_NOT_CONFIGURED = "provider_not_configured"


class GatewayRefusalError(Exception):
    """Raised before any provider request; carries a safe code only."""

    def __init__(self, code: RefusalCode) -> None:
        super().__init__(code.value)
        self.code = code
