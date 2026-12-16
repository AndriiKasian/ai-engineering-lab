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
    )
    await session.execute(statement)
