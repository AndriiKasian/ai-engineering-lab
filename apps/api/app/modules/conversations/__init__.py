"""Conversations module: application orchestration of LLM execution.

ADR-0009 D1: owns admission, attempts and finalization (Block 3.6) and, from
Block 3.7, routed admission (``ChatExecutor.route`` and decision-based
``ChatExecutor.admit``); chat runs,
conversations, messages, prompts and the SSE endpoint follow in Block 3.8.

Public interface: ``ChatExecutor``, ``ExecutionPolicy``, ``AdmittedAttempt``,
``ExecutionFinished``, ``ExecutionEvent``, ``RecoveryReport``,
``AdmissionRefusedError`` and ``AttemptNotClaimableError``. Persistence stays
private to the module.
"""

from app.modules.conversations.execution import (
    AdmissionRefusedError,
    AdmittedAttempt,
    AttemptNotClaimableError,
    ChatExecutor,
    ExecutionEvent,
    ExecutionFinished,
    ExecutionPolicy,
    KindLimits,
    RecoveryReport,
)

__all__ = [
    "AdmissionRefusedError",
    "AdmittedAttempt",
    "AttemptNotClaimableError",
    "ChatExecutor",
    "ExecutionEvent",
    "ExecutionFinished",
    "ExecutionPolicy",
    "KindLimits",
    "RecoveryReport",
]
