"""Shared telemetry infrastructure (Architecture §4.1, §11.3).

From Block 2.6: durable, restricted security audit persistence
(``record_security_event``; ADR-0008 D7). Telemetry records events that the
owning modules decide on; it owns no business or security policy. Application
logs and operational telemetry (metrics, traces) are separate and are not audit
records.
"""

from app.infrastructure.telemetry.audit import (
    AUDIT_CODE_MAX_LENGTH,
    SecurityAuditEvent,
    SecurityEvent,
    SubjectKind,
    record_security_event,
)

__all__ = [
    "AUDIT_CODE_MAX_LENGTH",
    "SecurityAuditEvent",
    "SecurityEvent",
    "SubjectKind",
    "record_security_event",
]
