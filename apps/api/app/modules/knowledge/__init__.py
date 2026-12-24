"""Knowledge module: collections, documents, versions and chunks (Block 4.2).

ADR-0010 D1: owns collections, documents, document versions and chunks. Block
4.2 delivers the persistence and the collections API; upload, jobs, parsing and
chunking follow in Blocks 4.3-4.5. Persistence stays private to the module.

Public interface: ``create_knowledge_router``,
``install_knowledge_error_handlers`` and ``KnowledgeApiError``.
"""

from app.modules.knowledge.api import (
    KnowledgeApiError,
    create_knowledge_router,
    install_knowledge_error_handlers,
)

__all__ = [
    "KnowledgeApiError",
    "create_knowledge_router",
    "install_knowledge_error_handlers",
]
