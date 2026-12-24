"""Collections HTTP API of the knowledge module (Block 4.2; ADR-0010 D1).

- ``GET /api/v1/collections``: the caller's collections, newest first, in keyset
  pages (``limit`` 1-50, opaque ``cursor``).
- ``POST /api/v1/collections``: create a collection (``201``); private users only.
- ``GET /api/v1/collections/{id}``: one collection.
- ``PATCH /api/v1/collections/{id}``: rename; private users only.

Private users and demo visitors share the paths (``CurrentChatPrincipal``). A
demo visitor has read-only, owner-scoped access: it owns no collection (nothing
is seeded), so it reads an empty list and cannot create or rename (``403``).
Every lookup is scoped to the server-side principal in SQL; an unknown, foreign
or deleted collection answers the same ``404``. Deletion is not served yet: it
needs the transactional cleanup of Block 4.4.

Errors use the same envelope shape as the chat API,
``{"error": {"code", "message", "fields"?}}``, with stable codes; validation
errors carry field locations, never submitted values. The knowledge module does
not import the conversations module, so it has its own error classes.
"""

import base64
import binascii
import inspect
import unicodedata
import uuid
from datetime import datetime
from typing import Annotated, Any, Final

from fastapi import APIRouter, FastAPI, Query, Request, Response, status
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
)

from app.infrastructure.database import get_database
from app.modules.identity import CurrentChatPrincipal, PrivatePrincipal
from app.modules.knowledge.infrastructure.collections import (
    CollectionRow,
    Owner,
    get_collection,
    insert_collection,
    list_collections,
    rename_collection,
)
from app.modules.knowledge.infrastructure.models import MAX_COLLECTION_NAME_LENGTH

API_PREFIX: Final = "/api/v1"
COLLECTIONS_PATH: Final = f"{API_PREFIX}/collections"
NO_STORE: Final = "no-store"
COLLECTION_PAGE_MAX: Final = 50


# --- error envelope -----------------------------------------------------------


class KnowledgeError(BaseModel):
    """One knowledge API error: a stable code and a fixed, safe message."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    code: str
    message: str
    fields: list[str] | None = Field(
        default=None,
        description="Locations of invalid request fields; never their values.",
    )


class KnowledgeErrorResponse(BaseModel):
    """The knowledge error envelope."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    error: KnowledgeError


