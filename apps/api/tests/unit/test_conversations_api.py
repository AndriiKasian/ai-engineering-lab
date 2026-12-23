"""Chat API helpers (Block 3.8, Task 3.8.1): cursors, envelope and handlers."""

import json
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
from starlette.requests import Request

from app.modules.conversations.api import (
    ChatApiError,
    ConversationRename,
    _decode_cursor,
    _encode_cursor,
    chat_api_error_handler,
    chat_validation_error_handler,
    conversation_quota_policies,
    is_chat_path,
)

MARKER = "SYNTHETIC-VALUE-71c2"


def _request(path: str) -> Request:
    return Request({"type": "http", "method": "GET", "path": path, "headers": []})


def test_cursor_round_trips_and_is_opaque() -> None:
    created = datetime(2026, 12, 18, 1, 2, 3, 456789, tzinfo=UTC)
    conversation = uuid.uuid4()
    cursor = _encode_cursor(created, conversation)
    assert str(conversation) not in cursor
    assert _decode_cursor(cursor) == (created, conversation)


@pytest.mark.parametrize(
    "cursor",
    [
        MARKER,
        "!!!",
        _encode_cursor(datetime(2026, 1, 1, tzinfo=UTC), uuid.uuid4())[:-4],
        "MjAyNi0xMi0xOFQwMDowMDowMHx4",  # naive time, invalid UUID
    ],
)
def test_invalid_cursors_are_refused_without_echoing_them(cursor: str) -> None:
    with pytest.raises(ChatApiError) as raised:
        _decode_cursor(cursor)
    assert raised.value.status_code == 422
    assert raised.value.error.code == "invalid_cursor"
    assert cursor not in raised.value.error.model_dump_json()


@pytest.mark.asyncio
async def test_error_envelope_omits_absent_fields_and_sets_retry_after() -> None:
    plain = await chat_api_error_handler(
        _request("/api/v1/conversations"), ChatApiError(404, "x_not_found", "Gone.")
    )
    limited = await chat_api_error_handler(
        _request("/api/v1/conversations"),
        ChatApiError(429, "quota_exceeded", "Later.", retry_after=7),
    )
    assert json.loads(bytes(plain.body)) == {
        "error": {"code": "x_not_found", "message": "Gone."}
    }
    assert plain.headers["cache-control"] == "no-store"
    assert json.loads(bytes(limited.body))["error"]["retry_after"] == 7
    assert limited.headers["retry-after"] == "7"


@pytest.mark.asyncio
async def test_validation_errors_report_locations_never_values() -> None:
    error = RequestValidationError(
        [
            {
                "type": "int_parsing",
                "loc": ("query", "limit"),
                "msg": "bad",
                "input": MARKER,
            }
        ]
    )
    chat = await chat_validation_error_handler(_request("/api/v1/conversations"), error)
    other = await chat_validation_error_handler(_request("/api/v1/me"), error)
    assert chat.status_code == 422
    assert json.loads(bytes(chat.body)) == {
        "error": {
            "code": "invalid_request",
            "message": "The request is invalid.",
            "fields": ["query.limit"],
        }
    }
    assert MARKER not in bytes(chat.body).decode()
    # Other paths keep FastAPI's default validation response.
    assert "detail" in json.loads(bytes(other.body))


def test_chat_paths() -> None:
    assert is_chat_path("/api/v1/conversations")
    assert is_chat_path("/api/v1/conversations/abc/runs")
    assert is_chat_path("/api/v1/chat/runs/abc")
    assert not is_chat_path("/api/v1/me")
    assert not is_chat_path("/api/v1/chatter")


def test_conversation_quota_policies_use_their_own_action() -> None:
    private, demo = conversation_quota_policies(
        private_per_hour=1,
        private_per_day=2,
        demo_per_10_minutes=3,
        demo_per_session=4,
        demo_per_day=5,
    )
    actions = {limit.action for limit in (*private.per_user, *demo.per_session)}
    assert actions == {"conversation_create"}
    assert [limit.limit for limit in private.per_user] == [1, 2]
    assert demo.per_session_lifetime[0].limit == 4
    assert demo.demo_wide[0].limit == 5


