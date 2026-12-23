"""Chat HTTP API of the conversations module (Block 3.8; ADR-0009 D14).

Task 3.8.1 serves the conversation endpoints. Task 3.8.2 adds the run request
contract (``RunCreateRequest``; R9: a client sends only a key, the message and
a selection), the request-body limit for chat paths (``ChatRequestBodyLimit``,
before JSON parsing) and the mapping of admission refusals to HTTP. Task 3.8.3
registers the run route: admission completes before any response header, then
the run's events stream as ``text/event-stream`` (``streaming.py``).

- ``POST /api/v1/conversations``: create a conversation (``201``). Creation
  consumes one unit of the caller's conversation quota (Identity's quota
  counters), in the same transaction as the insert.
- ``GET /api/v1/conversations``: the caller's conversations, newest first, in
  keyset pages (``limit`` 1-50, opaque ``cursor``).
- ``GET /api/v1/conversations/{id}``: one conversation with a bounded page of
  its messages (``limit`` 1-100, ``before`` a message position) and summaries of
  the runs those messages belong to.
- ``PATCH /api/v1/conversations/{id}``: rename (a trimmed, nonblank title of at
  most 100 characters); returns the updated conversation.
- ``DELETE /api/v1/conversations/{id}``: logical deletion (``204``); ``409``
  while a run is active. Nothing is physically removed; a deleted conversation
  answers ``404`` everywhere, like an unknown or foreign one.
- ``POST /api/v1/conversations/{id}/runs``: submit a message and stream the run
  (ADR-0009 D14). Every refusal is a normal JSON error before the stream starts.
- ``GET /api/v1/chat/runs/{run_id}``: the run's authoritative persisted state
  (Task 3.8.4); reading a stale run recovers it first.
- ``POST /api/v1/chat/runs/{run_id}/cancel``: records a cancel request
  (idempotent ``202``); the executing task does the cancelling.

Private users and demo visitors use the same paths (``CurrentChatPrincipal``).
Every lookup is scoped to the server-side principal; another owner's
conversation answers ``404``.

Errors use the chat error envelope
``{"error": {"code", "message", "retry_after"?, "run_id"?, "fields"?}}`` with
stable codes. Validation errors on chat paths never echo the submitted values
(only field locations). Authentication failures keep Identity's own responses
(``401`` with a challenge, ``503`` when signing keys are unavailable), and
database failures keep the generic ``500``.
"""

import base64
import binascii
import unicodedata
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import asdict
from datetime import datetime, timedelta
from typing import Annotated, Any, Final, Literal

from fastapi import APIRouter, FastAPI, HTTPException, Query, Request, Response, status
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator
from sqlalchemy import text
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.infrastructure.database import get_database
from app.infrastructure.llm.router import (
    AutomaticSelection,
    ManualSelection,
    RoutingPolicy,
)
from app.modules.conversations.catalog import ModelCatalog
from app.modules.conversations.execution import ChatExecutor
from app.modules.conversations.infrastructure.conversations import (
    NO_POSITION_LIMIT,
    ConversationRow,
    Owner,
    get_conversation,
    insert_conversation,
    list_conversations,
    list_messages,
    rename_conversation,
    run_summaries,
)
from app.modules.conversations.infrastructure.models import MAX_TITLE_LENGTH
from app.modules.conversations.infrastructure.runs import (
    request_cancel,
    run_of_owner,
    run_snapshot,
)
from app.modules.conversations.runs import (
    ConversationDeletionRefusedError,
    RunAdmissionRefusedError,
    RunSubmission,
    delete_conversation,
)
from app.modules.conversations.streaming import (
    ChatRuntime,
    RunEventResponse,
    RunEventUnion,
)
from app.modules.identity import (
    CurrentChatPrincipal,
    DemoPrincipal,
    DemoQuotaPolicy,
    PrivatePrincipal,
    PrivateQuotaPolicy,
    QuotaExceededError,
    QuotaLimit,
    SessionLifetimeLimit,
    consume_demo_quota,
    consume_private_quota,
    record_quota_rejection,
)

CHAT_RUNTIME_STATE_ATTRIBUTE: Final = "chat_runtime"
CHAT_EXECUTOR_STATE_ATTRIBUTE: Final = "chat_executor"
API_PREFIX: Final = "/api/v1"
CHAT_PATH_PREFIXES: Final = (f"{API_PREFIX}/conversations", f"{API_PREFIX}/chat/")
CONVERSATION_QUOTA_ACTION: Final = "conversation_create"
NO_STORE: Final = "no-store"
CONVERSATION_PAGE_MAX: Final = 50
MESSAGE_PAGE_MAX: Final = 100


