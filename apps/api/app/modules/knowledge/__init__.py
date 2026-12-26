"""Knowledge module: collections, documents, versions and chunks (Block 4.2).

ADR-0010 D1: owns collections, documents, document versions and chunks. Block
4.2 delivers the persistence and the collections API; upload, jobs, parsing and
chunking follow in Blocks 4.3-4.5. Persistence stays private to the module.

Public interface: ``create_knowledge_router``,
``install_knowledge_error_handlers`` and ``KnowledgeApiError``; from Block 4.3 the
version lifecycle operations (``lock_version``, ``begin_processing``,
``schedule_retry``, ``fail_version``, ``reopen_failed_version``,
``require_parsed``, ``VersionState``)
that the ingestion module uses inside a caller-owned transaction.
"""

from app.modules.knowledge.api import (
    KnowledgeApiError,
    create_knowledge_router,
    install_knowledge_error_handlers,
)
from app.modules.knowledge.lifecycle import (
    VersionLock,
    VersionState,
    begin_processing,
    fail_version,
    lock_version,
    reopen_failed_version,
    require_parsed,
    schedule_retry,
)

__all__ = [
    "KnowledgeApiError",
    "VersionLock",
    "VersionState",
    "begin_processing",
    "create_knowledge_router",
    "fail_version",
    "install_knowledge_error_handlers",
    "lock_version",
    "reopen_failed_version",
    "require_parsed",
    "schedule_retry",
]
