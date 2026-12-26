"""Knowledge schema, privileges and the collections API (Block 4.2).

The real application runs as the runtime role ``aiel_app`` on the migrated
disposable database; constraints are exercised as the table owner (the migration
role), and privileges as the real runtime role. Nothing here touches the Owner's
development database.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
import pytest
from alembic import command
from alembic.config import Config
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.config import Settings
from app.infrastructure.database import create_database
from app.infrastructure.database.migrations import create_migration_engine
from app.main_api import create_app
from app.modules.knowledge.infrastructure.collections import allocate_version_number
from tests.support.identity import (
    AUTH_SETTINGS,
    KeySetServer,
    key_set,
    public_jwk,
    serving,
    sign,
    valid_claims,
)

COLLECTIONS = "/api/v1/collections"
DEMO_SESSIONS = "/api/v1/auth/demo-sessions"
KEY_SET = key_set(public_jwk("key-1"))
INSUFFICIENT_PRIVILEGE = "42501"
CHECK_VIOLATION = "23514"
UNIQUE_VIOLATION = "23505"
FOREIGN_KEY_VIOLATION = "23503"
NOT_NULL_VIOLATION = "23502"
STRING_TOO_LONG = "22001"
NOT_FOUND = {
    "error": {
        "code": "collection_not_found",
        "message": "The collection does not exist.",
    }
}


def _bearer(subject: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {sign(valid_claims(sub=subject))}"}


@asynccontextmanager
async def _api(database_url: SecretStr) -> AsyncIterator[httpx.AsyncClient]:
    configured = Settings(
        environment="test", database_url=database_url, **AUTH_SETTINGS
    )
    server = KeySetServer(serving(KEY_SET))
    application = create_app(configured, key_set_transport=server.transport())
    async with application.router.lifespan_context(application):
        transport = httpx.ASGITransport(app=application, raise_app_exceptions=False)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            yield client


def _query(url: SecretStr, sql: str, **parameters: object) -> list[tuple[Any, ...]]:
    engine = create_migration_engine(url)
    try:
        with engine.connect() as connection:
            return [tuple(row) for row in connection.execute(text(sql), parameters)]
    finally:
        engine.dispose()


def _execute(url: SecretStr, sql: str, **parameters: object) -> None:
    engine = create_migration_engine(url)
    try:
        with engine.begin() as connection:
            connection.execute(text(sql), parameters)
    finally:
        engine.dispose()


def _sqlstate(url: SecretStr, sql: str, **parameters: object) -> str | None:
    """The SQLSTATE of a statement the table owner runs; None if it succeeds."""
    try:
        _execute(url, sql, **parameters)
    except DBAPIError as error:
        return getattr(error.orig, "sqlstate", None)
    return None


async def _runtime(app_url: SecretStr, sql: str) -> str | None:
    """Run ``sql`` as ``aiel_app``; the SQLSTATE of a refusal, or None."""
    database = create_database(app_url)
    try:
        async with database.session_factory() as session:
            try:
                async with session.begin():
                    await session.execute(text(sql))
            except DBAPIError as error:
                return getattr(error.orig, "sqlstate", None)
        return None
    finally:
        await database.dispose()


# --- seed helpers (table owner) -------------------------------------------------


def _collection(
    url: SecretStr, *, kind: str = "private", owner: uuid.UUID | None = None
) -> uuid.UUID:
    collection = uuid.uuid4()
    _execute(
        url,
        "INSERT INTO aiel.collections (id, owner_kind, owner_id, name) "
        "VALUES (:id, :kind, :owner, 'seed')",
        id=collection,
        kind=kind,
        owner=owner or uuid.uuid4(),
    )
    return collection


def _document(url: SecretStr, collection: uuid.UUID | None = None) -> uuid.UUID:
    document = uuid.uuid4()
    _execute(
        url,
        "INSERT INTO aiel.documents (id, collection_id, title) "
        "VALUES (:id, :collection, 'doc')",
        id=document,
        collection=collection or _collection(url),
    )
    return document


_VERSION = (
    "INSERT INTO aiel.document_versions (id, document_id, version_number, status, "
    "storage_key, filename, media_type, size_bytes, sha256, failure_code, "
    "parsed_at, chunking_config, deleted_at, object_removed_at) VALUES (:id, "
    ":document, :number, :status, :key, :filename, :media, :size, "
    "decode(repeat('ab', 32), 'hex'), :failure, :parsed, "
    "CAST(:config AS jsonb), :deleted, :removed)"
)


def _version_sql(parent: uuid.UUID, **overrides: Any) -> tuple[str, dict[str, Any]]:
    values: dict[str, Any] = {
        "id": uuid.uuid4(),
        "document": parent,
        "number": 1,
        "status": "uploaded",
        "key": uuid.uuid4().hex,
        "filename": "a.pdf",
        "media": "application/pdf",
        "size": 10,
        "failure": None,
        "parsed": None,
        "config": None,
        "deleted": None,
        "removed": None,
    }
    values.update(overrides)
    return _VERSION, values


def _version(url: SecretStr, document: uuid.UUID, **overrides: Any) -> uuid.UUID:
    sql, values = _version_sql(document, **overrides)
    _execute(url, sql, **values)
    return uuid.UUID(str(values["id"]))


# --- schema: invariants the database enforces ----------------------------------


def test_the_database_rejects_invalid_collections_documents_and_versions(
    migrated: Config, migrator_url: SecretStr
) -> None:
    collection = _collection(migrator_url)
    document = _document(migrator_url, collection)
    _version(migrator_url, document, number=1, key="taken-key")
    cases: list[tuple[str, str, dict[str, Any]]] = [
        (
            CHECK_VIOLATION,
            "INSERT INTO aiel.collections (id, owner_kind, owner_id, name) "
            "VALUES (gen_random_uuid(), 'other', gen_random_uuid(), 'n')",
            {},
        ),
        (
            CHECK_VIOLATION,
            "INSERT INTO aiel.collections (id, owner_kind, owner_id, name) "
            "VALUES (gen_random_uuid(), 'demo', gen_random_uuid(), '   ')",
            {},
        ),
        (
            STRING_TOO_LONG,
            "INSERT INTO aiel.collections (id, owner_kind, owner_id, name) VALUES "
            "(gen_random_uuid(), 'demo', gen_random_uuid(), repeat('x', 101))",
            {},
        ),
        (
            FOREIGN_KEY_VIOLATION,
            "INSERT INTO aiel.documents (id, collection_id, title) VALUES "
            "(gen_random_uuid(), gen_random_uuid(), 't')",
            {},
        ),
        (
            CHECK_VIOLATION,
            "INSERT INTO aiel.documents (id, collection_id, title) "
            "VALUES (gen_random_uuid(), :c, ' ')",
            {"c": collection},
        ),
        (
            CHECK_VIOLATION,
            "INSERT INTO aiel.documents (id, collection_id, title, "
            "last_version_number) VALUES (gen_random_uuid(), :c, 't', -1)",
            {"c": collection},
        ),
    ]
    version_cases: list[tuple[str, dict[str, Any]]] = [
        (CHECK_VIOLATION, {"status": "indexed"}),
        (CHECK_VIOLATION, {"number": 0}),
        (CHECK_VIOLATION, {"key": "a/b"}),
        (CHECK_VIOLATION, {"key": ""}),
        (CHECK_VIOLATION, {"media": "image/png"}),
        (CHECK_VIOLATION, {"size": 0}),
        (CHECK_VIOLATION, {"filename": "  "}),
        # deleted_at is set if and only if the status is deleted.
        (CHECK_VIOLATION, {"deleted": "2026-12-24T00:00:00Z"}),
        (CHECK_VIOLATION, {"status": "deleted"}),
        (CHECK_VIOLATION, {"failure": "Bad Code"}),
        (CHECK_VIOLATION, {"status": "failed"}),
        (CHECK_VIOLATION, {"status": "parsed"}),
        (CHECK_VIOLATION, {"status": "parsed", "parsed": "2026-12-24T00:00:00Z"}),
        (CHECK_VIOLATION, {"removed": "2026-12-24T00:00:00Z"}),
        (UNIQUE_VIOLATION, {"number": 1}),
        (UNIQUE_VIOLATION, {"key": "taken-key", "number": 2}),
        (FOREIGN_KEY_VIOLATION, {"document": uuid.uuid4(), "number": 3}),
    ]
    for expected, sql, parameters in cases:
        assert _sqlstate(migrator_url, sql, **parameters) == expected, sql
    for expected, overrides in version_cases:
        sql, values = _version_sql(document, **{"number": 2, **overrides})
        assert _sqlstate(migrator_url, sql, **values) == expected, overrides
    # The valid forms of the states the checks single out are accepted.
    ok = [
        {"number": 5, "status": "failed", "failure": "invalid_content"},
        {
            "number": 6,
            "status": "parsed",
            "parsed": "2026-12-24T00:00:00Z",
            "config": '{"tokenizer": "cl100k_base"}',
        },
        {
            "number": 7,
            "status": "deleted",
            "deleted": "2026-12-24T00:00:00Z",
            "removed": "2026-12-24T00:00:00Z",
        },
    ]
    for overrides in ok:
        sql, values = _version_sql(document, **overrides)
        assert _sqlstate(migrator_url, sql, **values) is None, overrides


def test_chunks_enforce_ordinals_content_and_provenance(
    migrated: Config, migrator_url: SecretStr
) -> None:
    version = _version(migrator_url, _document(migrator_url))
    insert = (
        "INSERT INTO aiel.chunks (id, version_id, ordinal, content, token_count, "
        "page, heading_path) VALUES (gen_random_uuid(), :v, :o, :c, :t, :p, "
        "CAST(:h AS text[]))"
    )

    def chunk(**overrides: Any) -> str | None:
        values: dict[str, Any] = {
            "v": version,
            "o": 0,
            "c": "text",
            "t": 3,
            "p": None,
            "h": None,
        }
        values.update(overrides)
        return _sqlstate(migrator_url, insert, **values)

    assert chunk() is None
    assert chunk(o=1, p=2, h="{Intro,Scope}") is None
    assert chunk(o=0) == UNIQUE_VIOLATION
    assert chunk(o=-1) == CHECK_VIOLATION
    assert chunk(o=2, c="") == CHECK_VIOLATION
    assert chunk(o=3, c="x" * 65_537) == CHECK_VIOLATION
    assert chunk(o=4, t=0) == CHECK_VIOLATION
    assert chunk(o=5, p=0) == CHECK_VIOLATION
    assert chunk(o=6, v=uuid.uuid4()) == FOREIGN_KEY_VIOLATION


def test_the_active_version_must_belong_to_the_same_document(
    migrated: Config, migrator_url: SecretStr
) -> None:
    own, other = _document(migrator_url), _document(migrator_url)
    own_version = _version(migrator_url, own)
    other_version = _version(migrator_url, other)
    update = "UPDATE aiel.documents SET active_version_id = :v WHERE id = :d"

    assert _sqlstate(migrator_url, update, v=other_version, d=own) == (
        FOREIGN_KEY_VIOLATION
    )
    assert _sqlstate(migrator_url, update, v=uuid.uuid4(), d=own) == (
        FOREIGN_KEY_VIOLATION
    )
    # The schema allows the document's own version (Stage 5 activates; Stage 4
    # never sets it, and the runtime role cannot, see the privilege tests).
    assert _sqlstate(migrator_url, update, v=own_version, d=own) is None


def test_no_foreign_key_cascades_so_parents_with_children_cannot_be_removed(
    migrated: Config, migrator_url: SecretStr
) -> None:
    collection = _collection(migrator_url)
    document = _document(migrator_url, collection)
    version = _version(migrator_url, document)
    _execute(
        migrator_url,
        "INSERT INTO aiel.chunks (id, version_id, ordinal, content, token_count) "
        "VALUES (gen_random_uuid(), :v, 0, 'c', 1)",
        v=version,
    )

    assert _sqlstate(
        migrator_url, "DELETE FROM aiel.document_versions WHERE id = :v", v=version
    ) == (FOREIGN_KEY_VIOLATION)
    assert _sqlstate(
        migrator_url, "DELETE FROM aiel.documents WHERE id = :d", d=document
    ) == (FOREIGN_KEY_VIOLATION)
    assert _sqlstate(
        migrator_url, "DELETE FROM aiel.collections WHERE id = :c", c=collection
    ) == (FOREIGN_KEY_VIOLATION)
    assert _query(
        migrator_url,
        "SELECT count(*) FROM pg_constraint WHERE contype = 'f' "
        "AND confdeltype <> 'a' AND connamespace = 'aiel'::regnamespace "
        "AND conrelid::regclass::text IN ('collections', 'documents', "
        "'document_versions', 'chunks')",
    ) == [(0,)]


@pytest.mark.asyncio
async def test_version_numbers_are_allocated_monotonically_and_never_reused(
    migrated: Config, migrator_url: SecretStr
) -> None:
    document = _document(migrator_url)
    database = create_database(migrator_url)
    try:

        async def allocate() -> int | None:
            async with database.session_factory() as session, session.begin():
                return await allocate_version_number(session, document)

        numbers = await asyncio.gather(*(allocate() for _ in range(12)))
        assert sorted(n for n in numbers if n is not None) == list(range(1, 13))
        # A deleted version frees nothing: the counter only grows.
        _version(
            migrator_url,
            document,
            number=12,
            status="deleted",
            deleted="2026-12-24T00:00:00Z",
        )
        assert await allocate() == 13
        # A deleted document allocates nothing.
        _execute(
            migrator_url,
            "UPDATE aiel.documents SET deleted_at = now() WHERE id = :d",
            d=document,
        )
        assert await allocate() is None
    finally:
        await database.dispose()
    assert _query(
        migrator_url,
        "SELECT last_version_number FROM aiel.documents WHERE id = :d",
        d=document,
    ) == [(13,)]


# --- privileges -----------------------------------------------------------------

_TABLES = ("collections", "documents", "document_versions", "chunks")


def test_the_runtime_role_holds_only_the_grants_of_the_implemented_operations(
    migrated: Config, migrator_url: SecretStr
) -> None:
    owners = _query(
        migrator_url,
        "SELECT tablename, tableowner FROM pg_tables WHERE schemaname = 'aiel' "
        "AND tablename = ANY(:tables) ORDER BY 1",
        tables=list(_TABLES),
    )
    table_grants = _query(
        migrator_url,
        "SELECT table_name, string_agg(privilege_type, ',' ORDER BY privilege_type) "
        "FROM information_schema.role_table_grants WHERE grantee = 'aiel_app' "
        "AND table_schema = 'aiel' AND table_name = ANY(:tables) "
        "GROUP BY table_name ORDER BY 1",
        tables=list(_TABLES),
    )
    column_grants = _query(
        migrator_url,
        "SELECT table_name, privilege_type, string_agg(column_name, ',' "
        "ORDER BY column_name) FROM information_schema.column_privileges "
        "WHERE grantee = 'aiel_app' AND table_schema = 'aiel' "
        "AND table_name = ANY(:tables) AND privilege_type IN ('INSERT', 'UPDATE') "
        "GROUP BY table_name, privilege_type ORDER BY 1, 2",
        tables=list(_TABLES),
    )
    assert owners == [(table, "aiel_migrator") for table in sorted(_TABLES)]
    # SELECT on collections; from Block 4.3 also SELECT on document_versions (the
    # manual retry of a failed ingestion); nothing on documents and chunks.
    assert table_grants == [
        ("collections", "SELECT"),
        ("document_versions", "SELECT"),
    ]
    assert column_grants == [
        ("collections", "INSERT", "id,name,owner_id,owner_kind"),
        ("collections", "UPDATE", "name,updated_at"),
        ("document_versions", "UPDATE", "failure_code,status"),
    ]
    command.check(migrated)


@pytest.mark.parametrize(
    "statement",
    [
        # Collections: nothing but the implemented operations.
        "DELETE FROM collections",
        "TRUNCATE collections",
        "UPDATE collections SET owner_id = gen_random_uuid()",
        "UPDATE collections SET owner_kind = 'demo'",
        "UPDATE collections SET created_at = now()",
        "UPDATE collections SET deleted_at = now()",
        "UPDATE collections SET id = gen_random_uuid()",
        "INSERT INTO collections (id, owner_kind, owner_id, name, deleted_at) "
        "VALUES (gen_random_uuid(), 'demo', gen_random_uuid(), 'n', now())",
        "INSERT INTO collections (id, owner_kind, owner_id, name, created_at) "
        "VALUES (gen_random_uuid(), 'demo', gen_random_uuid(), 'n', now())",
        # The other tables are closed to the runtime role until Blocks 4.3-4.5.
        "SELECT 1 FROM documents",
        "SELECT 1 FROM chunks",
        "INSERT INTO documents (id, collection_id, title) "
        "VALUES (gen_random_uuid(), gen_random_uuid(), 't')",
        "UPDATE documents SET active_version_id = gen_random_uuid()",
        "UPDATE documents SET last_version_number = 1",
        "UPDATE document_versions SET page_count = 1",
        "UPDATE document_versions SET deleted_at = now()",
        "DELETE FROM documents",
        "DELETE FROM document_versions",
        "DELETE FROM chunks",
        "TRUNCATE documents",
        "TRUNCATE chunks",
    ],
)
@pytest.mark.asyncio
async def test_runtime_role_cannot_do_more_than_the_collections_api_needs(
    migrated: Config, app_url: SecretStr, statement: str
) -> None:
    assert await _runtime(app_url, statement) == INSUFFICIENT_PRIVILEGE


@pytest.mark.asyncio
async def test_runtime_role_can_rename_and_insert_collections(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    collection = _collection(migrator_url)

    def rename(name: str) -> str:
        # The collection ID is a UUID this test generated; the name is a literal.
        return (
            f"UPDATE collections SET name = {name}, updated_at = now() "  # noqa: S608
            f"WHERE id = '{collection}'"
        )

    assert await _runtime(app_url, rename("'ok'")) is None
    assert (
        await _runtime(
            app_url,
            "INSERT INTO collections (id, owner_kind, owner_id, name) "
            "VALUES (gen_random_uuid(), 'demo', gen_random_uuid(), 'n')",
        )
        is None
    )
    assert await _runtime(app_url, rename("''")) == CHECK_VIOLATION


# --- the collections API --------------------------------------------------------


async def _create(
    client: httpx.AsyncClient, headers: dict[str, str], name: str = "Notes"
) -> dict[str, Any]:
    created = await client.post(COLLECTIONS, headers=headers, json={"name": name})
    assert created.status_code == 201, created.text
    body: dict[str, Any] = created.json()
    return body


async def _demo(client: httpx.AsyncClient) -> dict[str, str]:
    created = await client.post(DEMO_SESSIONS)
    assert created.status_code == 201
    return {"Authorization": f"Demo {created.json()['token']}"}


def _demo_session_id(url: SecretStr) -> uuid.UUID:
    rows = _query(
        url, "SELECT id FROM aiel.demo_sessions ORDER BY created_at DESC LIMIT 1"
    )
    return uuid.UUID(str(rows[0][0]))


@pytest.mark.asyncio
async def test_a_private_user_creates_lists_reads_and_renames_collections(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _api(app_url) as client:
        alice = _bearer("auth0|alice")
        first = await client.post(
            COLLECTIONS, headers=alice, json={"name": "  Research  "}
        )
        second = await _create(client, alice, "Second")
        listed = await client.get(COLLECTIONS, headers=alice)
        one = await client.get(f"{COLLECTIONS}/{first.json()['id']}", headers=alice)
        renamed = await client.patch(
            f"{COLLECTIONS}/{first.json()['id']}",
            headers=alice,
            json={"name": " Renamed "},
        )
    assert first.status_code == 201
    assert first.headers["cache-control"] == "no-store"
    assert set(first.json()) == {"id", "name", "created_at", "updated_at"}
    assert first.json()["name"] == "Research"
    assert [i["id"] for i in listed.json()["items"]] == [
        second["id"],
        first.json()["id"],
    ]
    assert listed.json()["next_cursor"] is None
    assert one.json() == first.json()
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "Renamed"
    assert renamed.json()["created_at"] == first.json()["created_at"]
    assert renamed.json()["updated_at"] >= first.json()["updated_at"]
    assert _query(
        migrator_url,
        "SELECT name, owner_kind FROM aiel.collections WHERE id = :id",
        id=uuid.UUID(first.json()["id"]),
    ) == [("Renamed", "private")]


@pytest.mark.parametrize(
    "body",
    [
        {"name": ""},
        {"name": "   \t "},
        {"name": "x" * 101},
        {"name": "a\nb"},
        {"name": "a\x00b"},
        {"name": None},
        {"name": 5},
        {},
        {"name": "ok", "owner_id": str(uuid.uuid4())},
    ],
)
@pytest.mark.asyncio
async def test_invalid_names_are_rejected_without_echo_and_change_nothing(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr, body: dict[str, Any]
) -> None:
    async with _api(app_url) as client:
        alice = _bearer("auth0|alice")
        created = await _create(client, alice, "Kept")
        refused_create = await client.post(COLLECTIONS, headers=alice, json=body)
        refused_rename = await client.patch(
            f"{COLLECTIONS}/{created['id']}", headers=alice, json=body
        )
    for response in (refused_create, refused_rename):
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "invalid_request"
        assert "xxxx" not in response.text
    assert _query(migrator_url, "SELECT name FROM aiel.collections") == [("Kept",)]


@pytest.mark.asyncio
async def test_a_name_of_exactly_100_characters_is_accepted(
    migrated: Config, app_url: SecretStr
) -> None:
    async with _api(app_url) as client:
        accepted = await client.post(
            COLLECTIONS, headers=_bearer("auth0|alice"), json={"name": "é" * 100}
        )
    assert accepted.status_code == 201
    assert accepted.json()["name"] == "é" * 100


@pytest.mark.asyncio
async def test_two_owners_never_see_or_change_each_others_collections(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _api(app_url) as client:
        alice, bob = _bearer("auth0|alice"), _bearer("auth0|bob")
        mine = await _create(client, alice, "Alice")
        theirs = await _create(client, bob, "Bob")
        gone = await _create(client, alice, "Deleted")
        _execute(
            migrator_url,
            "UPDATE aiel.collections SET deleted_at = now() WHERE id = :id",
            id=uuid.UUID(gone["id"]),
        )
        before = _query(
            migrator_url,
            "SELECT id, name, updated_at, deleted_at FROM aiel.collections",
        )
        probes = []
        for target, headers in (
            (mine["id"], bob),
            (theirs["id"], alice),
            (str(uuid.uuid4()), alice),
            (gone["id"], alice),
        ):
            probes.append(await client.get(f"{COLLECTIONS}/{target}", headers=headers))
            probes.append(
                await client.patch(
                    f"{COLLECTIONS}/{target}", headers=headers, json={"name": "Taken"}
                )
            )
        listed = {
            "alice": await client.get(COLLECTIONS, headers=alice),
            "bob": await client.get(COLLECTIONS, headers=bob),
        }
    # One indistinguishable answer for foreign, unknown and deleted collections.
    for probe in probes:
        assert probe.status_code == 404
        assert probe.json() == NOT_FOUND
    assert [i["id"] for i in listed["alice"].json()["items"]] == [mine["id"]]
    assert [i["id"] for i in listed["bob"].json()["items"]] == [theirs["id"]]
    # The refused renames changed nothing (name and timestamp), deleted included.
    after = _query(
        migrator_url, "SELECT id, name, updated_at, deleted_at FROM aiel.collections"
    )
    assert sorted(after) == sorted(before)


@pytest.mark.asyncio
async def test_a_demo_visitor_reads_only_its_own_and_cannot_change_collections(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _api(app_url) as client:
        alice = _bearer("auth0|alice")
        private = await _create(client, alice, "Private")
        demo = await _demo(client)
        session_id = _demo_session_id(migrator_url)
        # Nothing is seeded, so a demo visitor lists nothing; a collection owned
        # by this demo session (inserted as the table owner) is readable by it.
        empty = await client.get(COLLECTIONS, headers=demo)
        owned = _collection(migrator_url, kind="demo", owner=session_id)
        mine = await client.get(f"{COLLECTIONS}/{owned}", headers=demo)
        other_owned = _collection(migrator_url, kind="demo", owner=uuid.uuid4())
        probes = [
            await client.get(f"{COLLECTIONS}/{private['id']}", headers=demo),
            await client.get(f"{COLLECTIONS}/{other_owned}", headers=demo),
            await client.get(f"{COLLECTIONS}/{owned}", headers=alice),
        ]
        created = await client.post(COLLECTIONS, headers=demo, json={"name": "No"})
        renamed = await client.patch(
            f"{COLLECTIONS}/{owned}", headers=demo, json={"name": "No"}
        )
    assert empty.status_code == 200
    assert empty.json() == {"items": [], "next_cursor": None}
    assert mine.status_code == 200
    assert mine.json()["id"] == str(owned)
    for probe in probes:
        assert probe.status_code == 404
        assert probe.json() == NOT_FOUND
    for refused in (created, renamed):
        assert refused.status_code == 403
        assert refused.json()["error"]["code"] == "demo_read_only"
    assert _query(
        migrator_url, "SELECT count(*) FROM aiel.collections WHERE name = 'No'"
    ) == [(0,)]


@pytest.mark.asyncio
async def test_deleted_collections_are_excluded_from_reads_and_updates(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _api(app_url) as client:
        alice = _bearer("auth0|alice")
        kept = await _create(client, alice, "Kept")
        gone = await _create(client, alice, "Gone")
        _execute(
            migrator_url,
            "UPDATE aiel.collections SET deleted_at = now() WHERE id = :id",
            id=uuid.UUID(gone["id"]),
        )
        listed = await client.get(COLLECTIONS, headers=alice)
        read = await client.get(f"{COLLECTIONS}/{gone['id']}", headers=alice)
        renamed = await client.patch(
            f"{COLLECTIONS}/{gone['id']}", headers=alice, json={"name": "Back"}
        )
    assert [i["id"] for i in listed.json()["items"]] == [kept["id"]]
    assert read.status_code == renamed.status_code == 404
    assert read.json() == renamed.json() == NOT_FOUND
    assert _query(
        migrator_url,
        "SELECT name FROM aiel.collections WHERE id = :id",
        id=uuid.UUID(gone["id"]),
    ) == [("Gone",)]


@pytest.mark.asyncio
async def test_listing_pages_are_stable_with_equal_timestamps(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _api(app_url) as client:
        alice = _bearer("auth0|alice")
        for n in range(5):
            await _create(client, alice, f"C{n}")
        _execute(
            migrator_url,
            "UPDATE aiel.collections SET created_at = '2026-12-24T00:00:00Z'",
        )
        expected = [
            str(row[0])
            for row in _query(
                migrator_url, "SELECT id FROM aiel.collections ORDER BY id DESC"
            )
        ]
        seen: list[str] = []
        cursor: str | None = None
        while True:
            params: dict[str, Any] = {"limit": 2}
            if cursor:
                params["cursor"] = cursor
            page = (await client.get(COLLECTIONS, headers=alice, params=params)).json()
            seen += [item["id"] for item in page["items"]]
            cursor = page["next_cursor"]
            if cursor is None:
                break
        too_many = await client.get(COLLECTIONS, headers=alice, params={"limit": 51})
        bad_cursor = await client.get(
            COLLECTIONS, headers=alice, params={"cursor": "not-a-cursor"}
        )
    assert seen == expected
    assert too_many.status_code == 422
    assert too_many.json()["error"]["fields"] == ["query.limit"]
    assert bad_cursor.status_code == 422
    assert bad_cursor.json()["error"]["code"] == "invalid_cursor"


@pytest.mark.asyncio
async def test_unauthenticated_and_unsupported_requests_are_refused(
    migrated: Config, app_url: SecretStr
) -> None:
    some = uuid.uuid4()
    async with _api(app_url) as client:
        anonymous = [
            await client.get(COLLECTIONS),
            await client.post(COLLECTIONS, json={"name": "x"}),
            await client.get(f"{COLLECTIONS}/{some}"),
            await client.patch(f"{COLLECTIONS}/{some}", json={"name": "x"}),
        ]
        deletion = await client.delete(
            f"{COLLECTIONS}/{some}", headers=_bearer("auth0|alice")
        )
        bad_id = await client.get(
            f"{COLLECTIONS}/not-a-uuid", headers=_bearer("auth0|alice")
        )
    for response in anonymous:
        assert response.status_code == 401
    # Deletion is deferred to Block 4.4 (transactional cleanup).
    assert deletion.status_code == 405
    assert bad_id.status_code == 422
    assert bad_id.json()["error"]["fields"] == ["path.collection_id"]


@pytest.mark.asyncio
async def test_other_paths_keep_their_own_validation_responses(
    migrated: Config, app_url: SecretStr
) -> None:
    """The chained validation handler leaves chat paths and others unchanged."""
    async with _api(app_url) as client:
        chat = await client.get(
            "/api/v1/conversations", headers=_bearer("auth0|alice"), params={"limit": 0}
        )
        other = await client.get(
            "/api/v1/auth/demo-sessions/current", headers={"Authorization": "Demo x"}
        )
    assert chat.status_code == 422
    assert chat.json()["error"]["code"] == "invalid_request"
    assert other.status_code in (401, 422)