# --- error envelope -----------------------------------------------------------


class ChatError(BaseModel):
    """One chat API error: a stable code and a fixed, safe message."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    code: str
    message: str
    retry_after: int | None = Field(
        default=None, description="Whole seconds to wait before retrying."
    )
    run_id: uuid.UUID | None = None
    fields: list[str] | None = Field(
        default=None,
        description="Locations of invalid request fields; never their values.",
    )


class ChatErrorResponse(BaseModel):
    """The chat error envelope."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    error: ChatError


class ChatApiError(Exception):
    """Raised by chat endpoints; rendered as the chat error envelope."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        retry_after: int | None = None,
        run_id: uuid.UUID | None = None,
    ) -> None:
        super().__init__(code)
        self.status_code = status_code
        self.error = ChatError(
            code=code, message=message, retry_after=retry_after, run_id=run_id
        )


def _error_response(status_code: int, error: ChatError) -> JSONResponse:
    headers = {"Cache-Control": NO_STORE}
    if error.retry_after is not None:
        headers["Retry-After"] = str(error.retry_after)
    return JSONResponse(
        status_code=status_code,
        content=ChatErrorResponse(error=error).model_dump(
            mode="json", exclude_none=True
        ),
        headers=headers,
    )


def is_chat_path(path: str) -> bool:
    return path.startswith(CHAT_PATH_PREFIXES)


async def chat_api_error_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, ChatApiError):  # pragma: no cover - registration
        raise exc
    return _error_response(exc.status_code, exc.error)


async def chat_validation_error_handler(
    request: Request, exc: Exception
) -> JSONResponse:
    """Chat paths: the envelope with field locations only. Others: FastAPI's."""
    if not isinstance(exc, RequestValidationError):  # pragma: no cover
        raise exc
    if not is_chat_path(request.url.path):
        return await request_validation_exception_handler(request, exc)
    fields = sorted(
        {".".join(str(part) for part in error.get("loc", ())) for error in exc.errors()}
    )
    return _error_response(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        ChatError(
            code="invalid_request",
            message="The request is invalid.",
            fields=fields,
        ),
    )


def install_chat_error_handlers(application: FastAPI) -> None:
    """Register the chat error handlers on the application (composition root)."""
    application.add_exception_handler(ChatApiError, chat_api_error_handler)
    application.add_exception_handler(
        RequestValidationError, chat_validation_error_handler
    )
    application.add_exception_handler(RequestTooLargeError, request_too_large_handler)


# --- request body limit (Block 3.8, clarification D) ------------------------------

_REQUEST_TOO_LARGE: Final = ChatError(
    code="request_too_large", message="The request body is too large."
)


class RequestTooLargeError(HTTPException):
    """Raised while the body is read; an ``HTTPException`` so that FastAPI's body
    parsing re-raises it instead of answering a generic ``400``."""

    def __init__(self) -> None:
        super().__init__(status_code=status.HTTP_413_CONTENT_TOO_LARGE)


async def request_too_large_handler(request: Request, exc: Exception) -> JSONResponse:
    return _error_response(status.HTTP_413_CONTENT_TOO_LARGE, _REQUEST_TOO_LARGE)


class ChatRequestBodyLimit:
    """ASGI middleware: bounds request bodies on chat paths before parsing.

    A declared ``Content-Length`` above the limit (or not a decimal number) is
    refused before any body byte is read. Without a reliable length (chunked
    transfer), the bytes are counted as they are received and reading stops
    with ``413`` as soon as the limit is passed; the application never parses a
    larger body. Other paths and methods pass through unchanged.
    """

    def __init__(self, app: ASGIApp, *, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or scope["method"] not in ("POST", "PUT", "PATCH")
            or not is_chat_path(scope["path"])
        ):
            await self.app(scope, receive, send)
            return
        lengths = [
            value for name, value in scope["headers"] if name == b"content-length"
        ]
        if lengths:
            declared = lengths[0]
            if (
                len(lengths) != 1
                or not declared.isdigit()
                or int(declared) > self.max_bytes
            ):
                response = _error_response(
                    status.HTTP_413_CONTENT_TOO_LARGE, _REQUEST_TOO_LARGE
                )
                await response(scope, receive, send)
                return
        received = 0

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    raise RequestTooLargeError()
            return message

        await self.app(scope, limited_receive, send)