class KnowledgeApiError(Exception):
    """Raised by knowledge endpoints; rendered as the error envelope."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(code)
        self.status_code = status_code
        self.error = KnowledgeError(code=code, message=message)


def _error_response(status_code: int, error: KnowledgeError) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=KnowledgeErrorResponse(error=error).model_dump(
            mode="json", exclude_none=True
        ),
        headers={"Cache-Control": NO_STORE},
    )


def is_knowledge_path(path: str) -> bool:
    return path == COLLECTIONS_PATH or path.startswith(f"{COLLECTIONS_PATH}/")


async def knowledge_api_error_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, KnowledgeApiError):  # pragma: no cover - registration
        raise exc
    return _error_response(exc.status_code, exc.error)


def install_knowledge_error_handlers(application: FastAPI) -> None:
    """Register the knowledge error handlers (composition root).

    Only one handler can serve ``RequestValidationError``, so this one is chained:
    it answers knowledge paths with the envelope and hands every other path to the
    handler registered before it (the chat handler, or FastAPI's default).
    """
    previous = application.exception_handlers.get(RequestValidationError)

    async def validation_handler(request: Request, exc: Exception) -> Response:
        if not isinstance(exc, RequestValidationError):  # pragma: no cover
            raise exc
        if not is_knowledge_path(request.url.path):
            if previous is not None:
                answer = previous(request, exc)
                return await answer if inspect.isawaitable(answer) else answer
            return await request_validation_exception_handler(request, exc)
        fields = sorted(
            {
                ".".join(str(part) for part in error.get("loc", ()))
                for error in exc.errors()
            }
        )
        return _error_response(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            KnowledgeError(
                code="invalid_request",
                message="The request is invalid.",
                fields=fields,
            ),
        )

    application.add_exception_handler(KnowledgeApiError, knowledge_api_error_handler)
    application.add_exception_handler(RequestValidationError, validation_handler)


# --- models -------------------------------------------------------------------


class CollectionView(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: uuid.UUID
    name: str
    created_at: datetime
    updated_at: datetime


class CollectionPage(BaseModel):
    """A page of the caller's collections, newest first."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    items: list[CollectionView]
    next_cursor: str | None = Field(
        description="Opaque cursor of the next page, or null on the last page."
    )


class CollectionName(BaseModel):
    """A collection name: trimmed, 1-100 characters, no control characters."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=MAX_COLLECTION_NAME_LENGTH
        ),
    ]

    @field_validator("name")
    @classmethod
    def _no_control_characters(cls, value: str) -> str:
        if any(unicodedata.category(c).startswith("C") for c in value):
            raise ValueError("control characters are not allowed")
        return value


def _view(row: CollectionRow) -> CollectionView:
    return CollectionView(
        id=row.id, name=row.name, created_at=row.created_at, updated_at=row.updated_at
    )


# --- helpers ------------------------------------------------------------------


def _owner(principal: CurrentChatPrincipal) -> Owner:
    if isinstance(principal, PrivatePrincipal):
        return Owner(kind="private", id=principal.user_id)
    return Owner(kind="demo", id=principal.session_id)


def _encode_cursor(created_at: datetime, collection_id: uuid.UUID) -> str:
    raw = f"{created_at.isoformat()}|{collection_id}".encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        created, _, identifier = (
            base64.urlsafe_b64decode(padded.encode()).decode().partition("|")
        )
        created_at = datetime.fromisoformat(created)
        if created_at.tzinfo is None:
            raise ValueError("naive timestamp")
        return created_at, uuid.UUID(identifier)
    except (ValueError, binascii.Error, UnicodeError):
        raise KnowledgeApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "invalid_cursor",
            "The cursor is invalid.",
        ) from None


def _not_found() -> KnowledgeApiError:
    # One response for an unknown, a foreign and a deleted collection.
    return KnowledgeApiError(
        status.HTTP_404_NOT_FOUND,
        "collection_not_found",
        "The collection does not exist.",
    )


def _require_private(principal: CurrentChatPrincipal) -> None:
    if not isinstance(principal, PrivatePrincipal):
        raise KnowledgeApiError(
            status.HTTP_403_FORBIDDEN,
            "demo_read_only",
            "A demo session cannot change collections.",
        )


# --- endpoints ----------------------------------------------------------------


async def list_own_collections(
    request: Request,
    principal: CurrentChatPrincipal,
    response: Response,
    limit: Annotated[int, Query(ge=1, le=COLLECTION_PAGE_MAX)] = 20,
    cursor: Annotated[str | None, Query(max_length=128)] = None,
) -> CollectionPage:
    """List the caller's collections, newest first."""
    after = _decode_cursor(cursor) if cursor is not None else None
    async with get_database(request).session_factory() as session:
        rows = await list_collections(
            session, _owner(principal), limit=limit + 1, after=after
        )
    page, more = rows[:limit], len(rows) > limit
    response.headers["Cache-Control"] = NO_STORE
    return CollectionPage(
        items=[_view(row) for row in page],
        next_cursor=_encode_cursor(page[-1].created_at, page[-1].id) if more else None,
    )


async def create_collection(
    request: Request,
    body: CollectionName,
    principal: CurrentChatPrincipal,
    response: Response,
) -> CollectionView:
    """Create a collection for a private user."""
    _require_private(principal)
    async with get_database(request).session_factory() as session, session.begin():
        created = await insert_collection(
            session, uuid.uuid4(), _owner(principal), body.name
        )
    response.headers["Cache-Control"] = NO_STORE
    return _view(created)


async def get_own_collection(
    request: Request,
    collection_id: uuid.UUID,
    principal: CurrentChatPrincipal,
    response: Response,
) -> CollectionView:
    """Return one of the caller's collections."""
    async with get_database(request).session_factory() as session:
        row = await get_collection(session, collection_id, _owner(principal))
    if row is None:
        raise _not_found()
    response.headers["Cache-Control"] = NO_STORE
    return _view(row)


async def rename_own_collection(
    request: Request,
    collection_id: uuid.UUID,
    body: CollectionName,
    principal: CurrentChatPrincipal,
    response: Response,
) -> CollectionView:
    """Rename one of the caller's collections (private users only)."""
    _require_private(principal)
    async with get_database(request).session_factory() as session, session.begin():
        row = await rename_collection(
            session, collection_id, _owner(principal), body.name
        )
    if row is None:
        raise _not_found()
    response.headers["Cache-Control"] = NO_STORE
    return _view(row)


def _error_doc(description: str) -> dict[str, Any]:
    return {"model": KnowledgeErrorResponse, "description": description}


_AUTH_RESPONSES: Final[dict[int | str, dict[str, Any]]] = {
    401: {
        "description": (
            "Missing, malformed or invalid credentials (Identity's response; "
            "challenge `Bearer, Demo`, or the scheme's own challenge)."
        )
    },
    422: _error_doc("Invalid request or cursor (`invalid_request`, `invalid_cursor`)."),
    500: {"description": "Internal error, for example the database failed."},
    503: {"description": "Authentication is temporarily unavailable."},
}


def create_knowledge_router() -> APIRouter:
    """Build a new router with the collection endpoints (one per application)."""
    router = APIRouter(prefix=API_PREFIX, tags=["collections"])
    router.add_api_route(
        "/collections",
        list_own_collections,
        methods=["GET"],
        response_model=CollectionPage,
        responses=_AUTH_RESPONSES,
    )
    router.add_api_route(
        "/collections",
        create_collection,
        methods=["POST"],
        status_code=status.HTTP_201_CREATED,
        response_model=CollectionView,
        responses={
            **_AUTH_RESPONSES,
            403: _error_doc("A demo session cannot change collections."),
        },
    )
    router.add_api_route(
        "/collections/{collection_id}",
        get_own_collection,
        methods=["GET"],
        response_model=CollectionView,
        responses={
            **_AUTH_RESPONSES,
            404: _error_doc("No such collection for the caller."),
        },
    )
    router.add_api_route(
        "/collections/{collection_id}",
        rename_own_collection,
        methods=["PATCH"],
        response_model=CollectionView,
        responses={
            **_AUTH_RESPONSES,
            403: _error_doc("A demo session cannot change collections."),
            404: _error_doc("No such collection for the caller."),
        },
    )
    return router
