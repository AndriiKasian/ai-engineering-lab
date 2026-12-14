"""Security audit records without a database (Block 2.6).

Insert-only persistence on a real PostgreSQL, as the runtime role, is verified
in ``tests/integration/test_quotas.py``.
"""

import uuid
from typing import Any

import pytest
from sqlalchemy.dialects import postgresql

from app.infrastructure.telemetry import (
    SecurityAuditEvent,
    SecurityEvent,
    SubjectKind,
    record_security_event,
)

SUBJECT_ID = uuid.UUID("0b6c8f9e-4a43-4c4e-9a0d-6f1e2d3c4b5a")


class _Session:
    def __init__(self) -> None:
        self.statements: list[Any] = []

    async def execute(self, statement: Any) -> None:
        self.statements.append(statement)


@pytest.mark.parametrize(
    "code",
    [
        "",
        "Quota.exceeded",
        "quota..exceeded",
        ".quota",
        "quota.",
        "quota exceeded",
        "quota-exceeded",
        "1quota",
        "q" * 65,
        "token=abc",
    ],
)
def test_codes_are_controlled_lowercase_dotted_codes(code: str) -> None:
    with pytest.raises(ValueError, match="codes"):
        SecurityEvent(code, "ok", SubjectKind.ANONYMOUS)
    with pytest.raises(ValueError, match="codes"):
        SecurityEvent("ok", code, SubjectKind.ANONYMOUS)


def test_subject_id_is_required_exactly_for_identified_subjects() -> None:
    with pytest.raises(ValueError, match="subject"):
        SecurityEvent("user.provisioned", "x", SubjectKind.PRIVATE_USER)
    with pytest.raises(ValueError, match="subject"):
        SecurityEvent("quota.exceeded", "x", SubjectKind.ANONYMOUS, SUBJECT_ID)
    with pytest.raises(TypeError):
        SecurityEvent("quota.exceeded", "x", "anonymous")  # type: ignore[arg-type]


def test_record_shape_is_closed() -> None:
    assert [column.name for column in SecurityAuditEvent.__table__.columns] == [
        "id",
        "occurred_at",
        "event_type",
        "reason_code",
        "subject_kind",
        "subject_id",
    ]


@pytest.mark.asyncio
async def test_insert_supplies_its_key_and_reads_nothing_back() -> None:
    session = _Session()
    event = SecurityEvent(
        "user.provisioned", "just_in_time", SubjectKind.PRIVATE_USER, SUBJECT_ID
    )

    await record_security_event(session, event)  # type: ignore[arg-type]
    await record_security_event(session, event)  # type: ignore[arg-type]

    first, second = session.statements
    compiled = first.compile(dialect=postgresql.dialect())  # type: ignore[no-untyped-call]
    sql = str(compiled)
    assert sql.startswith("INSERT INTO security_audit_events (id, event_type,")
    assert "RETURNING" not in sql
    assert compiled.params["subject_kind"] == "private_user"
    assert compiled.params["subject_id"] == SUBJECT_ID
    assert isinstance(compiled.params["id"], uuid.UUID)
    other = second.compile(dialect=postgresql.dialect())  # type: ignore[no-untyped-call]
    assert compiled.params["id"] != other.params["id"]