def install_chat_request_limits(application: FastAPI, *, max_bytes: int) -> None:
    """Add the chat request-body limit (composition root)."""
    application.add_middleware(ChatRequestBodyLimit, max_bytes=max_bytes)


# --- run submission contract (Task 3.8.2; route in Task 3.8.3) -------------------


class ManualSelectionIn(BaseModel):
    """Run exactly this model, or be refused (never another model)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    mode: Literal["manual"]
    model_key: str = Field(min_length=1, max_length=96)


class AutomaticSelectionIn(BaseModel):
    """Let the server's router choose under a named policy."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    mode: Literal["automatic"]
    policy: Literal["rule.cost_first", "rule.balanced", "budget.aware"]


class RunCreateRequest(BaseModel):
    """A run submission. R9: no routing decision, snapshot, reason, estimate,
    version, owner or other server data is accepted (unknown fields are refused
    at every level)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    client_request_id: uuid.UUID
    message: str = Field(
        min_length=1,
        max_length=65_536,
        description="The user message; its UTF-8 size is limited per principal kind.",
    )
    selection: Annotated[
        ManualSelectionIn | AutomaticSelectionIn, Field(discriminator="mode")
    ]

    def to_submission(self) -> RunSubmission:
        selection: ManualSelection | AutomaticSelection
        if isinstance(self.selection, ManualSelectionIn):
            selection = ManualSelection(self.selection.model_key)
        else:
            selection = AutomaticSelection(RoutingPolicy(self.selection.policy))
        return RunSubmission(
            client_request_id=self.client_request_id,
            message=self.message,
            selection=selection,
        )


# Approved status mapping (Block 3.8 decision 2); unknown codes are 422.
_REFUSAL_STATUS: Final = {
    "conversation_not_found": status.HTTP_404_NOT_FOUND,
    "message_too_large": status.HTTP_413_CONTENT_TOO_LARGE,
    "run_exists": status.HTTP_409_CONFLICT,
    "run_in_progress": status.HTTP_409_CONFLICT,
    "run_limit_reached": status.HTTP_409_CONFLICT,
    "conversation_changed": status.HTTP_409_CONFLICT,
    "quota_exceeded": status.HTTP_429_TOO_MANY_REQUESTS,
    "budget_exceeded": status.HTTP_429_TOO_MANY_REQUESTS,
    "provider_not_configured": status.HTTP_503_SERVICE_UNAVAILABLE,
}
_REFUSAL_MESSAGE: Final = {
    "conversation_not_found": "The conversation does not exist.",
    "message_too_large": "The message is too large.",
    "run_exists": "A run with this client request ID already exists.",
    "idempotency_key_reused": (
        "This client request ID was already used for a different request."
    ),
    "run_in_progress": "The conversation already has a run in progress.",
    "run_limit_reached": "Too many runs are in progress. Try again later.",
    "conversation_changed": "The conversation changed. Submit the message again.",
    "quota_exceeded": "Too many runs have been started. Try again later.",
    "budget_exceeded": "The spending limit has been reached. Try again later.",
    "provider_not_configured": "The selected model is temporarily unavailable.",
}


def refusal_error(refused: RunAdmissionRefusedError) -> ChatApiError:
    """The chat error for an admission refusal (safe code and fixed message)."""
    return ChatApiError(
        _REFUSAL_STATUS.get(refused.code, status.HTTP_422_UNPROCESSABLE_CONTENT),
        refused.code,
        _REFUSAL_MESSAGE.get(refused.code, "The run cannot be started as requested."),
        retry_after=refused.retry_after,
        run_id=refused.run_id,
    )


def _error_doc(description: str, **headers: str) -> dict[str, Any]:
    doc: dict[str, Any] = {"description": description, "model": ChatErrorResponse}
    if headers:
        doc["headers"] = {
            name: {"description": text, "required": True, "schema": {"type": "string"}}
            for name, text in headers.items()
        }
    return doc


_AUTH_RESPONSES: Final[dict[int | str, dict[str, Any]]] = {
    401: {
        "description": (
            "Missing, malformed or invalid credentials (Identity's response; "
            "challenge `Bearer, Demo`, or the scheme's own challenge)."
        )
    },
    422: _error_doc("Invalid request (`invalid_request`, field locations only)."),
    500: {"description": "Internal error, for example the database failed."},
    503: {"description": "Authentication is temporarily unavailable."},
}


# --- response models ------------------------------------------------------------


class ConversationView(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: uuid.UUID
    created_at: datetime
    title: str | None = Field(
        description="The owner's title, or null for the default label."
    )


def _view(row: ConversationRow) -> ConversationView:
    return ConversationView(id=row.id, created_at=row.created_at, title=row.title)


class ConversationRename(BaseModel):
    """The rename request: a trimmed, nonblank title without control characters."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    title: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=MAX_TITLE_LENGTH
        ),
    ]

    @field_validator("title")
    @classmethod
    def _no_control_characters(cls, value: str) -> str:
        if any(unicodedata.category(c).startswith("C") for c in value):
            raise ValueError("control characters are not allowed")
        return value


