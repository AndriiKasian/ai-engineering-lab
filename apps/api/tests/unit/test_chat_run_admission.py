"""Run submission contract, body limit, fingerprint and context (Task 3.8.2).

The database guarantees (locks, idempotency under concurrency, atomic rollback)
are tested on PostgreSQL in ``tests/integration/test_chat_runs.py``.
"""

import json
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from fastapi import FastAPI, Request
from pydantic import ValidationError

from app.infrastructure.llm.router import (
    AutomaticSelection,
    ManualSelection,
    RoutingPolicy,
)
from app.modules.conversations.api import (
    RunCreateRequest,
    install_chat_error_handlers,
    install_chat_request_limits,
    refusal_error,
)
from app.modules.conversations.infrastructure.conversations import Owner
from app.modules.conversations.prompts import CHAT_PROMPT_VERSION, CHAT_SYSTEM_PROMPT
from app.modules.conversations.runs import (
    ChatRunAdmission,
    RunAdmissionRefusedError,
    RunLimits,
    RunSubmission,
    assemble_request,
    request_fingerprint,
)
from app.modules.identity import PrivatePrincipal

LUNA = "openai:gpt-6-luna"
REQUEST_ID = "6f1c1f0e-8a52-4a0b-9d0c-3f8f5b6c2a11"
MARKER = "SYNTHETIC-VALUE-5d1e"


def _body(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "client_request_id": REQUEST_ID,
        "message": "hello",
        "selection": {"mode": "manual", "model_key": LUNA},
    }
    body.update(overrides)
    return body


# --- request contract (R9) ----------------------------------------------------------


def test_a_valid_request_becomes_a_submission() -> None:
    manual = RunCreateRequest.model_validate(_body()).to_submission()
    automatic = RunCreateRequest.model_validate(
        _body(selection={"mode": "automatic", "policy": "budget.aware"})
    ).to_submission()
    assert manual == RunSubmission(
        uuid.UUID(REQUEST_ID), "hello", ManualSelection(LUNA)
    )
    assert automatic.selection == AutomaticSelection(RoutingPolicy.BUDGET_AWARE)