# --- run status and cancellation (Task 3.8.4) ---------------------

STATUS_PATH = "/api/v1/chat/runs/{run_id}"
CANCEL_PATH = "/api/v1/chat/runs/{run_id}/cancel"


def _document() -> dict[str, Any]:
    from app.main_api import create_app

    return create_app().openapi()


def test_status_and_cancel_are_published_with_their_own_statuses() -> None:
    paths = _document()["paths"]

    status_operation = paths[STATUS_PATH]["get"]
    cancel_operation = paths[CANCEL_PATH]["post"]
    assert set(paths[STATUS_PATH]) == {"get"}
    assert set(paths[CANCEL_PATH]) == {"post"}
    assert status_operation["responses"]["200"]["content"]["application/json"][
        "schema"
    ] == {"$ref": "#/components/schemas/RunStatusView"}
    # Cancellation is accepted (idempotent), never created.
    assert "202" in cancel_operation["responses"]
    assert "200" not in cancel_operation["responses"]
    assert cancel_operation["responses"]["202"]["content"]["application/json"][
        "schema"
    ] == {"$ref": "#/components/schemas/RunCancelView"}
    for operation in (status_operation, cancel_operation):
        assert operation["responses"]["404"]["content"]["application/json"][
            "schema"
        ] == {"$ref": "#/components/schemas/ChatErrorResponse"}


def test_the_status_view_exposes_no_budget_or_routing_internals() -> None:
    schemas = _document()["components"]["schemas"]

    names = set(schemas["RunStatusView"]["properties"]) | set(
        schemas["RunUsageView"]["properties"]
    )
    assert names == {
        "id",
        "conversation_id",
        "status",
        "terminal_code",
        "selection_mode",
        "requested_model_key",
        "requested_policy",
        "decision",
        "message",
        "usage",
        "cost_exceeded_reservation",
        "cancel_requested",
        "admitted_at",
        "finished_at",
        "usage_basis",
        "input_tokens",
        "cached_input_tokens",
        "output_tokens",
        "reasoning_tokens",
    }
    for forbidden in ("micro_usd", "reservation", "budget", "price", "snapshot"):
        assert not any(
            forbidden in name.replace("cost_exceeded_reservation", "") for name in names
        )
    assert schemas["RunStatusView"]["additionalProperties"] is False


def test_usage_counts_may_be_unknown_but_never_default_to_zero() -> None:
    from app.modules.conversations.api import RunUsageView

    unknown = RunUsageView(
        usage_basis="missing",
        input_tokens=None,
        cached_input_tokens=None,
        output_tokens=None,
        reasoning_tokens=None,
    )

    assert unknown.model_dump()["input_tokens"] is None
    with pytest.raises(ValidationError):
        RunUsageView.model_validate({"usage_basis": "missing"})  # nothing is implied


def test_run_paths_are_chat_paths() -> None:
    assert is_chat_path("/api/v1/chat/runs/abc")
    assert is_chat_path("/api/v1/chat/runs/abc/cancel")


@pytest.mark.parametrize(
    ("given", "saved"),
    [("  Plan  ", "Plan"), ("é" * 100, "é" * 100), ("a\u00a0b", "a\u00a0b")],
)
def test_a_rename_title_is_trimmed_and_bounded_by_characters(
    given: str, saved: str
) -> None:
    assert ConversationRename(title=given).title == saved


@pytest.mark.parametrize(
    "given",
    ["", "   ", "\t\n ", "x" * 101, "a\nb", "a\x00b", "a\u202eb", 5, None],
)
def test_invalid_rename_titles_are_rejected_without_echoing_them(given: Any) -> None:
    with pytest.raises(ValidationError) as rejected:
        ConversationRename(title=given)
    assert "xxxx" not in str(rejected.value.errors(include_input=False))


def test_a_rename_refuses_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        ConversationRename.model_validate({"title": "ok", "owner_id": "x"})