class ConversationPage(BaseModel):
    """A page of the caller's conversations, newest first."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    items: list[ConversationView]
    next_cursor: str | None = Field(
        description="Opaque cursor of the next page, or null on the last page."
    )


class MessageView(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: uuid.UUID
    run_id: uuid.UUID
    role: Literal["user", "assistant"]
    status: Literal["complete", "incomplete"]
    position: int
    content: str
    created_at: datetime


class RunSummary(BaseModel):
    """A run as the conversation view shows it (no budget or routing internals)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: uuid.UUID
    status: Literal["admitted", "streaming", "completed", "cancelled", "failed"]
    terminal_code: str | None
    selection_mode: Literal["manual", "automatic"]
    requested_model_key: str | None
    requested_policy: str | None
    model_key: str | None
    routing_reason: str | None
    admitted_at: datetime
    finished_at: datetime | None


class ConversationDetail(BaseModel):
    """A conversation and one page of its messages, oldest first in the page."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    conversation: ConversationView
    messages: list[MessageView]
    runs: list[RunSummary]
    next_before: int | None = Field(
        description="Pass as `before` for the previous (older) page, or null."
    )


# --- helpers --------------------------------------------------------------------


def _owner(principal: PrivatePrincipal | DemoPrincipal) -> Owner:
    if isinstance(principal, PrivatePrincipal):
        return Owner(kind="private", id=principal.user_id)
    return Owner(kind="demo", id=principal.session_id)


def _encode_cursor(created_at: datetime, conversation_id: uuid.UUID) -> str:
    raw = f"{created_at.isoformat()}|{conversation_id}".encode()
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
        raise ChatApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "invalid_cursor",
            "The cursor is invalid.",
        ) from None


def _not_found() -> ChatApiError:
    return ChatApiError(
        status.HTTP_404_NOT_FOUND,
        "conversation_not_found",
        "The conversation does not exist.",
    )


# --- endpoints ------------------------------------------------------------------


def _conversation_creator(
    private_policy: PrivateQuotaPolicy, demo_policy: DemoQuotaPolicy
) -> Callable[..., Awaitable[ConversationView]]:
    async def create_conversation(
        request: Request, principal: CurrentChatPrincipal, response: Response
    ) -> ConversationView:
        """Create a conversation for the caller."""
        conversation_id = uuid.uuid4()
        exceeded: QuotaExceededError | None = None
        async with get_database(request).session_factory() as session:
            try:
                async with session.begin():
                    if isinstance(principal, PrivatePrincipal):
                        await consume_private_quota(session, principal, private_policy)
                    else:
                        await consume_demo_quota(session, principal, demo_policy)
                    await insert_conversation(
                        session, conversation_id, _owner(principal)
                    )
            except QuotaExceededError as error:
                exceeded = error
            if exceeded is not None:
                async with session.begin():
                    await record_quota_rejection(session, exceeded)
            else:
                created = await get_conversation(
                    session, conversation_id, _owner(principal)
                )
        if exceeded is not None:
            raise ChatApiError(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "quota_exceeded",
                "Too many conversations have been created. Try again later.",
                retry_after=exceeded.retry_after,
            )
        if created is None:  # pragma: no cover - inserted in this session
            raise RuntimeError("the new conversation is not readable")
        response.headers["Cache-Control"] = NO_STORE
        return _view(created)

    return create_conversation


async def list_own_conversations(
    request: Request,
    principal: CurrentChatPrincipal,
    response: Response,
    limit: Annotated[int, Query(ge=1, le=CONVERSATION_PAGE_MAX)] = 20,
    cursor: Annotated[str | None, Query(max_length=128)] = None,
) -> ConversationPage:
    """List the caller's conversations, newest first."""
    after = _decode_cursor(cursor) if cursor is not None else None
    async with get_database(request).session_factory() as session:
        rows = await list_conversations(
            session, _owner(principal), limit=limit + 1, after=after
        )
    page, more = rows[:limit], len(rows) > limit
    response.headers["Cache-Control"] = NO_STORE
    return ConversationPage(
        items=[_view(r) for r in page],
        next_cursor=_encode_cursor(page[-1].created_at, page[-1].id) if more else None,
    )


