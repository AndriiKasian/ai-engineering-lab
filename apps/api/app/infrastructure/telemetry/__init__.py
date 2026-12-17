"""Shared telemetry infrastructure (Architecture §4.1, §11.3).

From Block 2.6: durable, restricted security audit persistence
(``record_security_event``; ADR-0008 D7). Telemetry records events that the
owning modules decide on; it owns no business or security policy. Application
logs and operational telemetry (metrics, traces) are separate and are not audit
records.

From Block 3.6: LLM usage records (``record_llm_usage``; ADR-0009 D15),
insert-only for the runtime role, without prompt or response content.
"""

from app.infrastructure.telemetry.audit import (
    AUDIT_CODE_MAX_LENGTH,
    SecurityAuditEvent,
    SecurityEvent,
    SubjectKind,
    record_security_event,
)
from app.infrastructure.telemetry.usage import (
    LLMUsageRecord,
    RoutingRecord,
    UsageRecord,
    record_llm_usage,
    routing_columns,
    routing_from_columns,
    routing_shape_sql,
)

__all__ = [
    "AUDIT_CODE_MAX_LENGTH",
    "LLMUsageRecord",
    "RoutingRecord",
    "SecurityAuditEvent",
    "SecurityEvent",
    "SubjectKind",
    "UsageRecord",
    "record_llm_usage",
    "record_security_event",
    "routing_columns",
    "routing_from_columns",
    "routing_shape_sql",
]
