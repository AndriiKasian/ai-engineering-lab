"""Tables owned by the knowledge module (Block 4.2; ADR-0010 D1-D2).

``collections`` state their owner once (private user or demo session, the
convention of ``conversations``); ``documents`` reach it through their
collection, ``document_versions`` through their document and ``chunks`` through
their version. Owner isolation is therefore a join in SQL, never a filter after
the read.

There is **no cascade** anywhere (no ``ON DELETE CASCADE``): deleting a parent
row that still has children is refused by the database, so nothing can bypass
the fenced cleanup and the stored-byte quota accounting of Blocks 4.3-4.4. Rows
are deleted logically (``deleted_at``); the runtime role has no ``DELETE``.

Versions (ADR-0010 D2): version numbers are allocated per document from
``documents.last_version_number`` and are never reused. ``documents.active_
version_id`` is constrained to a version of the same document by a composite
foreign key; Stage 4 never sets it (activation is Stage 5). ``status`` holds the
Stage 4 states; ``deleted`` is terminal and ``deleted_at`` is set if and only if
the status is ``deleted``. ``storage_key`` is an opaque, never reused key.

Runtime privileges (``aiel_app``) are granted per implemented operation by the
migration: ``collections`` only; none yet on the other tables (Blocks 4.3-4.5
grant theirs).
"""

import uuid
from datetime import datetime
from typing import Any, Final

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.base import Base

OWNER_KINDS: Final = ("private", "demo")
# Stage 4 states of a version; Stage 5 adds indexed, active, inactive, superseded.
VERSION_STATUSES: Final = (
    "uploaded",
    "processing",
    "retry_pending",
    "parsed",
    "failed",
    "deleted",
)
MEDIA_TYPES: Final = ("application/pdf", "text/markdown", "text/plain")
MAX_COLLECTION_NAME_LENGTH: Final = 100
MAX_DOCUMENT_TITLE_LENGTH: Final = 255
MAX_CHUNK_BYTES: Final = 65_536


def _quoted(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{value}'" for value in values)


class Collection(Base):
    """A named group of documents, owned by one principal."""

    __tablename__ = "collections"
    __table_args__ = (
        CheckConstraint(
            f"owner_kind IN ({_quoted(OWNER_KINDS)})", name="owner_kind_known"
        ),
        CheckConstraint(
            f"char_length(btrim(name)) BETWEEN 1 AND {MAX_COLLECTION_NAME_LENGTH}",
            name="name_length",
        ),
        Index(
            "ix_collections_owner_created",
            "owner_kind",
            "owner_id",
            "created_at",
            "id",
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    owner_kind: Mapped[str] = mapped_column(String(16))
    owner_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    name: Mapped[str] = mapped_column(String(MAX_COLLECTION_NAME_LENGTH))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Document(Base):
    """A logical document of a collection; its content lives in versions."""

    __tablename__ = "documents"
    __table_args__ = (
        CheckConstraint(
            f"char_length(btrim(title)) BETWEEN 1 AND {MAX_DOCUMENT_TITLE_LENGTH}",
            name="title_length",
        ),
        CheckConstraint("last_version_number >= 0", name="last_version_not_negative"),
        # The active version must be a version of this very document (ADR-0010
        # D2). The target is unique on (document_id, id). Not enforced while
        # active_version_id is NULL (MATCH SIMPLE), which is always in Stage 4.
        ForeignKeyConstraint(
            ["id", "active_version_id"],
            ["document_versions.document_id", "document_versions.id"],
            name="fk_documents_id_active_version_id_document_versions",
            use_alter=True,
        ),
        Index("ix_documents_collection_created", "collection_id", "created_at", "id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    collection_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("collections.id"))
    title: Mapped[str] = mapped_column(String(MAX_DOCUMENT_TITLE_LENGTH))
    last_version_number: Mapped[int] = mapped_column(Integer, server_default="0")
    active_version_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DocumentVersion(Base):
    """One uploaded version of a document and its Stage 4 processing state."""

    __tablename__ = "document_versions"
    __table_args__ = (
        UniqueConstraint("document_id", "version_number"),
        # Target of the document's composite active-version foreign key.
        UniqueConstraint("document_id", "id"),
        UniqueConstraint("storage_key"),
        CheckConstraint("version_number >= 1", name="version_number_positive"),
        CheckConstraint(
            f"status IN ({_quoted(VERSION_STATUSES)})", name="status_known"
        ),
        CheckConstraint(
            "(status = 'deleted') = (deleted_at IS NOT NULL)",
            name="deleted_consistent",
        ),
        CheckConstraint(
            "storage_key ~ '^[A-Za-z0-9_-]{1,64}$'", name="storage_key_opaque"
        ),
        CheckConstraint(
            f"media_type IN ({_quoted(MEDIA_TYPES)})", name="media_type_known"
        ),
        CheckConstraint(
            f"char_length(btrim(filename)) BETWEEN 1 AND {MAX_DOCUMENT_TITLE_LENGTH}",
            name="filename_length",
        ),
        CheckConstraint("size_bytes >= 1", name="size_positive"),
        CheckConstraint("octet_length(sha256) = 32", name="sha256_length"),
        CheckConstraint(
            "page_count IS NULL OR page_count >= 1", name="page_count_positive"
        ),
        CheckConstraint(
            "failure_code IS NULL OR failure_code ~ '^[a-z][a-z0-9_]*$'",
            name="failure_code_format",
        ),
        CheckConstraint(
            "status <> 'failed' OR failure_code IS NOT NULL",
            name="failed_has_reason",
        ),
        CheckConstraint(
            "status <> 'parsed' OR "
            "(parsed_at IS NOT NULL AND chunking_config IS NOT NULL)",
            name="parsed_complete",
        ),
        CheckConstraint(
            "object_removed_at IS NULL OR status = 'deleted'",
            name="removal_only_when_deleted",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    document_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("documents.id"))
    version_number: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), server_default="uploaded")
    storage_key: Mapped[str] = mapped_column(String(64))
    filename: Mapped[str] = mapped_column(String(MAX_DOCUMENT_TITLE_LENGTH))
    media_type: Mapped[str] = mapped_column(String(100))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[bytes] = mapped_column(LargeBinary)
    page_count: Mapped[int | None] = mapped_column(Integer)
    chunking_config: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    failure_code: Mapped[str | None] = mapped_column(String(48))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    parsed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    object_removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Chunk(Base):
    """A parsed chunk of one version, with its provenance and token count."""

    __tablename__ = "chunks"
    __table_args__ = (
        UniqueConstraint("version_id", "ordinal"),
        CheckConstraint("ordinal >= 0", name="ordinal_not_negative"),
        CheckConstraint(
            f"octet_length(content) BETWEEN 1 AND {MAX_CHUNK_BYTES}",
            name="content_length",
        ),
        CheckConstraint("token_count >= 1", name="token_count_positive"),
        CheckConstraint("page IS NULL OR page >= 1", name="page_positive"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("document_versions.id")
    )
    ordinal: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    token_count: Mapped[int] = mapped_column(Integer)
    # Provenance (ADR-0010 D5): a PDF chunk never spans a page; a Markdown chunk
    # carries its heading path.
    page: Mapped[int | None] = mapped_column(Integer)
    heading_path: Mapped[list[str] | None] = mapped_column(ARRAY(Text))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