async def get_own_conversation(
    request: Request,
    conversation_id: uuid.UUID,
    principal: CurrentChatPrincipal,
    response: Response,
    limit: Annotated[int, Query(ge=1, le=MESSAGE_PAGE_MAX)] = 50,
    before: Annotated[int | None, Query(ge=1, le=NO_POSITION_LIMIT)] = None,
) -> ConversationDetail:
    """Return one of the caller's conversations with a page of its messages."""
    async with get_database(request).session_factory() as session:
        conversation = await get_conversation(
            session, conversation_id, _owner(principal)
        )
        if conversation is None:
            raise _not_found()
        rows = await list_messages(
            session,
            conversation.id,
            before=before if before is not None else NO_POSITION_LIMIT,
            limit=limit + 1,
        )
        page, more = rows[:limit], len(rows) > limit
        runs = await run_summaries(
            session, conversation.id, sorted({row.run_id for row in page})
        )
    page.reverse()  # oldest first within the page
    response.headers["Cache-Control"] = NO_STORE
    return ConversationDetail(
        conversation=_view(conversation),
        # Validated through the response models: the database constraints and
        # these literals must agree, or the response fails closed.
        messages=[MessageView.model_validate(asdict(m)) for m in page],
        runs=[RunSummary.model_validate(asdict(r)) for r in runs],
        next_before=page[0].position if more and page else None,
    )


async def rename_own_conversation(
    request: Request,
    conversation_id: uuid.UUID,
    body: ConversationRename,
    principal: CurrentChatPrincipal,
    response: Response,
) -> ConversationView:
    """Rename one of the caller's conversations."""
    async with get_database(request).session_factory() as session, session.begin():
        renamed = await rename_conversation(
            session, conversation_id, _owner(principal), body.title
        )
    if renamed is None:
        raise _not_found()
    response.headers["Cache-Control"] = NO_STORE
    return _view(renamed)


async def delete_own_conversation(
    request: Request,
    conversation_id: uuid.UUID,
    principal: CurrentChatPrincipal,
) -> Response:
    """Logically delete one of the caller's inactive conversations (``204``)."""
    try:
        await delete_conversation(
            get_database(request).session_factory,
            _owner(principal),
            conversation_id,
        )
    except ConversationDeletionRefusedError as refused:
        if refused.code == "conversation_run_active":
            raise ChatApiError(
                status.HTTP_409_CONFLICT,
                "conversation_run_active",
                "The conversation has a run in progress. Try again when it ends.",
            ) from None
        raise _not_found() from None
    return Response(
        status_code=status.HTTP_204_NO_CONTENT, headers={"Cache-Control": NO_STORE}
    )


RUN_PATH: Final = f"{API_PREFIX}/conversations/{{conversation_id}}/runs"


def publish_run_event_schema(application: FastAPI) -> None:
    """Publish the run events as ``text/event-stream`` in OpenAPI 3.1.

    FastAPI describes a non-JSON response as a string body, which would contradict
    the typed events. ``itemSchema`` is an OpenAPI 3.2 construct and this document
    is 3.1, so the media type carries the named union ``RunEventUnion`` (the
    JSON of one event, discriminated by ``type``) as its schema: each server-sent
    event's ``event`` is the envelope's ``type`` and its ``data`` is that JSON.
    The event models stay ordinary components, so generated clients type them.
    """
    build = application.openapi

    def openapi() -> dict[str, Any]:
        schema = build()
        content = schema["paths"][RUN_PATH]["post"]["responses"]["200"]["content"]
        content.clear()
        content["text/event-stream"] = {
            "schema": {"$ref": "#/components/schemas/RunEventUnion"}
        }
        return schema

    application.openapi = openapi  # type: ignore[method-assign]


