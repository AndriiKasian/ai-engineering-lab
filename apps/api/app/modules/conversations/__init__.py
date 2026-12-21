"""Conversations module: application orchestration of LLM execution.

ADR-0009 D1: owns admission, attempts and finalization (Block 3.6) and, from
Block 3.7, routed admission (``ChatExecutor.route`` and decision-based
``ChatExecutor.admit``); chat runs,
conversations, messages, prompts and the SSE endpoint follow in Block 3.8.

Public interface: ``ChatExecutor``, ``ExecutionPolicy``, ``AdmittedAttempt``,
``ExecutionFinished``, ``ExecutionEvent``, ``RecoveryReport``,
``AdmissionRefusedError`` and ``AttemptNotClaimableError``; from Block 3.8 the
chat HTTP API (``create_conversations_router``, ``conversation_quota_policies``,
``install_chat_error_handlers``, ``ChatApiError``). Persistence stays private
to the module.
"""

from app.modules.conversations.api import (
    ChatApiError,
    conversation_quota_policies,
    create_conversations_router,
    install_chat_error_handlers,
    install_chat_request_limits,
)
from app.modules.conversations.execution import (
    AdmissionPrelude,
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
    "AdmissionPrelude",
    "AdmissionRefusedError",
    "AdmittedAttempt",
    "AttemptNotClaimableError",
    "ChatApiError",
    "ChatExecutor",
    "ExecutionEvent",
    "ExecutionFinished",
    "ExecutionPolicy",
    "KindLimits",
    "RecoveryReport",
    "conversation_quota_policies",
    "create_conversations_router",
    "install_chat_error_handlers",
    "install_chat_request_limits",
]
