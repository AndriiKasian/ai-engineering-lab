"""Tables owned by the conversations module (Block 3.6; ADR-0009 D1, D9-D10).

``chat_attempts`` holds one row per provider attempt. The attempt is the unit
of single-use execution: ``authorized`` → ``executing`` (the claim, before any
provider request) → ``finished``. Its row records the absolute deadline shared
by the claim and the gateway, the reservation it holds and the attribution a
usage record needs, but no prompt or response content.

``run_id`` identifies the logical run. Runs, conversations and messages are
Block 3.8; until then ``run_id`` has no foreign key. The reservation lives in
the identity module (``budget_reservations.attempt_id`` is unique); there is no
foreign key across modules. The runtime role may read and insert rows, update
only the lifecycle columns (``state``, ``outcome``, ``error_code``,
``claimed_at``, ``finished_at``; Block 3.7) and not delete them, so the
attribution and routing metadata of an attempt cannot be rewritten.

Routing metadata (Block 3.7): the routing decision the attempt was admitted
with, shared by all attempts of a run. Rows from Block 3.6 have
``routing_status = 'unavailable'``; every new row must be ``recorded``.
"""

import uuid
from datetime import datetime
from typing import Final

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Integer,
    SmallInteger,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.base import Base
from app.infrastructure.telemetry import routing_shape_sql

ATTEMPT_STATES: Final = ("authorized", "executing", "finished")
MAX_ATTEMPTS_PER_RUN: Final = 3


class ChatAttempt(Base):
    """One provider attempt of a run."""

    __tablename__ = "chat_attempts"
    __table_args__ = (
        UniqueConstraint("run_id", "attempt_number"),
        UniqueConstraint("reservation_id"),
        CheckConstraint(
            "state IN ('authorized', 'executing', 'finished')", name="state_known"
        ),
        CheckConstraint(
            f"attempt_number BETWEEN 1 AND {MAX_ATTEMPTS_PER_RUN}",
            name="attempt_number_range",
        ),
        CheckConstraint(
            "principal_kind IN ('private', 'demo')", name="principal_kind_known"
        ),
        CheckConstraint(
            "(state = 'authorized') = (claimed_at IS NULL) OR "
            "(state = 'finished' AND claimed_at IS NULL)",
            name="claim_matches_state",
        ),
        CheckConstraint(
            "(state = 'finished') = (finished_at IS NOT NULL AND outcome IS NOT NULL)",
            name="finish_complete",
        ),
        CheckConstraint(
            "outcome IS NULL OR outcome ~ '^[a-z][a-z_]*$'", name="outcome_format"
        ),
        CheckConstraint(
            "error_code IS NULL OR error_code ~ '^[a-z][a-z0-9_]*$'",
            name="error_code_format",
        ),
        CheckConstraint("reserved_micro_usd >= 0", name="reserved_not_negative"),
        CheckConstraint("deadline_at > created_at", name="deadline_after_creation"),
        CheckConstraint(
            "routing_status IN ('recorded', 'unavailable')",
            name="routing_status_known",
        ),
        CheckConstraint(routing_shape_sql(), name="routing_shape"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    run_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    attempt_number: Mapped[int] = mapped_column(SmallInteger)
    principal_kind: Mapped[str] = mapped_column(String(16))
    principal_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    model_key: Mapped[str] = mapped_column(String(96))
    registry_version: Mapped[str] = mapped_column(String(64))
    pricing_version: Mapped[str] = mapped_column(String(128))
    reservation_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    reserved_micro_usd: Mapped[int] = mapped_column(BigInteger)
    estimated_input_tokens: Mapped[int] = mapped_column(Integer)
    max_output_tokens: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(16))
    outcome: Mapped[str | None] = mapped_column(String(32))
    error_code: Mapped[str | None] = mapped_column(String(48))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    deadline_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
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