# --- run status and cancellation (Task 3.8.4) -------------------------------------


class RunDecisionView(BaseModel):
    """How the model was chosen (never budget or routing internals)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    mode: Literal["manual", "automatic"] | None
    requested_model_key: str | None
    policy: str | None
    reason: str | None
    model_key: str = Field(description="The model of the run's first attempt.")


class RunUsageView(BaseModel):
    """Usage of the run's final attempt as recorded; null counts mean unknown."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    usage_basis: Literal["provider_reported", "partial", "missing"]
    input_tokens: int | None
    cached_input_tokens: int | None
    output_tokens: int | None
    reasoning_tokens: int | None


class RunStatusView(BaseModel):
    """The authoritative persisted state of a run."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: uuid.UUID
    conversation_id: uuid.UUID
    status: Literal["admitted", "streaming", "completed", "cancelled", "failed"]
    terminal_code: str | None
    selection_mode: Literal["manual", "automatic"]
    requested_model_key: str | None
    requested_policy: str | None
    decision: RunDecisionView | None
    message: MessageView | None = Field(
        description="Assistant message: final (`complete`) or partial (`incomplete`)."
    )
    usage: RunUsageView | None = Field(
        description="Final attempt's recorded usage; null until one is recorded."
    )
    cost_exceeded_reservation: bool = Field(
        description="Whether any attempt's charge exceeded its reservation."
    )
    cancel_requested: bool
    admitted_at: datetime
    finished_at: datetime | None


class RunCancelView(BaseModel):
    """The state a cancel request leaves; the request is idempotent."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    run_id: uuid.UUID
    status: Literal["admitted", "streaming", "completed", "cancelled", "failed"]
    cancel_requested: bool


def _run_not_found() -> ChatApiError:
    # One response for an unknown and a foreign run: no existence oracle.
    return ChatApiError(
        status.HTTP_404_NOT_FOUND, "run_not_found", "The run does not exist."
    )


_REPEATABLE_READ = text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")


async def get_own_run(
    request: Request,
    run_id: uuid.UUID,
    principal: CurrentChatPrincipal,
    response: Response,
) -> RunStatusView:
    """Return one of the caller's runs as persisted (never from a stream)."""
    executor = get_chat_executor(request)
    owner = _owner(principal)
    sessions = get_database(request).session_factory
    async with sessions() as session:
        owned = await run_of_owner(session, run_id, owner)
    if owned is None:
        raise _run_not_found()
    # Lazy recovery trigger (D14): a stale run is settled before it is read.
    await executor.recover_runs(limit=1, run_id=run_id)
    async with sessions() as session, session.begin():
        await session.execute(_REPEATABLE_READ)  # one coherent snapshot
        snapshot = await run_snapshot(session, run_id, owner)
    if snapshot is None:  # pragma: no cover - runs are never deleted
        raise _run_not_found()
    run, decision, assistant = snapshot.run, snapshot.decision, snapshot.assistant
    final = snapshot.attempts[-1] if snapshot.attempts else None
    usage = (
        RunUsageView.model_validate(
            {
                "usage_basis": final.usage_basis,
                "input_tokens": final.input_tokens,
                "cached_input_tokens": final.cached_input_tokens,
                "output_tokens": final.output_tokens,
                "reasoning_tokens": final.reasoning_tokens,
            }
        )
        if final is not None and final.usage_basis is not None
        else None
    )
    response.headers["Cache-Control"] = NO_STORE
    return RunStatusView.model_validate(
        {
            "id": run.id,
            "conversation_id": run.conversation_id,
            "status": run.status,
            "terminal_code": run.terminal_code,
            "selection_mode": run.selection_mode,
            "requested_model_key": run.requested_model_key,
            "requested_policy": run.requested_policy,
            "decision": None if decision is None else asdict(decision),
            "message": (
                None
                if assistant is None
                else {
                    "id": assistant.id,
                    "run_id": run.id,
                    "role": "assistant",
                    "status": assistant.status,
                    "position": assistant.position,
                    "content": assistant.content,
                    "created_at": assistant.created_at,
                }
            ),
            "usage": usage,
            "cost_exceeded_reservation": any(
                bool(a.exceeded_reservation) for a in snapshot.attempts
            ),
            "cancel_requested": run.cancel_requested_at is not None,
            "admitted_at": run.admitted_at,
            "finished_at": run.finished_at,
        }
    )


