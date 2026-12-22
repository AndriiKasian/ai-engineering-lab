"""Conversations module: application orchestration of LLM execution.

ADR-0009 D1: owns admission, attempts and finalization (Block 3.6) and, from
Block 3.7, routed admission (``ChatExecutor.route`` and decision-based
``ChatExecutor.admit``); chat runs,
conversations, messages, prompts and the SSE endpoint follow in Block 3.8.

Public interface: ``ChatExecutor``, ``ExecutionPolicy``, ``AdmittedAttempt``,
``ExecutionFinished``, ``ExecutionEvent``, ``RecoveryReport``,
``AdmissionRefusedError`` and ``AttemptNotClaimableError``; from Block 3.8 the
chat HTTP API (``create_conversations_router``, ``conversation_quota_policies``,
``install_chat_error_handlers``, ``ChatApiError``) and, from Task 3.8.3, the
chat runtime of the composition root (``create_chat_runtime``, ``ChatRuntime``)
and the run event contract (``RunEvent``). Persistence stays private to the
module.
"""

from app.modules.conversations.api import (
    CHAT_EXECUTOR_STATE_ATTRIBUTE,
    CHAT_RUNTIME_STATE_ATTRIBUTE,
    ChatApiError,
    conversation_quota_policies,
    create_conversations_router,
    install_chat_error_handlers,
    install_chat_request_limits,
    publish_run_event_schema,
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
    RunBinding,
    RunRecoveryReport,
)
from app.modules.conversations.streaming import (
    ChatRuntime,
    RunEvent,
    RunEventUnion,
    create_chat_runtime,
)

__all__ = [
    "CHAT_EXECUTOR_STATE_ATTRIBUTE",
    "CHAT_RUNTIME_STATE_ATTRIBUTE",
    "AdmissionPrelude",
    "AdmissionRefusedError",
    "AdmittedAttempt",
    "AttemptNotClaimableError",
    "ChatApiError",
    "ChatExecutor",
    "ChatRuntime",
    "ExecutionEvent",
    "ExecutionFinished",
    "ExecutionPolicy",
    "KindLimits",
    "RecoveryReport",
    "RunBinding",
    "RunEvent",
    "RunEventUnion",
    "RunRecoveryReport",
    "conversation_quota_policies",
    "create_chat_runtime",
    "create_conversations_router",
    "install_chat_error_handlers",
    "install_chat_request_limits",
    "publish_run_event_schema",
]
