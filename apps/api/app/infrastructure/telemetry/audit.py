"""Durable security audit records (Block 2.6; ADR-0008 D7, Architecture §11.3).

A security audit record is a structured, append-only fact about a significant
security event, distinct from application logs (diagnostic, best effort) and
operational telemetry (metrics, traces). The owning module decides that an
event happened and which code describes it; telemetry only validates the shape
and persists it.

Record shape (``security_audit_events``), deliberately closed:

- ``event_type`` and ``reason_code``: controlled, lowercase dotted codes
  (``AUDIT_CODE_PATTERN``), never free text;
- ``subject_kind`` and ``subject_id``: the internal identifier of the principal
  the event concerns (a user ID or demo session ID), or no identifier for an
  anonymous caller;
- ``id`` and ``occurred_at`` (database clock).

There is no free-form metadata, no token, claim, header, IP address, user agent,
path or request content.

Transactions: ``record_security_event`` runs in the caller's session and never
commits, rolls back or closes it. A mandatory audit record is written in the
same transaction as the change it records, so either both persist or neither
does; a failed insert fails the protected operation (fail closed).

Privileges: the runtime role may only ``INSERT`` (no ``SELECT``, ``UPDATE``,
``DELETE`` or ``TRUNCATE``; revision ``9b4e2f7c1a3d``). The insert therefore
supplies its own primary key and uses no ``RETURNING`` and no ORM unit of work,
so it never reads the table. Runtime insert-only access is not absolute
immutability: the table owner and administrators can still change rows.
Reading is an operator task; the access model is reviewed in Stage 9 and
retention is decided in Stage 10.
"""

import enum
import re
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Final, cast

from sqlalchemy import CheckConstraint, DateTime, String, Table, Uuid, func, insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.base import Base

AUDIT_CODE_MAX_LENGTH: Final = 64
# Lowercase segments separated by single dots, for example ``quota.exceeded``.
AUDIT_CODE_PATTERN: Final = r"^[a-z][a-z0-9_]*([.][a-z][a-z0-9_]*)*$"
_AUDIT_CODE: Final = re.compile(AUDIT_CODE_PATTERN, re.ASCII)


class SubjectKind(enum.StrEnum):
    """Whom an audit record concerns."""

    PRIVATE_USER = "private_user"
    DEMO_SESSION = "demo_session"
    ANONYMOUS = "anonymous"


_SUBJECT_KINDS: Final = ", ".join(f"'{kind.value}'" for kind in SubjectKind)


class SecurityAuditEvent(Base):
    """Table of durable security audit records (insert-only for the runtime)."""

    __tablename__ = "security_audit_events"
    __table_args__ = (
        CheckConstraint(
            f"event_type ~ '{AUDIT_CODE_PATTERN}'", name="event_type_format"
        ),
        CheckConstraint(
            f"reason_code ~ '{AUDIT_CODE_PATTERN}'", name="reason_code_format"
        ),
        CheckConstraint(
            f"subject_kind IN ({_SUBJECT_KINDS})", name="subject_kind_known"
        ),
        CheckConstraint(
            "(subject_kind = 'anonymous') = (subject_id IS NULL)",
            name="subject_id_matches_kind",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, server_default=func.gen_random_uuid()
    )
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    event_type: Mapped[str] = mapped_column(String(AUDIT_CODE_MAX_LENGTH))
    reason_code: Mapped[str] = mapped_column(String(AUDIT_CODE_MAX_LENGTH))
    subject_kind: Mapped[str] = mapped_column(String(16))
    subject_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)


def _is_code(value: str) -> bool:
    return len(value) <= AUDIT_CODE_MAX_LENGTH and _AUDIT_CODE.match(value) is not None


@dataclass(frozen=True, slots=True)
class SecurityEvent:
    """One security audit record, validated on construction."""

    event_type: str
    reason_code: str
    subject_kind: SubjectKind
    subject_id: uuid.UUID | None = None

    def __post_init__(self) -> None:
        if not _is_code(self.event_type) or not _is_code(self.reason_code):
            raise ValueError("Audit codes must be lowercase dotted codes")
        if not isinstance(self.subject_kind, SubjectKind):
            raise TypeError("subject_kind must be a SubjectKind")
        if (self.subject_kind is SubjectKind.ANONYMOUS) != (self.subject_id is None):
            raise ValueError("Only anonymous audit records have no subject ID")


async def record_security_event(session: AsyncSession, event: SecurityEvent) -> None:
    """Insert one audit record in the caller's transaction (no read-back)."""
    table = cast(Table, SecurityAuditEvent.__table__)
    statement = insert(table).values(
        id=uuid.uuid4(),
        event_type=event.event_type,
        reason_code=event.reason_code,
        subject_kind=event.subject_kind.value,
        subject_id=event.subject_id,
    )
    await session.execute(statement)