async def cancel_own_run(
    request: Request,
    run_id: uuid.UUID,
    principal: CurrentChatPrincipal,
    response: Response,
) -> RunCancelView:
    """Record that the caller wants the run to stop (idempotent ``202``).

    Only the flag is set, once and only on an active run; the executing task
    sees it and cancels (D14), and nothing is settled here. A terminal run keeps
    its state, timestamp and outcome. Unknown and foreign runs are ``404``.
    """
    owner = _owner(principal)
    async with get_database(request).session_factory() as session:
        async with session.begin():
            await request_cancel(session, run_id, owner)
        run = await run_of_owner(session, run_id, owner)
    if run is None:
        raise _run_not_found()
    response.headers["Cache-Control"] = NO_STORE
    return RunCancelView.model_validate(
        {
            "run_id": run.id,
            "status": run.status,
            "cancel_requested": run.cancel_requested_at is not None,
        }
    )


def get_chat_executor(request: Request) -> ChatExecutor:
    """The running application's executor (recovery trigger of the run read)."""
    executor = getattr(request.app.state, CHAT_EXECUTOR_STATE_ATTRIBUTE, None)
    if not isinstance(executor, ChatExecutor):
        raise RuntimeError("the chat executor is not available; no lifespan is running")
    return executor


async def list_models(
    request: Request, principal: CurrentChatPrincipal, response: Response
) -> ModelCatalog:
    """The models and automatic policies the caller may select, with availability.

    Read from the Model Registry and the configured providers on every call, so
    it never outlives a change of availability (`Cache-Control: no-store`).
    """
    response.headers["Cache-Control"] = NO_STORE
    return get_chat_executor(request).model_catalog(principal)


def get_chat_runtime(request: Request) -> ChatRuntime:
    """The running application's chat services (set by the lifespan)."""
    runtime = getattr(request.app.state, CHAT_RUNTIME_STATE_ATTRIBUTE, None)
    if not isinstance(runtime, ChatRuntime):
        raise RuntimeError(
            "the chat runtime is not available; the lifespan is not running"
        )
    return runtime


def _json_error(description: str, **headers: str) -> dict[str, Any]:
    """An error response of the run route, whose default media type is SSE."""
    doc: dict[str, Any] = {
        "description": description,
        "content": {
            "application/json": {
                "schema": {"$ref": "#/components/schemas/ChatErrorResponse"}
            }
        },
    }
    if headers:
        doc["headers"] = {
            name: {"description": text, "required": True, "schema": {"type": "string"}}
            for name, text in headers.items()
        }
    return doc


async def create_run(
    request: Request,
    conversation_id: uuid.UUID,
    body: RunCreateRequest,
    principal: CurrentChatPrincipal,
) -> RunEventResponse:
    """Submit a message and stream the run's events.

    Admission (ownership, idempotency, quotas, budget, routing, provider
    availability; transaction 1) completes before the response starts, so every
    refusal is a JSON error with its own status. After that the response is
    ``text/event-stream`` and owns the run until it is terminal.
    """
    runtime = get_chat_runtime(request)
    try:
        admitted = await runtime.admission.admit(
            principal, conversation_id, body.to_submission()
        )
    except RunAdmissionRefusedError as refused:
        raise refusal_error(refused) from None
    return runtime.streamer.response(principal, admitted)


def conversation_quota_policies(
    *,
    private_per_hour: int,
    private_per_day: int,
    demo_per_10_minutes: int,
    demo_per_session: int,
    demo_per_day: int,
) -> tuple[PrivateQuotaPolicy, DemoQuotaPolicy]:
    """The conversation-creation limits (Identity quota counters)."""
    action = CONVERSATION_QUOTA_ACTION
    return (
        PrivateQuotaPolicy(
            per_user=(
                QuotaLimit(action, private_per_hour, timedelta(hours=1)),
                QuotaLimit(action, private_per_day, timedelta(days=1)),
            )
        ),
        DemoQuotaPolicy(
            per_session=(
                QuotaLimit(action, demo_per_10_minutes, timedelta(minutes=10)),
            ),
            demo_wide=(QuotaLimit(action, demo_per_day, timedelta(days=1)),),
            per_session_lifetime=(SessionLifetimeLimit(action, demo_per_session),),
        ),
    )


