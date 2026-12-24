"""create the knowledge schema: collections, documents, versions and chunks

Revision ID: e5b8d3a1c746
Revises: d4a7c2e91b35
Create Date: 2026-12-24 10:00:00.000000+00:00

Block 4.2 (ADR-0010 D1-D2). Four tables owned by the knowledge module:

- ``collections``: the owner (``owner_kind``, ``owner_id``) stated once, a name
  of 1-100 characters and a logical-deletion mark.
- ``documents``: belong to a collection; ``last_version_number`` allocates
  version numbers monotonically; ``active_version_id`` is nullable and, when
  set, must be a version of the same document (composite foreign key). Stage 4
  never sets it.
- ``document_versions``: unique ``(document_id, version_number)`` and unique
  opaque ``storage_key``; the Stage 4 states; ``deleted_at`` is set if and only
  if the status is ``deleted``.
- ``chunks``: unique ``(version_id, ordinal)``, token count and provenance.

No foreign key cascades: a parent row with children cannot be removed, so
nothing bypasses the cleanup and quota rules of Blocks 4.3-4.4.

Runtime privileges (``aiel_app``) replace the default table-wide privileges:
``collections``: ``SELECT``; ``INSERT`` of ``id``, ``owner_kind``, ``owner_id``
and ``name`` (timestamps are server-set); ``UPDATE`` of ``name`` and
``updated_at`` only. ``documents``, ``document_versions`` and ``chunks``: none
(Blocks 4.3-4.5 grant what their operations need). No ``DELETE`` or
``TRUNCATE`` anywhere. The worker role and its grants belong to Block 4.3.

Downgrade drops the four tables, which discards their rows; no other table is
touched.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# Revision identifiers, used by Alembic.
revision: str = "e5b8d3a1c746"
down_revision: str | Sequence[str] | None = "d4a7c2e91b35"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_STATUSES = "'uploaded', 'processing', 'retry_pending', 'parsed', 'failed', 'deleted'"
_MEDIA_TYPES = "'application/pdf', 'text/markdown', 'text/plain'"
_NOW = sa.text("now()")


def upgrade() -> None:
    op.create_table(
        "collections",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_kind", sa.String(length=16), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=_NOW,
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=_NOW,
            nullable=False,
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "owner_kind IN ('private', 'demo')",
            name=op.f("ck_collections_owner_kind_known"),
        ),
        sa.CheckConstraint(
            "char_length(btrim(name)) BETWEEN 1 AND 100",
            name=op.f("ck_collections_name_length"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_collections")),
    )
    op.create_index(
        "ix_collections_owner_created",
        "collections",
        ["owner_kind", "owner_id", "created_at", "id"],
        unique=False,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_table(
        "documents",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("collection_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column(
            "last_version_number", sa.Integer(), server_default="0", nullable=False
        ),
        sa.Column("active_version_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=_NOW,
            nullable=False,
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "char_length(btrim(title)) BETWEEN 1 AND 255",
            name=op.f("ck_documents_title_length"),
        ),
        sa.CheckConstraint(
            "last_version_number >= 0",
            name=op.f("ck_documents_last_version_not_negative"),
        ),
        sa.ForeignKeyConstraint(
            ["collection_id"],
            ["collections.id"],
            name=op.f("fk_documents_collection_id_collections"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_documents")),
    )
    op.create_index(
        "ix_documents_collection_created",
        "documents",
        ["collection_id", "created_at", "id"],
        unique=False,
    )
    op.create_table(
        "document_versions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column(
            "status", sa.String(length=16), server_default="uploaded", nullable=False
        ),
        sa.Column("storage_key", sa.String(length=64), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("media_type", sa.String(length=100), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.LargeBinary(), nullable=False),
        sa.Column("page_count", sa.Integer(), nullable=True),
        sa.Column("chunking_config", postgresql.JSONB(), nullable=True),
        sa.Column("failure_code", sa.String(length=48), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=_NOW,
            nullable=False,
        ),
        sa.Column("parsed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("object_removed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "version_number >= 1",
            name=op.f("ck_document_versions_version_number_positive"),
        ),
        sa.CheckConstraint(
            f"status IN ({_STATUSES})", name=op.f("ck_document_versions_status_known")
        ),
        sa.CheckConstraint(
            "(status = 'deleted') = (deleted_at IS NOT NULL)",
            name=op.f("ck_document_versions_deleted_consistent"),
        ),
        sa.CheckConstraint(
            "storage_key ~ '^[A-Za-z0-9_-]{1,64}$'",
            name=op.f("ck_document_versions_storage_key_opaque"),
        ),
        sa.CheckConstraint(
            f"media_type IN ({_MEDIA_TYPES})",
            name=op.f("ck_document_versions_media_type_known"),
        ),
        sa.CheckConstraint(
            "char_length(btrim(filename)) BETWEEN 1 AND 255",
            name=op.f("ck_document_versions_filename_length"),
        ),
        sa.CheckConstraint(
            "size_bytes >= 1", name=op.f("ck_document_versions_size_positive")
        ),
        sa.CheckConstraint(
            "octet_length(sha256) = 32", name=op.f("ck_document_versions_sha256_length")
        ),
        sa.CheckConstraint(
            "page_count IS NULL OR page_count >= 1",
            name=op.f("ck_document_versions_page_count_positive"),
        ),
        sa.CheckConstraint(
            "failure_code IS NULL OR failure_code ~ '^[a-z][a-z0-9_]*$'",
            name=op.f("ck_document_versions_failure_code_format"),
        ),
        sa.CheckConstraint(
            "status <> 'failed' OR failure_code IS NOT NULL",
            name=op.f("ck_document_versions_failed_has_reason"),
        ),
        sa.CheckConstraint(
            "status <> 'parsed' OR "
            "(parsed_at IS NOT NULL AND chunking_config IS NOT NULL)",
            name=op.f("ck_document_versions_parsed_complete"),
        ),
        sa.CheckConstraint(
            "object_removed_at IS NULL OR status = 'deleted'",
            name=op.f("ck_document_versions_removal_only_when_deleted"),
        ),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["documents.id"],
            name=op.f("fk_document_versions_document_id_documents"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_document_versions")),
        sa.UniqueConstraint(
            "document_id",
            "version_number",
            name=op.f("uq_document_versions_document_id_version_number"),
        ),
        sa.UniqueConstraint(
            "document_id", "id", name=op.f("uq_document_versions_document_id_id")
        ),
        sa.UniqueConstraint(
            "storage_key", name=op.f("uq_document_versions_storage_key")
        ),
    )
    # The active version must be a version of the same document (MATCH SIMPLE:
    # not checked while active_version_id is NULL). Added after both tables exist.
    op.create_foreign_key(
        op.f("fk_documents_id_active_version_id_document_versions"),
        "documents",
        "document_versions",
        ["id", "active_version_id"],
        ["document_id", "id"],
    )
    op.create_table(
        "chunks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("token_count", sa.Integer(), nullable=False),
        sa.Column("page", sa.Integer(), nullable=True),
        sa.Column("heading_path", postgresql.ARRAY(sa.Text()), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=_NOW,
            nullable=False,
        ),
        sa.CheckConstraint("ordinal >= 0", name=op.f("ck_chunks_ordinal_not_negative")),
        sa.CheckConstraint(
            "octet_length(content) BETWEEN 1 AND 65536",
            name=op.f("ck_chunks_content_length"),
        ),
        sa.CheckConstraint(
            "token_count >= 1", name=op.f("ck_chunks_token_count_positive")
        ),
        sa.CheckConstraint(
            "page IS NULL OR page >= 1", name=op.f("ck_chunks_page_positive")
        ),
        sa.ForeignKeyConstraint(
            ["version_id"],
            ["document_versions.id"],
            name=op.f("fk_chunks_version_id_document_versions"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_chunks")),
        sa.UniqueConstraint(
            "version_id", "ordinal", name=op.f("uq_chunks_version_id_ordinal")
        ),
    )
    for table in ("collections", "documents", "document_versions", "chunks"):
        op.execute(f"REVOKE ALL ON {table} FROM aiel_app")
    op.execute("GRANT SELECT ON collections TO aiel_app")
    op.execute(
        "GRANT INSERT (id, owner_kind, owner_id, name) ON collections TO aiel_app"
    )
    op.execute("GRANT UPDATE (name, updated_at) ON collections TO aiel_app")


def downgrade() -> None:
    op.drop_table("chunks")
    op.drop_constraint(
        op.f("fk_documents_id_active_version_id_document_versions"),
        "documents",
        type_="foreignkey",
    )
    op.drop_table("document_versions")
    op.drop_index("ix_documents_collection_created", table_name="documents")
    op.drop_table("documents")
    op.drop_index(
        "ix_collections_owner_created",
        table_name="collections",
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.drop_table("collections")
