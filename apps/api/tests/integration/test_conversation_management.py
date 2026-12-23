"""Conversation rename and logical deletion (Workspace extension).

The real application and the real admission use case run as the runtime role
``aiel_app`` on the migrated disposable database. Deletion is a soft delete:
nothing is removed, and the records of runs, attempts, usage, reservations and
quotas stay byte for byte as they were. Concurrency of deletion and admission is
proved against PostgreSQL itself (the owner advisory lock), not with mocks.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator, Awaitable
from contextlib import asynccontextmanager
from typing import Any

import httpx
import pytest
from alembic.config import Config
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.config import Settings
from app.infrastructure.database import create_database
from app.infrastructure.database.migrations import create_migration_engine
from app.infrastructure.llm import Provider
from app.main_api import create_app
from app.modules.conversations import RunBinding
from app.modules.conversations.infrastructure.conversations import Owner
from app.modules.conversations.infrastructure.runs import lock_owner
from app.modules.conversations.runs import (
    ConversationDeletionRefusedError,
    RunAdmissionRefusedError,
    delete_conversation,
    owner_of,
)
from app.modules.identity import DemoPrincipal, PrivatePrincipal
from tests.integration.test_chat_runs import (
    Scripted,
    _admit_and_claim,
    _answer,
    _conversation,
    _demo,
    _harness,
    _make_stale,
    _reservations,
    _submission,
    _usage_sources,
)
from tests.support.identity import (
    AUTH_SETTINGS,
    KeySetServer,
    key_set,
    public_jwk,
    serving,
    sign,
    valid_claims,
)

CONVERSATIONS = "/api/v1/conversations"
DEMO_SESSIONS = "/api/v1/auth/demo-sessions"
KEY_SET = key_set(public_jwk("key-1"))
LUNA = "openai:gpt-6-luna"
INSUFFICIENT_PRIVILEGE = "42501"
CHECK_VIOLATION = "23514"
STRING_TOO_LONG = "22001"
NOT_FOUND = {
    "error": {
        "code": "conversation_not_found",
        "message": "The conversation does not exist.",
    }
}
# Every record the deletion must leave alone.
RETAINED_TABLES = (
    "chat_messages",
    "budget_reservation_scopes",
    "chat_runs",
    "chat_attempts",
    "budget_reservations",
    "budget_windows",
    "quota_counters",
    "llm_usage_records",
)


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


def _row(url: SecretStr, conversation: str | uuid.UUID) -> tuple[Any, ...]:
    (row,) = _query(
        url,
        "SELECT title, deleted_at FROM aiel.conversations WHERE id = :id",
        id=conversation,
    )
    return row


def _fingerprint(url: SecretStr) -> dict[str, tuple[int, str | None]]:
    """Row count and a digest of every row's content, per retained table."""
    result: dict[str, tuple[int, str | None]] = {}
    for table in RETAINED_TABLES:
        (row,) = _query(
            url,
            f"SELECT count(*), md5(string_agg(t::text, '|' ORDER BY t::text)) "  # noqa: S608
            f"FROM aiel.{table} t",
        )
        result[table] = (int(row[0]), row[1])
    return result


def _seed_run(
    url: SecretStr, conversation: uuid.UUID, *, status: str = "completed"
) -> uuid.UUID:
    run_id = uuid.uuid4()
    finished = status not in ("admitted", "streaming")
    _execute(
        url,
        "INSERT INTO aiel.chat_runs (id, conversation_id, client_request_id, "
        "request_fingerprint, selection_mode, requested_model_key, prompt_version, "
        "context_through_position, status, deadline_at, finished_at, terminal_code) "
        "VALUES (:id, :conversation, gen_random_uuid(), decode(repeat('ab', 32), "
        "'hex'), 'manual', 'openai:gpt-6-luna', 'chat.v1', 0, :status, "
        "now() + interval '10 minutes', CASE WHEN :finished THEN now() END, :code)",
        id=run_id,
        conversation=conversation,
        status=status,
        finished=finished,
        code="cancel_requested" if status == "cancelled" else None,
    )
    for position, (role, content) in enumerate((("user", "q"), ("assistant", "a"))):
        if status in ("admitted", "streaming") and role == "assistant":
            continue
        _execute(
            url,
            "INSERT INTO aiel.chat_messages (id, conversation_id, run_id, role, "
            "status, position, content) VALUES (gen_random_uuid(), :conversation, "
            ":run, :role, 'complete', :position, :content)",
            conversation=conversation,
            run=run_id,
            role=role,
            position=position + 1,
            content=content,
        )
    return run_id


async def _create(client: httpx.AsyncClient, headers: dict[str, str]) -> str:
    created = await client.post(CONVERSATIONS, headers=headers)
    assert created.status_code == 201
    return str(created.json()["id"])