def create_conversations_router(
    private_policy: PrivateQuotaPolicy, demo_policy: DemoQuotaPolicy
) -> APIRouter:
    """Build a new router with the conversation endpoints (one per application)."""
    router = APIRouter(prefix=API_PREFIX, tags=["conversations"])
    router.add_api_route(
        "/conversations",
        _conversation_creator(private_policy, demo_policy),
        methods=["POST"],
        status_code=status.HTTP_201_CREATED,
        response_model=ConversationView,
        responses={
            **_AUTH_RESPONSES,
            429: _error_doc(
                "Conversation creation limit reached (`quota_exceeded`).",
                **{"Retry-After": "Whole seconds until the exceeded window ends."},
            ),
        },
    )
    router.add_api_route(
        "/conversations",
        list_own_conversations,
        methods=["GET"],
        response_model=ConversationPage,
        responses={
            **_AUTH_RESPONSES,
            422: _error_doc("Invalid request or cursor (`invalid_cursor`)."),
        },
    )
    router.add_api_route(
        "/conversations/{conversation_id}",
        get_own_conversation,
        methods=["GET"],
        response_model=ConversationDetail,
        responses={
            **_AUTH_RESPONSES,
            404: _error_doc("No such conversation for the caller."),
        },
    )
    router.add_api_route(
        "/conversations/{conversation_id}",
        rename_own_conversation,
        methods=["PATCH"],
        response_model=ConversationView,
        responses={
            **_AUTH_RESPONSES,
            404: _error_doc("No such conversation for the caller."),
            422: _error_doc("Invalid title (field locations only)."),
        },
    )
    router.add_api_route(
        "/conversations/{conversation_id}",
        delete_own_conversation,
        methods=["DELETE"],
        status_code=status.HTTP_204_NO_CONTENT,
        response_class=Response,
        responses={
            **_AUTH_RESPONSES,
            404: _error_doc("No such conversation for the caller."),
            409: _error_doc("The conversation has a run in progress."),
        },
    )
    router.add_api_route(
        "/conversations/{conversation_id}/runs",
        create_run,
        methods=["POST"],
        status_code=status.HTTP_200_OK,
        response_class=RunEventResponse,
        responses={
            200: {
                "model": RunEventUnion,
                "description": (
                    "A stream of server-sent events: `run.started`, zero or more "
                    "`message.delta` and `usage.updated` (provisional), then at "
                    "most one of `run.completed`, `run.cancelled` or `run.failed`, "
                    "each emitted only after its state is committed. Each server-"
                    "sent event has `event` = the envelope's `type` and `data` = "
                    "its JSON (`RunEventUnion`). Delivery is best effort: the "
                    "persisted run is authoritative."
                ),
            },
            401: _AUTH_RESPONSES[401],
            404: _json_error("No such conversation for the caller."),
            409: _json_error(
                "`run_exists` (with `run_id`), `run_in_progress`, "
                "`run_limit_reached` or `conversation_changed`."
            ),
            413: _json_error("`message_too_large` or `request_too_large`."),
            422: _json_error(
                "`invalid_request` (field locations only), "
                "`idempotency_key_reused` or a routing refusal."
            ),
            429: _json_error(
                "`quota_exceeded` or `budget_exceeded`.",
                **{"Retry-After": "Whole seconds until the exceeded window ends."},
            ),
            500: _AUTH_RESPONSES[500],
            503: {
                "description": (
                    "Authentication is unavailable, or `provider_not_configured`."
                )
            },
        },
    )
    router.add_api_route(
        "/models",
        list_models,
        methods=["GET"],
        response_model=ModelCatalog,
        tags=["models"],
        responses=_AUTH_RESPONSES,
    )
    router.add_api_route(
        "/chat/runs/{run_id}",
        get_own_run,
        methods=["GET"],
        response_model=RunStatusView,
        responses={
            **_AUTH_RESPONSES,
            404: _error_doc("No such run for the caller (`run_not_found`)."),
        },
    )
    router.add_api_route(
        "/chat/runs/{run_id}/cancel",
        cancel_own_run,
        methods=["POST"],
        status_code=status.HTTP_202_ACCEPTED,
        response_model=RunCancelView,
        responses={
            **_AUTH_RESPONSES,
            404: _error_doc("No such run for the caller (`run_not_found`)."),
        },
    )
    return router
