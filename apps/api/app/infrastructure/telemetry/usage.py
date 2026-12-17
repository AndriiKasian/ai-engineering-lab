"""LLM usage records (Block 3.6; ADR-0009 D1, D15).

One record per provider attempt and source, written by the application when it
finalizes, reconciles or recovers an attempt. A record holds attribution,
estimates, token counts, cost amounts with their bases and safe codes only:
never prompt or response content, provider messages or credentials.

Sources: ``finalization`` (the executor's terminal transition), ``reconciliation``
(authoritative usage arriving after recovery; D7) and ``recovery`` (stale
attempt, no usage; D14). ``(attempt_id, source)`` is unique, so each source is
written at most once per attempt.

Privileges: the runtime role may only ``INSERT`` (like ``security_audit_events``);
the insert supplies its own primary key and uses no ``RETURNING``.

Routing metadata (Block 3.7): each record repeats its attempt's routing decision
(``RoutingRecord``). Records written before the router existed have
``routing_status = 'unavailable'`` and no routing columns; the migration does
not invent them, and a database constraint requires ``recorded`` for every row
recorded after the migration (revision ``7a1c4e9b2d60``).
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Final, cast

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Integer,
    SmallInteger,
    String,
    Table,
    UniqueConstraint,
    Uuid,
    func,
    insert,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.base import Base

USAGE_SOURCES: Final = ("finalization", "reconciliation", "recovery")
_CODE: Final = r"^[a-z][a-z0-9_]*$"
ROUTING_RECORDED: Final = "recorded"
ROUTING_UNAVAILABLE: Final = "unavailable"
ROUTING_MODES: Final = ("manual", "automatic")
ROUTING_POLICIES: Final = ("rule.cost_first", "rule.balanced", "budget.aware")
_ROUTING_COLUMNS: Final = (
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


def routing_shape_sql() -> str:
    """The routing-metadata shape rule, shared with ``chat_attempts``.

    ``unavailable`` rows (written before Block 3.7) carry no routing columns;
    ``recorded`` rows carry a complete, consistent decision: a manual one names
    the selected model and no policy or snapshot, an automatic one names an
    allowed policy and no requested model, and only ``budget.aware`` has a
    snapshot.
    """
    empty = " AND ".join(f"{column} IS NULL" for column in _ROUTING_COLUMNS)
    policies = ", ".join(f"'{p}'" for p in ROUTING_POLICIES)
    return (
        f"(routing_status = '{ROUTING_UNAVAILABLE}' AND {empty}) OR "
        f"(routing_status = '{ROUTING_RECORDED}' "
        "AND routing_reason IS NOT NULL AND routing_reason ~ '^[a-z][a-z_]*$' "
        "AND routing_policy_version IS NOT NULL "
        "AND routing_candidate_count >= 1 "
        "AND routing_eligible_count BETWEEN 1 AND routing_candidate_count "
        "AND routing_estimated_micro_usd >= 0 AND ("
        "(routing_mode = 'manual' AND routing_requested_model_key = model_key "
        "AND routing_policy IS NULL AND routing_reason = 'manual_selection' "
        "AND routing_budget_snapshot_micro_usd IS NULL) OR "
        "(routing_mode = 'automatic' AND routing_requested_model_key IS NULL "
        f"AND routing_policy IN ({policies}) "
        "AND routing_reason <> 'manual_selection' "
        "AND (routing_policy = 'budget.aware') = "
        "(routing_budget_snapshot_micro_usd IS NOT NULL))))"
    )


@dataclass(frozen=True, slots=True)
class RoutingRecord:
    """The routing decision behind an attempt, as plain persisted values.

    The owning module maps its ``RoutingDecision`` to this record; telemetry
    does not depend on the LLM infrastructure. The selected model is the
    record's ``model_key`` and the registry version its ``registry_version``.
    """

    mode: str
    requested_model_key: str | None
    policy: str | None
    reason: str
    candidate_count: int
    eligible_count: int
    estimated_micro_usd: int
    budget_snapshot_micro_usd: int | None
    policy_version: str

    def __post_init__(self) -> None:
        if self.mode not in ROUTING_MODES:
            raise ValueError("unknown routing mode")
        if self.policy is not None and self.policy not in ROUTING_POLICIES:
            raise ValueError("unknown routing policy")


def routing_columns(routing: RoutingRecord | None) -> dict[str, object]:
    """Column values for a routing record; ``None`` means unavailable."""
    if routing is None:
        return {"routing_status": ROUTING_UNAVAILABLE} | dict.fromkeys(_ROUTING_COLUMNS)
    return {
        "routing_status": ROUTING_RECORDED,
        "routing_mode": routing.mode,
        "routing_requested_model_key": routing.requested_model_key,
        "routing_policy": routing.policy,
        "routing_reason": routing.reason,
        "routing_candidate_count": routing.candidate_count,
        "routing_eligible_count": routing.eligible_count,
        "routing_estimated_micro_usd": routing.estimated_micro_usd,
        "routing_budget_snapshot_micro_usd": routing.budget_snapshot_micro_usd,
        "routing_policy_version": routing.policy_version,
    }


def routing_from_columns(values: dict[str, object]) -> RoutingRecord | None:
    """The inverse of ``routing_columns`` for a stored row."""
    if values["routing_status"] != ROUTING_RECORDED:
        return None
    return RoutingRecord(
        mode=str(values["routing_mode"]),
        requested_model_key=_optional_str(values["routing_requested_model_key"]),
        policy=_optional_str(values["routing_policy"]),
        reason=str(values["routing_reason"]),
        candidate_count=_int(values["routing_candidate_count"]),
        eligible_count=_int(values["routing_eligible_count"]),
        estimated_micro_usd=_int(values["routing_estimated_micro_usd"]),
        budget_snapshot_micro_usd=_optional_int(
            values["routing_budget_snapshot_micro_usd"]
        ),
        policy_version=str(values["routing_policy_version"]),
    )


def _optional_str(value: object) -> str | None:
    return None if value is None else str(value)


def _int(value: object) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise TypeError("expected an integer routing column")
    return value


def _optional_int(value: object) -> int | None:
    return None if value is None else _int(value)


class LLMUsageRecord(Base):
    """Usage and cost of one attempt from one source (insert-only for runtime)."""

    __tablename__ = "llm_usage_records"
    __table_args__ = (
        UniqueConstraint("attempt_id", "source"),
        CheckConstraint(
            "source IN ('finalization', 'reconciliation', 'recovery')",
            name="source_known",
        ),
        CheckConstraint(
            "principal_kind IN ('private', 'demo')", name="principal_kind_known"
        ),
        CheckConstraint(
            "usage_basis IN ('provider_reported', 'partial', 'missing')",
            name="usage_basis_known",
        ),
        CheckConstraint(
            "cost_basis IN ('provider_reported', 'estimated_unconfirmed', "
            "'not_executed')",
            name="cost_basis_known",
        ),
        CheckConstraint(f"outcome ~ '{_CODE}'", name="outcome_format"),
        CheckConstraint(
            f"error_code IS NULL OR error_code ~ '{_CODE}'", name="error_code_format"
        ),
        CheckConstraint("attempt_number BETWEEN 1 AND 3", name="attempt_number_range"),
        CheckConstraint(
            "charge_micro_usd >= 0 AND reserved_micro_usd >= 0",
            name="amounts_not_negative",
        ),
        CheckConstraint(
            f"routing_status IN ('{ROUTING_RECORDED}', '{ROUTING_UNAVAILABLE}')",
            name="routing_status_known",
        ),
        CheckConstraint(routing_shape_sql(), name="routing_shape"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    source: Mapped[str] = mapped_column(String(16))
    attempt_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    run_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    attempt_number: Mapped[int] = mapped_column(SmallInteger)
    reservation_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    principal_kind: Mapped[str] = mapped_column(String(16))
    model_key: Mapped[str] = mapped_column(String(96))
    registry_version: Mapped[str] = mapped_column(String(64))
    pricing_version: Mapped[str] = mapped_column(String(128))
    outcome: Mapped[str] = mapped_column(String(32))
    execution: Mapped[str] = mapped_column(String(24))
    error_code: Mapped[str | None] = mapped_column(String(48))
    usage_basis: Mapped[str] = mapped_column(String(24))
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    cached_input_tokens: Mapped[int | None] = mapped_column(Integer)
    cache_write_tokens: Mapped[int | None] = mapped_column(Integer)
    cache_write_extended_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    reasoning_tokens: Mapped[int | None] = mapped_column(Integer)
    usage_flags: Mapped[list[str]] = mapped_column(ARRAY(String(48)))
    unknown_usage_fields: Mapped[list[str]] = mapped_column(ARRAY(String(128)))
    estimated_input_tokens: Mapped[int] = mapped_column(Integer)
    max_output_tokens: Mapped[int] = mapped_column(Integer)
    reserved_micro_usd: Mapped[int] = mapped_column(BigInteger)
    calculated_micro_usd: Mapped[int | None] = mapped_column(BigInteger)
    observed_micro_usd: Mapped[int | None] = mapped_column(BigInteger)
    charge_micro_usd: Mapped[int] = mapped_column(BigInteger)
    cost_basis: Mapped[str] = mapped_column(String(24))
    accounting_flags: Mapped[list[str]] = mapped_column(ARRAY(String(48)))
    provider_request_id: Mapped[str | None] = mapped_column(String(128))
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    first_delta_ms: Mapped[int | None] = mapped_column(Integer)
    routing_status: Mapped[str] = mapped_column(String(16))
    routing_mode: Mapped[str | None] = mapped_column(String(16))
    routing_requested_model_key: Mapped[str | None] = mapped_column(String(96))
    routing_policy: Mapped[str | None] = mapped_column(String(32))
    routing_reason: Mapped[str | None] = mapped_column(String(48))
    routing_candidate_count: Mapped[int | None] = mapped_column(SmallInteger)
    routing_eligible_count: Mapped[int | None] = mapped_column(SmallInteger)
    routing_estimated_micro_usd: Mapped[int | None] = mapped_column(BigInteger)
    routing_budget_snapshot_micro_usd: Mapped[int | None] = mapped_column(BigInteger)
    routing_policy_version: Mapped[str | None] = mapped_column(String(64))


@dataclass(frozen=True, slots=True)
class UsageRecord:
    """One usage record, as the owning module decided it (no content)."""

    source: str
    attempt_id: uuid.UUID
    run_id: uuid.UUID
    attempt_number: int
    reservation_id: uuid.UUID
    principal_kind: str
    model_key: str
    registry_version: str
    pricing_version: str
    outcome: str
    execution: str
    error_code: str | None
    usage_basis: str
    tokens: tuple[int, int, int, int, int, int] | None
    usage_flags: tuple[str, ...]
    unknown_usage_fields: tuple[str, ...]
    estimated_input_tokens: int
    max_output_tokens: int
    reserved_micro_usd: int
    calculated_micro_usd: int | None
    observed_micro_usd: int | None
    charge_micro_usd: int
    cost_basis: str
    accounting_flags: tuple[str, ...]
    provider_request_id: str | None
    latency_ms: int | None
    first_delta_ms: int | None
    # None only for an attempt admitted before Block 3.7 (no routing metadata).
    routing: RoutingRecord | None

    def __post_init__(self) -> None:
        if self.source not in USAGE_SOURCES:
            raise ValueError("unknown usage record source")


async def record_llm_usage(session: AsyncSession, record: UsageRecord) -> None:
    """Insert one usage record in the caller's transaction (no read-back)."""
    tokens = record.tokens or (None,) * 6
    table = cast(Table, LLMUsageRecord.__table__)
    statement = insert(table).values(
        id=uuid.uuid4(),
        source=record.source,
        attempt_id=record.attempt_id,
        run_id=record.run_id,
        attempt_number=record.attempt_number,
        reservation_id=record.reservation_id,
        principal_kind=record.principal_kind,
        model_key=record.model_key,
        registry_version=record.registry_version,
        pricing_version=record.pricing_version,
        outcome=record.outcome,
        execution=record.execution,
        error_code=record.error_code,
        usage_basis=record.usage_basis,
        input_tokens=tokens[0],
        cached_input_tokens=tokens[1],
        cache_write_tokens=tokens[2],
        cache_write_extended_tokens=tokens[3],
        output_tokens=tokens[4],
        reasoning_tokens=tokens[5],
        usage_flags=sorted(record.usage_flags),
        unknown_usage_fields=list(record.unknown_usage_fields),
        estimated_input_tokens=record.estimated_input_tokens,
        max_output_tokens=record.max_output_tokens,
        reserved_micro_usd=record.reserved_micro_usd,
        calculated_micro_usd=record.calculated_micro_usd,
        observed_micro_usd=record.observed_micro_usd,
        charge_micro_usd=record.charge_micro_usd,
        cost_basis=record.cost_basis,
        accounting_flags=sorted(record.accounting_flags),
        provider_request_id=record.provider_request_id,
        latency_ms=record.latency_ms,
        first_delta_ms=record.first_delta_ms,
        **routing_columns(record.routing),
    )
    await session.execute(statement)