# --- rename and delete over HTTP ---------------------------------------------------


@pytest.mark.asyncio
async def test_an_owner_renames_a_conversation_and_the_title_is_listed_and_read(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _api(app_url) as client:
        alice = _bearer("auth0|alice")
        conversation = await _create(client, alice)
        untitled = await client.get(f"{CONVERSATIONS}/{conversation}", headers=alice)
        renamed = await client.patch(
            f"{CONVERSATIONS}/{conversation}",
            headers=alice,
            json={"title": "  Plan for Q1  "},
        )
        listed = await client.get(CONVERSATIONS, headers=alice)
        detail = await client.get(f"{CONVERSATIONS}/{conversation}", headers=alice)
    assert untitled.json()["conversation"]["title"] is None
    assert renamed.status_code == 200
    assert renamed.headers["cache-control"] == "no-store"
    assert renamed.json()["id"] == conversation
    assert renamed.json()["title"] == "Plan for Q1"
    assert [i["title"] for i in listed.json()["items"]] == ["Plan for Q1"]
    assert detail.json()["conversation"]["title"] == "Plan for Q1"
    assert _row(migrator_url, conversation)[0] == "Plan for Q1"


@pytest.mark.parametrize(
    "body",
    [
        {"title": ""},
        {"title": "   \t "},
        {"title": "x" * 101},
        {"title": "a\nb"},
        {"title": "a\x00b"},
        {"title": None},
        {"title": 5},
        {},
        {"title": "ok", "owner_id": str(uuid.uuid4())},
    ],
)
@pytest.mark.asyncio
async def test_invalid_titles_are_rejected_without_echo_and_change_nothing(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr, body: dict[str, Any]
) -> None:
    async with _api(app_url) as client:
        alice = _bearer("auth0|alice")
        conversation = await _create(client, alice)
        await client.patch(
            f"{CONVERSATIONS}/{conversation}", headers=alice, json={"title": "Kept"}
        )
        rejected = await client.patch(
            f"{CONVERSATIONS}/{conversation}", headers=alice, json=body
        )
    assert rejected.status_code == 422
    assert rejected.json()["error"]["code"] == "invalid_request"
    assert "x" * 20 not in rejected.text
    assert _row(migrator_url, conversation)[0] == "Kept"


@pytest.mark.asyncio
async def test_a_title_of_exactly_100_characters_is_accepted(
    migrated: Config, app_url: SecretStr
) -> None:
    async with _api(app_url) as client:
        alice = _bearer("auth0|alice")
        conversation = await _create(client, alice)
        accepted = await client.patch(
            f"{CONVERSATIONS}/{conversation}", headers=alice, json={"title": "é" * 100}
        )
    assert accepted.status_code == 200
    assert accepted.json()["title"] == "é" * 100


@pytest.mark.asyncio
async def test_foreign_unknown_and_deleted_conversations_answer_one_404(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _api(app_url) as client:
        alice, bob = _bearer("auth0|alice"), _bearer("auth0|bob")
        demo = (await client.post(DEMO_SESSIONS)).json()["token"]
        demo_headers = {"Authorization": f"Demo {demo}"}
        mine = await _create(client, alice)
        gone = await _create(client, alice)
        await client.patch(
            f"{CONVERSATIONS}/{mine}", headers=alice, json={"title": "Mine"}
        )
        assert (
            await client.delete(f"{CONVERSATIONS}/{gone}", headers=alice)
        ).status_code == 204
        probes = []
        for target, headers in (
            (mine, bob),
            (mine, demo_headers),
            (str(uuid.uuid4()), alice),
            (gone, alice),
        ):
            probes.append(
                await client.patch(
                    f"{CONVERSATIONS}/{target}", headers=headers, json={"title": "X"}
                )
            )
            probes.append(
                await client.delete(f"{CONVERSATIONS}/{target}", headers=headers)
            )
    for probe in probes:
        assert probe.status_code == 404
        assert probe.json() == NOT_FOUND
    assert _row(migrator_url, mine) == ("Mine", None)
    assert _row(migrator_url, gone)[0] is None  # never renamed after deletion


@pytest.mark.asyncio
async def test_a_deleted_conversation_leaves_every_user_facing_operation(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _api(app_url) as client:
        alice = _bearer("auth0|alice")
        kept = await _create(client, alice)
        conversation = await _create(client, alice)
        run = _seed_run(migrator_url, uuid.UUID(conversation))
        before = await client.get(f"{CONVERSATIONS}/{conversation}", headers=alice)
        deleted = await client.delete(f"{CONVERSATIONS}/{conversation}", headers=alice)
        again = await client.delete(f"{CONVERSATIONS}/{conversation}", headers=alice)
        detail = await client.get(f"{CONVERSATIONS}/{conversation}", headers=alice)
        listed = await client.get(CONVERSATIONS, headers=alice)
        submitted = await client.post(
            f"{CONVERSATIONS}/{conversation}/runs",
            headers=alice,
            json={
                "client_request_id": str(uuid.uuid4()),
                "message": "hello",
                "selection": {"mode": "manual", "model_key": LUNA},
            },
        )
        run_status = await client.get(f"/api/v1/chat/runs/{run}", headers=alice)
        cancel = await client.post(f"/api/v1/chat/runs/{run}/cancel", headers=alice)
    assert before.status_code == 200
    assert deleted.status_code == 204
    assert deleted.content == b""
    assert deleted.headers["cache-control"] == "no-store"
    assert again.status_code == 404
    assert [i["id"] for i in listed.json()["items"]] == [kept]
    for response in (detail, submitted, run_status, cancel):
        assert response.status_code == 404
    assert detail.json() == NOT_FOUND
    assert submitted.json() == NOT_FOUND
    assert run_status.json()["error"]["code"] == "run_not_found"
    # Logical deletion: the row and its history stay.
    assert _row(migrator_url, conversation)[1] is not None
    (counts,) = _query(
        migrator_url,
        "SELECT (SELECT count(*) FROM aiel.chat_runs WHERE id = :run), "
        "(SELECT count(*) FROM aiel.chat_messages WHERE conversation_id = :c)",
        run=run,
        c=conversation,
    )
    assert tuple(counts) == (1, 2)


@pytest.mark.parametrize("status", ["admitted", "streaming"])
@pytest.mark.asyncio
async def test_an_active_run_prevents_deletion_and_changes_nothing(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr, status: str
) -> None:
    async with _api(app_url) as client:
        alice = _bearer("auth0|alice")
        conversation = await _create(client, alice)
        _seed_run(migrator_url, uuid.UUID(conversation), status=status)
        before = _fingerprint(migrator_url)
        refused = await client.delete(f"{CONVERSATIONS}/{conversation}", headers=alice)
        still = await client.get(f"{CONVERSATIONS}/{conversation}", headers=alice)
        renamed = await client.patch(
            f"{CONVERSATIONS}/{conversation}", headers=alice, json={"title": "Busy"}
        )
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "conversation_run_active"
    assert still.status_code == 200
    assert renamed.status_code == 200  # renaming is allowed during a run
    assert _row(migrator_url, conversation) == ("Busy", None)
    assert _fingerprint(migrator_url) == before


# --- retained records --------------------------------------------------------------


def _owner_of(principal: PrivatePrincipal | DemoPrincipal) -> Owner:
    return owner_of(principal)


async def _executed(
    h: Any, principal: DemoPrincipal, conversation: uuid.UUID
) -> uuid.UUID:
    """Admit a run and execute it to its committed finalization (scripted)."""
    admitted = await h.runs.admit(principal, conversation, _submission())
    binding = RunBinding(
        admitted.run_id, conversation, admitted.context_through_position + 2
    )
    async for _ in h.executor.execute(
        principal, admitted.attempt, admitted.request, binding=binding
    ):
        pass
    run: uuid.UUID = admitted.run_id
    return run


@pytest.mark.asyncio
async def test_deletion_leaves_every_retained_and_accounting_record_identical(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    principal = _demo()
    conversation = _conversation(migrator_url, principal)
    scripted = Scripted(Provider.OPENAI, _answer())
    async with _harness(app_url, adapters={Provider.OPENAI: scripted}) as h:
        run = await _executed(h, principal, conversation)
        # The normal path left finalized, nonempty records to protect.
        assert _run_status(migrator_url, run) == "completed"
        assert _usage_sources(migrator_url, run) != []
        reservations = _reservations(migrator_url, run)
        assert reservations != []
        assert all(str(state).startswith("settled") for state, _ in reservations)
        before = _fingerprint(migrator_url)
        for table in RETAINED_TABLES:
            assert before[table][0] >= 1, table
        await delete_conversation(
            h.database.session_factory, _owner_of(principal), conversation
        )
    assert _fingerprint(migrator_url) == before
    assert _row(migrator_url, conversation)[1] is not None


@pytest.mark.asyncio
async def test_refusing_a_stale_active_run_recovers_nothing_and_changes_nothing(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    principal = _demo()
    conversation = _conversation(migrator_url, principal)
    scripted = Scripted(Provider.OPENAI, _answer())
    async with _harness(app_url, adapters={Provider.OPENAI: scripted}) as h:
        admitted = await _admit_and_claim(h, principal, conversation, claim=True)
        _make_stale(migrator_url, admitted.run_id, heartbeat="5 minutes")
        before = _fingerprint(migrator_url)
        assert _run_status(migrator_url, admitted.run_id) in ("admitted", "streaming")
        with pytest.raises(ConversationDeletionRefusedError) as refused:
            await delete_conversation(
                h.database.session_factory, _owner_of(principal), conversation
            )
    assert refused.value.code == "conversation_run_active"
    # Not recovered (it is still active), nothing settled, nothing written.
    assert _run_status(migrator_url, admitted.run_id) in ("admitted", "streaming")
    assert _usage_sources(migrator_url, admitted.run_id) == []
    assert _fingerprint(migrator_url) == before
    assert _row(migrator_url, conversation)[1] is None
    assert scripted.calls == 0


def _run_status(url: SecretStr, run: uuid.UUID) -> str:
    return str(
        _query(url, "SELECT status FROM aiel.chat_runs WHERE id = :id", id=run)[0][0]
    )


# --- ordering of admission and deletion --------------------------------------------


def _lock_waiters(url: SecretStr) -> int:
    return int(
        _query(
            url,
            "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND NOT granted",
        )[0][0]
    )


async def _until_waiters(url: SecretStr, count: int) -> None:
    for _ in range(200):
        if _lock_waiters(url) == count:
            return
        await asyncio.sleep(0.05)
    raise AssertionError(f"expected {count} sessions waiting for the owner lock")


@pytest.mark.parametrize("first", ["admission", "deletion"])
@pytest.mark.asyncio
async def test_the_operation_that_reaches_the_owner_lock_first_decides(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr, first: str
) -> None:
    """Both operations are held at the owner lock in a known order, then released."""
    principal = _demo()
    owner = _owner_of(principal)
    conversation = _conversation(migrator_url, principal)
    scripted = Scripted(Provider.OPENAI, _answer())
    async with _harness(app_url, adapters={Provider.OPENAI: scripted}) as h:
        factory = h.database.session_factory

        def admit() -> Awaitable[Any]:
            return h.runs.admit(principal, conversation, _submission())

        def delete() -> Awaitable[Any]:
            return delete_conversation(factory, owner, conversation)

        before = _fingerprint(migrator_url)
        starts = (admit, delete) if first == "admission" else (delete, admit)
        async with factory() as holder, holder.begin():
            await lock_owner(holder, owner)
            early = asyncio.ensure_future(starts[0]())
            await _until_waiters(migrator_url, 1)
            late = asyncio.ensure_future(starts[1]())
            await _until_waiters(migrator_url, 2)
        results = await asyncio.gather(early, late, return_exceptions=True)

    deleted = _row(migrator_url, conversation)[1] is not None
    runs = _query(migrator_url, "SELECT count(*) FROM aiel.chat_runs")[0][0]
    if first == "admission":
        admitted, refused = results
        assert not isinstance(admitted, BaseException), admitted
        assert isinstance(refused, ConversationDeletionRefusedError)
        assert refused.code == "conversation_run_active"
        # The losing deletion changed nothing: a live conversation, one run.
        assert not deleted
        assert runs == 1
    else:
        removed, refused = results
        assert removed is None
        assert isinstance(refused, RunAdmissionRefusedError)
        assert refused.code == "conversation_not_found"
        # The losing admission wrote nothing: no run, message, attempt, quota
        # or reservation.
        assert deleted
        assert _fingerprint(migrator_url) == before
        assert runs == 0


# --- least privilege ---------------------------------------------------------------


async def _runtime(app_url: SecretStr, sql: str) -> str | None:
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


@pytest.mark.asyncio
async def test_runtime_role_updates_only_title_and_deleted_at_within_the_constraint(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    conversation = _conversation(migrator_url, _demo())

    def update(assignment: str) -> str:
        # Synthetic literals only; the ID is a UUID made by this test.
        return f"UPDATE conversations SET {assignment} WHERE id = '{conversation}'"  # noqa: S608

    assert await _runtime(app_url, update("title = 'ok'")) is None
    assert await _runtime(app_url, update("title = NULL")) is None
    assert await _runtime(app_url, update("title = ''")) == CHECK_VIOLATION
    # The column type (varchar(100)) refuses the 101st character first.
    assert (
        await _runtime(app_url, update("title = repeat('x', 101)")) == STRING_TOO_LONG
    )
    for statement in (
        "UPDATE conversations SET owner_id = gen_random_uuid()",
        "UPDATE conversations SET owner_kind = 'demo'",
        "UPDATE conversations SET created_at = now()",
        "UPDATE conversations SET id = gen_random_uuid()",
        "DELETE FROM conversations",
        "TRUNCATE conversations",
        "UPDATE chat_messages SET content = 'x'",
        "UPDATE chat_runs SET conversation_id = gen_random_uuid()",
    ):
        assert await _runtime(app_url, statement) == INSUFFICIENT_PRIVILEGE, statement
    assert await _runtime(app_url, update("deleted_at = now()")) is None
    assert _row(migrator_url, conversation)[1] is not None
