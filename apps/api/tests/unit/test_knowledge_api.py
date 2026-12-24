"""Knowledge API helpers and the published route inventory (Block 4.2)."""

import json
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
from starlette.requests import Request

from app.modules.knowledge import (
    KnowledgeApiError,
    create_knowledge_router,
    install_knowledge_error_handlers,
)
from app.modules.knowledge.api import (
    CollectionName,
    _decode_cursor,
    _encode_cursor,
    is_knowledge_path,
    knowledge_api_error_handler,
)

MARKER = "SYNTHETIC-VALUE-5d1e"


def _request(path: str) -> Request:
    return Request({"type": "http", "method": "GET", "path": path, "headers": []})


@pytest.mark.parametrize(
    ("given", "saved"),
    [("  Notes  ", "Notes"), ("é" * 100, "é" * 100), ("a\u00a0b", "a\u00a0b")],
)
def test_a_collection_name_is_trimmed_and_bounded_by_characters(
    given: str, saved: str
) -> None:
    assert CollectionName(name=given).name == saved


@pytest.mark.parametrize(
    "given",
    ["", "   ", "\t\n ", "x" * 101, "a\nb", "a\x00b", "a\u202eb", 5, None],
)
def test_invalid_names_are_rejected_without_echoing_them(given: Any) -> None:
    with pytest.raises(ValidationError) as rejected:
        CollectionName(name=given)
    assert "xxxx" not in str(rejected.value.errors(include_input=False))


def test_a_name_refuses_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        CollectionName.model_validate({"name": "ok", "owner_id": "x"})


def test_cursor_round_trips_and_is_opaque() -> None:
    created = datetime(2026, 12, 24, 1, 2, 3, 456789, tzinfo=UTC)
    collection = uuid.uuid4()
    cursor = _encode_cursor(created, collection)
    assert str(collection) not in cursor
    assert _decode_cursor(cursor) == (created, collection)


@pytest.mark.parametrize("cursor", ["", "!!!", "bm90LWEtY3Vyc29y", MARKER])
def test_invalid_cursors_are_refused_without_echoing_them(cursor: str) -> None:
    with pytest.raises(KnowledgeApiError) as refused:
        _decode_cursor(cursor)
    assert refused.value.error.code == "invalid_cursor"
    assert cursor not in json.dumps(refused.value.error.model_dump()) or cursor == ""


def test_knowledge_paths_are_exactly_the_collection_paths() -> None:
    assert is_knowledge_path("/api/v1/collections")
    assert is_knowledge_path(f"/api/v1/collections/{uuid.uuid4()}")
    assert not is_knowledge_path("/api/v1/collectionsx")
    assert not is_knowledge_path("/api/v1/conversations")
    assert not is_knowledge_path("/health")


@pytest.mark.asyncio
async def test_the_error_envelope_omits_absent_fields() -> None:
    response = await knowledge_api_error_handler(
        _request("/api/v1/collections/x"),
        KnowledgeApiError(
            404, "collection_not_found", "The collection does not exist."
        ),
    )
    assert response.status_code == 404
    assert response.headers["cache-control"] == "no-store"
    assert json.loads(bytes(response.body)) == {
        "error": {
            "code": "collection_not_found",
            "message": "The collection does not exist.",
        }
    }


@pytest.mark.asyncio
async def test_validation_errors_on_knowledge_paths_report_locations_never_values() -> (
    None
):
    application = FastAPI()
    install_knowledge_error_handlers(application)
    handler = application.exception_handlers[RequestValidationError]
    error = RequestValidationError(
        [
            {
                "type": "string_too_long",
                "loc": ("body", "name"),
                "msg": "too long",
                "input": MARKER,
            }
        ]
    )

    answer = await handler(_request("/api/v1/collections"), error)  # type: ignore[misc]

    assert answer.status_code == 422
    body = json.loads(bytes(answer.body))
    assert body["error"]["code"] == "invalid_request"
    assert body["error"]["fields"] == ["body.name"]
    assert MARKER not in json.dumps(body)


@pytest.mark.asyncio
async def test_the_chained_handler_leaves_other_paths_to_the_previous_handler() -> None:
    application = FastAPI()
    seen: list[str] = []

    async def previous(request: Request, exc: Exception) -> Any:
        from fastapi.responses import JSONResponse

        seen.append(request.url.path)
        return JSONResponse({"previous": True}, status_code=422)

    application.add_exception_handler(RequestValidationError, previous)
    install_knowledge_error_handlers(application)
    handler = application.exception_handlers[RequestValidationError]
    error = RequestValidationError(
        [{"type": "missing", "loc": ("query", "x"), "msg": "m", "input": None}]
    )

    answer = await handler(_request("/api/v1/conversations"), error)  # type: ignore[misc]

    assert seen == ["/api/v1/conversations"]
    assert json.loads(bytes(answer.body)) == {"previous": True}


def test_the_router_publishes_exactly_the_approved_operations() -> None:
    application = FastAPI()
    application.include_router(create_knowledge_router())
    operations = {
        (path, method)
        for path, item in application.openapi()["paths"].items()
        for method in item
    }
    assert operations == {
        ("/api/v1/collections", "get"),
        ("/api/v1/collections", "post"),
        ("/api/v1/collections/{collection_id}", "get"),
        ("/api/v1/collections/{collection_id}", "patch"),
    }
    schemas = application.openapi()["components"]["schemas"]
    assert {"CollectionView", "CollectionPage", "CollectionName"} <= set(schemas)
    assert set(schemas["CollectionView"]["properties"]) == {
        "id",
        "name",
        "created_at",
        "updated_at",
    }
