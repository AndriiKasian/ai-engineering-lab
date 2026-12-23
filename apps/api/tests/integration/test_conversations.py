"""Conversations, runs and messages: schema, privileges and the conversation API.

Block 3.8, Task 3.8.1. The real application (``create_app``) runs with its
lifespan as the runtime role ``aiel_app`` on the migrated database of the
disposable instance. Runs and messages are not created by the API yet (Task
3.8.2), so tests that need them insert synthetic rows as the table owner.
"""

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
INSUFFICIENT_PRIVILEGE = "42501"
CHECK_VIOLATION = "23514"
UNIQUE_VIOLATION = "23505"
FOREIGN_KEY_VIOLATION = "23503"
ECHO_PROBE = "echo-probe-value"  # a submitted value that must never be echoed
TABLES = ("chat_messages", "chat_runs", "conversations")


def _bearer(subject: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {sign(valid_claims(sub=subject))}"}


@asynccontextmanager
async def _api(
    database_url: SecretStr, **settings: Any
) -> AsyncIterator[httpx.AsyncClient]:
    configured = Settings(
        environment="test", database_url=database_url, **AUTH_SETTINGS, **settings
    )
    server = KeySetServer(serving(KEY_SET))
    application = create_app(configured, key_set_transport=server.transport())
    async with application.router.lifespan_context(application):
        transport = httpx.ASGITransport(app=application, raise_app_exceptions=False)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            yield client


async def _demo(client: httpx.AsyncClient) -> dict[str, str]:
    created = await client.post(DEMO_SESSIONS)
    assert created.status_code == 201
    return {"Authorization": f"Demo {created.json()['token']}"}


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


def _seed_run(
    url: SecretStr,
    conversation_id: uuid.UUID,
    *,
    status: str = "completed",
    messages: tuple[str, ...] = ("question", "answer"),
    first_position: int = 1,
) -> uuid.UUID:
    """A synthetic run with its messages, inserted as the table owner."""
    run_id = uuid.uuid4()
    finished = status not in ("admitted", "streaming")
    _execute(
        url,
        "INSERT INTO aiel.chat_runs (id, conversation_id, client_request_id, "
        "request_fingerprint, selection_mode, requested_model_key, prompt_version, "
        "context_through_position, status, deadline_at, finished_at, terminal_code) "
        "VALUES (:id, :conversation, gen_random_uuid(), decode(repeat('ab', 32), "
        "'hex'), 'manual', 'openai:gpt-6-luna', 'chat.v1', 0, :status, "
        "now() + interval '1 minute', CASE WHEN :finished THEN now() END, :code)",
        id=run_id,
        conversation=conversation_id,
        status=status,
        finished=finished,
        code="cancel_requested" if status in ("cancelled", "failed") else None,
    )
    for offset, (role, content) in enumerate(
        zip(("user", "assistant"), messages, strict=False)
    ):
        _execute(
            url,
            "INSERT INTO aiel.chat_messages (id, conversation_id, run_id, role, "
            "status, position, content) VALUES (gen_random_uuid(), :conversation, "
            ":run, :role, 'complete', :position, :content)",
            conversation=conversation_id,
            run=run_id,
            role=role,
            position=first_position + offset,
            content=content,
        )
    return run_id


# --- schema and privileges --------------------------------------------------------


def test_tables_owner_privileges_and_no_drift(
    migrated: Config, migrator_url: SecretStr
) -> None:
    owners = _query(
        migrator_url,
        "SELECT tablename, tableowner FROM pg_tables WHERE schemaname = 'aiel' "
        "AND tablename = ANY(:tables) ORDER BY 1",
        tables=list(TABLES),
    )
    table_grants = _query(
        migrator_url,
        "SELECT table_name, string_agg(privilege_type, ',' ORDER BY privilege_type) "
        "FROM information_schema.role_table_grants WHERE grantee = 'aiel_app' "
        "AND table_schema = 'aiel' AND table_name = ANY(:tables) "
        "GROUP BY table_name ORDER BY 1",
        tables=list(TABLES),
    )
    column_grants = _query(
        migrator_url,
        "SELECT table_name, privilege_type, string_agg(column_name, ',' "
        "ORDER BY column_name) FROM information_schema.column_privileges "
        "WHERE grantee = 'aiel_app' AND table_schema = 'aiel' "
        "AND table_name = ANY(:tables) AND privilege_type IN ('INSERT', 'UPDATE') "
        "GROUP BY table_name, privilege_type ORDER BY 1, 2",
        tables=list(TABLES),
    )
    assert owners == [(table, "aiel_migrator") for table in sorted(TABLES)]
    assert table_grants == [(table, "SELECT") for table in sorted(TABLES)]
    assert column_grants == [
        (
            "chat_messages",
            "INSERT",
            "content,conversation_id,id,position,role,run_id,status",
        ),
        (
            "chat_runs",
            "INSERT",
            "client_request_id,context_through_position,conversation_id,"
            "deadline_at,id,prompt_version,request_fingerprint,requested_model_key,"
            "requested_policy,selection_mode",
        ),
        (
            "chat_runs",
            "UPDATE",
            "cancel_requested_at,finished_at,heartbeat_at,status,terminal_code",
        ),
        ("conversations", "INSERT", "id,owner_id,owner_kind"),
        ("conversations", "UPDATE", "deleted_at,title"),
    ]
    command.check(migrated)


@pytest.mark.parametrize(
    "statement",
    [
        # Server-set timestamps and the initial status cannot be supplied.
        "INSERT INTO conversations (id, owner_kind, owner_id, created_at) VALUES "
        "(gen_random_uuid(), 'demo', gen_random_uuid(), now() - interval '1 day')",
        "INSERT INTO chat_runs (id, conversation_id, client_request_id, "
        "request_fingerprint, selection_mode, requested_model_key, prompt_version, "
        "context_through_position, deadline_at, status) VALUES (gen_random_uuid(), "
        "gen_random_uuid(), gen_random_uuid(), '\\x00', 'manual', 'm', 'v', 0, "
        "now(), 'completed')",
        # Messages, conversations and run attribution cannot be rewritten.
        "UPDATE chat_messages SET content = 'x'",
        "UPDATE conversations SET owner_id = gen_random_uuid()",
        "UPDATE conversations SET owner_kind = 'demo'",
        "UPDATE conversations SET created_at = now()",
        "UPDATE chat_runs SET conversation_id = gen_random_uuid()",
        "UPDATE chat_runs SET selection_mode = 'manual'",
        "DELETE FROM chat_messages",
        "DELETE FROM chat_runs",
        "DELETE FROM conversations",
        "TRUNCATE conversations CASCADE",
    ],
)
@pytest.mark.asyncio
async def test_runtime_role_cannot_rewrite_or_remove_conversation_data(
    migrated: Config, app_url: SecretStr, statement: str
) -> None:
    assert await _runtime(app_url, statement) == INSUFFICIENT_PRIVILEGE


def test_relationships_and_run_states_are_enforced(
    migrated: Config, migrator_url: SecretStr
) -> None:
    owner = uuid.uuid4()
    first, second = uuid.uuid4(), uuid.uuid4()
    for conversation in (first, second):
        _execute(
            migrator_url,
            "INSERT INTO aiel.conversations (id, owner_kind, owner_id) "
            "VALUES (:id, 'demo', :owner)",
            id=conversation,
            owner=owner,
        )
    run = _seed_run(migrator_url, first, status="streaming", messages=("q",))
    failures: list[str | None] = []

    def attempt(sql: str, **parameters: object) -> None:
        try:
            _execute(migrator_url, sql, **parameters)
            failures.append(None)
        except DBAPIError as error:
            failures.append(getattr(error.orig, "sqlstate", None))

    # A message in another conversation than its run's.
    attempt(
        "INSERT INTO aiel.chat_messages (id, conversation_id, run_id, role, status, "
        "position, content) VALUES (gen_random_uuid(), :conversation, :run, "
        "'assistant', 'complete', 2, 'a')",
        conversation=second,
        run=run,
    )
    # A second active run in the same conversation.
    attempt(
        "INSERT INTO aiel.chat_runs (id, conversation_id, client_request_id, "
        "request_fingerprint, selection_mode, requested_model_key, prompt_version, "
        "context_through_position, deadline_at) VALUES (gen_random_uuid(), "
        ":conversation, gen_random_uuid(), decode(repeat('ab', 32), 'hex'), "
        "'manual', 'm', 'v', 0, now() + interval '1 minute')",
        conversation=first,
    )
    # A second user message for the run, and a duplicate position.
    attempt(
        "INSERT INTO aiel.chat_messages (id, conversation_id, run_id, role, status, "
        "position, content) VALUES (gen_random_uuid(), :conversation, :run, "
        "'user', 'complete', 2, 'q2')",
        conversation=first,
        run=run,
    )
    attempt(
        "INSERT INTO aiel.chat_messages (id, conversation_id, run_id, role, status, "
        "position, content) VALUES (gen_random_uuid(), :conversation, :run, "
        "'assistant', 'complete', 1, 'a')",
        conversation=first,
        run=run,
    )
    # Terminal states: cancelled needs a cancel code; completed has no code.
    attempt(
        "UPDATE aiel.chat_runs SET status = 'cancelled', finished_at = now(), "
        "terminal_code = 'provider_error' WHERE id = :run",
        run=run,
    )
    attempt("UPDATE aiel.chat_runs SET status = 'completed' WHERE id = :run", run=run)
    # An incomplete user message; a manual selection naming a policy.
    attempt(
        "INSERT INTO aiel.chat_messages (id, conversation_id, run_id, role, status, "
        "position, content) VALUES (gen_random_uuid(), :conversation, :run, "
        "'user', 'incomplete', 3, 'q')",
        conversation=first,
        run=run,
    )
    attempt(
        "UPDATE aiel.chat_runs SET requested_policy = 'rule.cost_first' "
        "WHERE id = :run",
        run=run,
    )
    assert failures == [
        FOREIGN_KEY_VIOLATION,
        UNIQUE_VIOLATION,
        UNIQUE_VIOLATION,
        UNIQUE_VIOLATION,
        CHECK_VIOLATION,
        CHECK_VIOLATION,
        CHECK_VIOLATION,
        CHECK_VIOLATION,
    ]


# --- the conversation API -----------------------------------------------------------


@pytest.mark.asyncio
async def test_private_and_demo_callers_create_and_list_their_own_conversations(
    migrated: Config, app_url: SecretStr
) -> None:
    async with _api(app_url) as client:
        alice, bob = _bearer("auth0|alice"), _bearer("auth0|bob")
        demo = await _demo(client)
        created = {
            "alice": [
                await client.post(CONVERSATIONS, headers=alice) for _ in range(2)
            ],
            "bob": [await client.post(CONVERSATIONS, headers=bob)],
            "demo": [await client.post(CONVERSATIONS, headers=demo)],
        }
        listed = {
            name: await client.get(CONVERSATIONS, headers=headers)
            for name, headers in (("alice", alice), ("bob", bob), ("demo", demo))
        }
    for responses in created.values():
        for response in responses:
            assert response.status_code == 201
            assert response.headers["cache-control"] == "no-store"
    ids = {
        name: [r.json()["id"] for r in responses] for name, responses in created.items()
    }
    assert [item["id"] for item in listed["alice"].json()["items"]] == list(
        reversed(ids["alice"])
    )
    assert [item["id"] for item in listed["bob"].json()["items"]] == ids["bob"]
    assert [item["id"] for item in listed["demo"].json()["items"]] == ids["demo"]


@pytest.mark.asyncio
async def test_other_owners_conversations_are_not_found(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _api(app_url) as client:
        alice, bob = _bearer("auth0|alice"), _bearer("auth0|bob")
        demo = await _demo(client)
        other_demo = await _demo(client)
        alice_conversation = (await client.post(CONVERSATIONS, headers=alice)).json()
        demo_conversation = (await client.post(CONVERSATIONS, headers=demo)).json()
        _seed_run(migrator_url, uuid.UUID(alice_conversation["id"]))
        probes = (
            [
                await client.get(
                    f"{CONVERSATIONS}/{alice_conversation['id']}", headers=h
                )
                for h in (bob, demo)
            ]
            + [
                await client.get(
                    f"{CONVERSATIONS}/{demo_conversation['id']}", headers=h
                )
                for h in (alice, other_demo)
            ]
            + [await client.get(f"{CONVERSATIONS}/{uuid.uuid4()}", headers=alice)]
        )
        own = await client.get(
            f"{CONVERSATIONS}/{alice_conversation['id']}", headers=alice
        )
    for probe in probes:
        assert probe.status_code == 404
        assert probe.json() == {
            "error": {
                "code": "conversation_not_found",
                "message": "The conversation does not exist.",
            }
        }
        assert "question" not in probe.text
    assert own.status_code == 200
    assert [m["content"] for m in own.json()["messages"]] == ["question", "answer"]


@pytest.mark.asyncio
async def test_conversation_list_pages_are_stable_with_equal_timestamps(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _api(app_url) as client:
        alice = _bearer("auth0|alice")
        for _ in range(5):
            assert (await client.post(CONVERSATIONS, headers=alice)).status_code == 201
        # Equal creation times: the ID breaks the tie deterministically.
        _execute(
            migrator_url,
            "UPDATE aiel.conversations SET created_at = '2026-12-18T00:00:00Z'",
        )
        expected = [
            row[0]
            for row in _query(
                migrator_url, "SELECT id::text FROM aiel.conversations ORDER BY id DESC"
            )
        ]
        seen: list[str] = []
        cursor: str | None = None
        while True:
            params: dict[str, Any] = {"limit": 2}
            if cursor:
                params["cursor"] = cursor
            page = (
                await client.get(CONVERSATIONS, headers=alice, params=params)
            ).json()
            seen += [item["id"] for item in page["items"]]
            cursor = page["next_cursor"]
            if cursor is None:
                break
    assert seen == expected


@pytest.mark.asyncio
async def test_conversation_detail_pages_messages_and_bounds_run_summaries(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _api(app_url) as client:
        alice = _bearer("auth0|alice")
        conversation = (await client.post(CONVERSATIONS, headers=alice)).json()["id"]
        runs = [
            _seed_run(
                migrator_url,
                uuid.UUID(conversation),
                messages=(f"q{n}", f"a{n}"),
                first_position=2 * n + 1,
            )
            for n in range(3)
        ]
        path = f"{CONVERSATIONS}/{conversation}"
        latest = (await client.get(path, headers=alice, params={"limit": 3})).json()
        older = (
            await client.get(
                path,
                headers=alice,
                params={"limit": 3, "before": latest["next_before"]},
            )
        ).json()
        rejected = await client.get(path, headers=alice, params={"limit": 101})
    assert [m["position"] for m in latest["messages"]] == [4, 5, 6]
    assert [r["id"] for r in latest["runs"]] == [str(runs[1]), str(runs[2])]
    assert latest["next_before"] == 4
    assert [m["position"] for m in older["messages"]] == [1, 2, 3]
    assert older["next_before"] is None
    assert rejected.status_code == 422
    assert rejected.json()["error"]["fields"] == ["query.limit"]


@pytest.mark.asyncio
async def test_errors_never_echo_submitted_values(
    migrated: Config, app_url: SecretStr
) -> None:
    async with _api(app_url) as client:
        alice = _bearer("auth0|alice")
        bad_limit = await client.get(
            CONVERSATIONS, headers=alice, params={"limit": ECHO_PROBE}
        )
        bad_cursor = await client.get(
            CONVERSATIONS, headers=alice, params={"cursor": ECHO_PROBE}
        )
        bad_id = await client.get(f"{CONVERSATIONS}/{ECHO_PROBE}", headers=alice)
    assert bad_limit.status_code == bad_cursor.status_code == bad_id.status_code == 422
    assert bad_limit.json()["error"]["fields"] == ["query.limit"]
    assert bad_cursor.json()["error"]["code"] == "invalid_cursor"
    assert bad_id.json()["error"]["fields"] == ["path.conversation_id"]
    for response in (bad_limit, bad_cursor, bad_id):
        assert ECHO_PROBE not in response.text


@pytest.mark.asyncio
async def test_chat_request_bodies_are_bounded_by_the_application(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    """Task 3.8.2 (C5): the composed application refuses a declared chat body
    over the limit before routing or authentication and writes nothing. The
    chunked case needs a route that reads its body (unit tests; Task 3.8.3)."""
    async with _api(app_url, chat_max_request_bytes=1024) as client:
        alice = _bearer("auth0|alice")
        declared = await client.post(
            CONVERSATIONS, headers=alice, content=ECHO_PROBE.encode() * 200
        )
        within = await client.post(CONVERSATIONS, headers=alice, content=b"{}")
    assert declared.status_code == 413
    assert declared.json()["error"]["code"] == "request_too_large"
    assert ECHO_PROBE not in declared.text
    assert within.status_code == 201
    assert _query(migrator_url, "SELECT count(*) FROM aiel.conversations") == [(1,)]


@pytest.mark.parametrize(
    ("headers", "challenge"),
    [
        ({}, "Bearer, Demo"),
        ({"Authorization": "Token abc"}, "Bearer, Demo"),
        ({"Authorization": "Bearer not-a-jwt"}, 'Bearer error="invalid_token"'),
        ({"Authorization": "Demo not-a-token"}, 'Demo error="invalid_request"'),
    ],
)
@pytest.mark.asyncio
async def test_missing_malformed_or_ambiguous_credentials_are_rejected(
    migrated: Config,
    app_url: SecretStr,
    migrator_url: SecretStr,
    headers: dict[str, str],
    challenge: str,
) -> None:
    async with _api(app_url) as client:
        response = await client.post(CONVERSATIONS, headers=headers)
        # Two Authorization headers (a bearer token and a demo session).
        both = await client.post(
            CONVERSATIONS,
            headers=[
                ("Authorization", _bearer("auth0|alice")["Authorization"]),
                ("Authorization", (await _demo(client))["Authorization"]),
            ],
        )
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == challenge
    assert both.status_code == 401
    assert _query(migrator_url, "SELECT count(*) FROM aiel.conversations") == [(0,)]


@pytest.mark.asyncio
async def test_conversation_creation_is_rate_limited_per_principal(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with _api(
        app_url,
        chat_demo_conversations_per_session=2,
        chat_private_conversations_per_hour=1,
    ) as client:
        demo = await _demo(client)
        alice = _bearer("auth0|alice")
        demo_results = [
            (await client.post(CONVERSATIONS, headers=demo)).status_code
            for _ in range(2)
        ]
        demo_refused = await client.post(CONVERSATIONS, headers=demo)
        assert (await client.post(CONVERSATIONS, headers=alice)).status_code == 201
        private_refused = await client.post(CONVERSATIONS, headers=alice)
        other_user = await client.post(CONVERSATIONS, headers=_bearer("auth0|bob"))
    assert demo_results == [201, 201]
    for refused in (demo_refused, private_refused):
        assert refused.status_code == 429
        assert refused.json()["error"]["code"] == "quota_exceeded"
        assert int(refused.headers["retry-after"]) >= 1
        assert refused.json()["error"]["retry_after"] == int(
            refused.headers["retry-after"]
        )
    assert other_user.status_code == 201
    assert _query(migrator_url, "SELECT count(*) FROM aiel.conversations") == [(4,)]
    audit = _query(
        migrator_url,
        "SELECT count(*) FROM aiel.security_audit_events "
        "WHERE event_type = 'quota.exceeded'",
    )
    assert audit == [(2,)]