@pytest.mark.parametrize(
    "body",
    [
        # Server data is never accepted, at any level.
        _body(routing_decision={"model_key": LUNA}),
        _body(estimated_worst_case_micro_usd=1),
        _body(owner_id=str(uuid.uuid4())),
        _body(prompt_version="v0"),
        _body(context_through_position=0),
        _body(selection={"mode": "manual", "model_key": LUNA, "reason": "x"}),
        _body(
            selection={
                "mode": "automatic",
                "policy": "rule.balanced",
                "model_key": LUNA,
            }
        ),
        _body(selection={"mode": "manual", "model_key": LUNA, "budget_snapshot": 1}),
        # Shapes and values.
        _body(selection={"mode": "automatic", "policy": "rule.cheapest"}),
        _body(selection={"mode": "router"}),
        _body(selection={"mode": "manual"}),
        _body(selection={"model_key": LUNA}),
        _body(message=""),
        _body(message=None),
        _body(client_request_id="not-a-uuid"),
        {"message": "hello", "selection": {"mode": "manual", "model_key": LUNA}},
    ],
)
def test_unknown_fields_and_invalid_shapes_are_refused(body: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        RunCreateRequest.model_validate(body)


# --- request body limit -----------------------------------------------------------


def _limited_app(max_bytes: int = 1024) -> tuple[FastAPI, list[int]]:
    application = FastAPI()
    install_chat_error_handlers(application)
    install_chat_request_limits(application, max_bytes=max_bytes)
    parsed: list[int] = []

    @application.post("/api/v1/conversations/{conversation_id}/probe")
    async def chat_probe(body: RunCreateRequest) -> dict[str, str]:
        parsed.append(1)
        return {"ok": "yes"}

    @application.post("/api/v1/other")
    async def other(request: Request) -> dict[str, int]:
        return {"size": len(await request.body())}

    return application, parsed


async def _post(
    application: FastAPI, path: str, content: Any, headers: dict[str, str] | None = None
) -> httpx.Response:
    transport = httpx.ASGITransport(app=application)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.post(
            path,
            content=content,
            headers={"content-type": "application/json", **(headers or {})},
        )


async def _chunks(*parts: bytes) -> AsyncIterator[bytes]:
    for part in parts:
        yield part


CHAT_PROBE = f"/api/v1/conversations/{uuid.uuid4()}/probe"


@pytest.mark.asyncio
async def test_a_body_within_the_limit_is_parsed() -> None:
    application, parsed = _limited_app()
    response = await _post(application, CHAT_PROBE, json.dumps(_body()).encode())
    assert response.status_code == 200
    assert parsed == [1]


@pytest.mark.parametrize(
    "headers",
    [{"content-length": "1025"}, {"content-length": "abc"}, {"content-length": "-1"}],
)
@pytest.mark.asyncio
async def test_a_declared_length_over_the_limit_is_refused_before_reading(
    headers: dict[str, str],
) -> None:
    application, parsed = _limited_app()
    response = await _post(application, CHAT_PROBE, b"x" * 1025, headers)
    assert response.status_code == 413
    assert response.json() == {
        "error": {
            "code": "request_too_large",
            "message": "The request body is too large.",
        }
    }
    assert response.headers["cache-control"] == "no-store"
    assert parsed == []


@pytest.mark.asyncio
async def test_a_chunked_body_is_cut_off_when_it_passes_the_limit() -> None:
    application, parsed = _limited_app()
    padding = json.dumps(_body(message="x" * 600)).encode()
    response = await _post(
        application, CHAT_PROBE, _chunks(padding[:600], padding[600:], b" " * 500)
    )
    assert "content-length" not in response.request.headers
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "request_too_large"
    assert MARKER not in response.text
    assert parsed == []


@pytest.mark.asyncio
async def test_a_chunked_body_within_the_limit_is_parsed() -> None:
    application, parsed = _limited_app()
    body = json.dumps(_body()).encode()
    response = await _post(application, CHAT_PROBE, _chunks(body[:10], body[10:]))
    assert response.status_code == 200
    assert parsed == [1]


@pytest.mark.asyncio
async def test_other_paths_are_not_limited() -> None:
    application, _ = _limited_app()
    response = await _post(application, "/api/v1/other", b"x" * 4096)
    assert response.json() == {"size": 4096}


# --- fingerprint and context ----------------------------------------------------------


def test_the_fingerprint_covers_the_payload_and_principal_but_not_the_key() -> None:
    owner = Owner(kind="private", id=uuid.uuid4())
    conversation = uuid.uuid4()
    base = RunSubmission(uuid.uuid4(), "hello", ManualSelection(LUNA))
    fingerprint = request_fingerprint(owner, conversation, base)
    assert len(fingerprint) == 32
    same = RunSubmission(uuid.uuid4(), "hello", ManualSelection(LUNA))
    assert request_fingerprint(owner, conversation, same) == fingerprint
    variants = [
        request_fingerprint(
            owner,
            conversation,
            RunSubmission(base.client_request_id, "hello ", base.selection),
        ),
        request_fingerprint(
            owner,
            conversation,
            RunSubmission(
                base.client_request_id,
                "hello",
                ManualSelection("anthropic:claude-haiku-5-5"),
            ),
        ),
        request_fingerprint(
            owner,
            conversation,
            RunSubmission(
                base.client_request_id,
                "hello",
                AutomaticSelection(RoutingPolicy.COST_FIRST),
            ),
        ),
        request_fingerprint(owner, uuid.uuid4(), base),
        request_fingerprint(Owner(kind="demo", id=owner.id), conversation, base),
        request_fingerprint(Owner(kind="private", id=uuid.uuid4()), conversation, base),
    ]
    assert len({fingerprint, *variants}) == 7


def test_the_assembled_request_is_prompt_history_then_message() -> None:
    request = assemble_request([("q1", "a1"), ("q2", "a2")], "new")
    assert request.instructions == CHAT_SYSTEM_PROMPT
    assert [(m.role, m.content) for m in request.messages] == [
        ("user", "q1"),
        ("assistant", "a1"),
        ("user", "q2"),
        ("assistant", "a2"),
        ("user", "new"),
    ]
    assert CHAT_PROMPT_VERSION == "chat.llm_only.v1"


@pytest.mark.asyncio
async def test_an_oversized_message_is_refused_before_any_database_access() -> None:
    def no_database() -> Any:
        raise AssertionError("the database must not be used")

    admission = ChatRunAdmission(
        no_database,  # type: ignore[arg-type]
        object(),  # type: ignore[arg-type]
        object(),  # type: ignore[arg-type]
        RunLimits(16, 2, 2, 1),
    )
    principal = PrivatePrincipal(user_id=uuid.uuid4())
    with pytest.raises(RunAdmissionRefusedError) as refused:
        await admission.admit(
            principal,
            uuid.uuid4(),
            RunSubmission(uuid.uuid4(), "é" * 9, ManualSelection(LUNA)),
        )
    assert refused.value.code == "message_too_large"


# --- refusal mapping ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("code", "status"),
    [
        ("conversation_not_found", 404),
        ("message_too_large", 413),
        ("run_exists", 409),
        ("run_in_progress", 409),
        ("run_limit_reached", 409),
        ("conversation_changed", 409),
        ("idempotency_key_reused", 422),
        ("model_not_allowed", 422),
        ("routing_decision_stale", 422),
        ("quota_exceeded", 429),
        ("budget_exceeded", 429),
        ("provider_not_configured", 503),
    ],
)
def test_refusals_map_to_the_approved_statuses(code: str, status: int) -> None:
    run_id = uuid.uuid4() if code == "run_exists" else None
    error = refusal_error(RunAdmissionRefusedError(code, run_id=run_id, retry_after=3))
    assert (error.status_code, error.error.code) == (status, code)
    assert error.error.run_id == run_id
    assert error.error.retry_after == 3
