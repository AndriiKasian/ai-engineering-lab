"""HTTP API of the identity module (Task 2.3.3).

``GET /api/v1/me`` returns the caller's own application identity: the internal
user ID of the resolved ``PrivatePrincipal``, nothing else. The route is thin
(Engineering Standards §3.2): ``CurrentPrincipal`` authenticates the request and
runs just-in-time provisioning in its own session and transaction (Task 2.3.2);
the route only maps the principal to the response. It performs no database
access of its own and makes no authorization decision: the caller's own user
record is the only resource, and the principal *is* that resource.

Responses:

- ``200`` with ``Cache-Control: no-store``: the body identifies a user, so no
  shared or private cache may store it;
- ``401`` (with ``WWW-Authenticate``) and ``503``: unchanged authentication
  responses of ``get_verified_identity``; the database is not used;
- ``500``: a database or provisioning failure, answered by the API's sanitized
  database error boundary.

Demo sessions (Block 2.5, ADR-0008 D6): ``POST /api/v1/auth/demo-sessions``
starts an anonymous demo session and returns its token once (``201``,
``no-store``); any ``Authorization`` header there is rejected (``400``).
``GET /api/v1/auth/demo-sessions/current`` requires ``Authorization: Demo
<token>`` and returns the session's expiry. The demo endpoints carry the
``DemoSession`` security scheme, private ones the ``AccessToken`` scheme; no
endpoint accepts both.

Issuance limits (Block 2.6): creation consumes the shared, anonymous issuance
limits (per hour and per day, from the settings). When one is reached, the
endpoint answers ``429`` with ``Retry-After`` (whole seconds until the exceeded
window ends, database clock) and ``Cache-Control: no-store``; nothing is issued.
A database or audit failure answers the sanitized ``500``, also with nothing
issued (fail closed).

The router carries the ``/api/v1`` prefix itself, so the stored route paths are
the real paths. Bearer security is declared by the route's dependency only;
public routes such as ``GET /health`` are unaffected.
"""

import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any, Final

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict

from app.infrastructure.database.session import get_database
from app.modules.identity.demo_sessions import (
    create_demo_session,
    demo_issuance_limits,
)
from app.modules.identity.dependencies import (
    CurrentDemoPrincipal,
    CurrentPrincipal,
    require_no_credentials,
)
from app.modules.identity.quotas import QuotaExceededError, QuotaLimit

API_PREFIX: Final = "/api/v1"
CURRENT_USER_PATH: Final = "/me"
DEMO_SESSIONS_PATH: Final = "/auth/demo-sessions"
CURRENT_DEMO_SESSION_PATH: Final = "/auth/demo-sessions/current"
NO_STORE: Final = "no-store"


class CurrentUserResponse(BaseModel):
    """Response body of ``GET /api/v1/me``: the caller's internal user ID."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    user_id: uuid.UUID


async def get_current_user(
    principal: CurrentPrincipal, response: Response
) -> CurrentUserResponse:
    """Return the authenticated caller's application identity."""
    response.headers["Cache-Control"] = NO_STORE
    return CurrentUserResponse(user_id=principal.user_id)


_CURRENT_USER_RESPONSES: Final[dict[int | str, dict[str, Any]]] = {
    200: {
        "description": "The caller's application identity.",
        "headers": {
            "Cache-Control": {
                "description": "Always `no-store`.",
                "required": True,
                "schema": {"type": "string", "const": NO_STORE},
            }
        },
    },
    401: {
        "description": "Missing, malformed or invalid access token.",
        "headers": {
            "WWW-Authenticate": {
                "description": "Bearer challenge.",
                "required": True,
                "schema": {"type": "string"},
            }
        },
    },
    500: {"description": "Internal error, for example the database failed."},
    503: {"description": "Authentication is temporarily unavailable."},
}


class DemoSessionCreatedResponse(BaseModel):
    """Response body of ``POST /api/v1/auth/demo-sessions``.

    ``token`` is the demo credential, returned only here and only once; send it
    as ``Authorization: Demo <token>``. Keep it in memory only.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    token: str
    expires_at: datetime

    def __repr__(self) -> str:
        return f"DemoSessionCreatedResponse(expires_at={self.expires_at!r})"


class DemoSessionResponse(BaseModel):
    """Response body of ``GET /api/v1/auth/demo-sessions/current``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    expires_at: datetime


DEMO_ISSUANCE_EXCEEDED_DETAIL: Final = (
    "Too many demo sessions have been started. Try again later."
)


def _demo_session_creator(
    issuance_limits: tuple[QuotaLimit, ...],
) -> Callable[[Request, Response], Awaitable[DemoSessionCreatedResponse]]:
    async def post_demo_session(
        request: Request, response: Response
    ) -> DemoSessionCreatedResponse:
        """Start an anonymous public demo session (fixed two-hour lifetime)."""
        exceeded: QuotaExceededError | None = None
        async with get_database(request).session_factory() as session:
            try:
                issued = await create_demo_session(session, issuance_limits)
            except QuotaExceededError as error:
                exceeded = error
        if exceeded is not None:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=DEMO_ISSUANCE_EXCEEDED_DETAIL,
                headers={
                    "Retry-After": str(exceeded.retry_after),
                    "Cache-Control": NO_STORE,
                },
            )
        response.headers["Cache-Control"] = NO_STORE
        return DemoSessionCreatedResponse(
            token=issued.token, expires_at=issued.expires_at
        )

    return post_demo_session


async def get_current_demo_session(
    principal: CurrentDemoPrincipal, response: Response
) -> DemoSessionResponse:
    """Return the caller's demo session."""
    response.headers["Cache-Control"] = NO_STORE
    return DemoSessionResponse(expires_at=principal.expires_at)


def _no_store_ok(description: str) -> dict[str, Any]:
    return {
        "description": description,
        "headers": {
            "Cache-Control": {
                "description": "Always `no-store`.",
                "required": True,
                "schema": {"type": "string", "const": NO_STORE},
            }
        },
    }


_DEMO_SESSION_CREATED_RESPONSES: Final[dict[int | str, dict[str, Any]]] = {
    201: _no_store_ok("A new demo session; the token is returned only here."),
    400: {"description": "The request carried an Authorization header."},
    429: {
        "description": "A shared demo session issuance limit has been reached.",
        "headers": {
            "Retry-After": {
                "description": "Whole seconds until the exceeded limit's window ends.",
                "required": True,
                "schema": {"type": "integer", "minimum": 1},
            },
            "Cache-Control": {
                "description": "Always `no-store`.",
                "required": True,
                "schema": {"type": "string", "const": NO_STORE},
            },
        },
    },
    500: {"description": "Internal error, for example the database failed."},
}

_CURRENT_DEMO_SESSION_RESPONSES: Final[dict[int | str, dict[str, Any]]] = {
    200: _no_store_ok("The caller's demo session."),
    401: {
        "description": "Missing, malformed, unknown or expired demo session.",
        "headers": {
            "WWW-Authenticate": {
                "description": "Demo challenge.",
                "required": True,
                "schema": {"type": "string"},
            }
        },
    },
    500: {"description": "Internal error, for example the database failed."},
}


def create_identity_router(
    *, demo_sessions_per_hour: int, demo_sessions_per_day: int
) -> APIRouter:
    """Build a new router with the identity module's routes.

    A new router per application keeps every ``create_app()`` result independent
    (see ``app.api.health``). The demo issuance limits come from the settings
    (``AIEL_DEMO_ISSUANCE_LIMIT_PER_HOUR`` and ``..._PER_DAY``).
    """
    issuance_limits = demo_issuance_limits(
        per_hour=demo_sessions_per_hour, per_day=demo_sessions_per_day
    )
    router = APIRouter(prefix=API_PREFIX, tags=["identity"])
    router.add_api_route(
        CURRENT_USER_PATH,
        get_current_user,
        methods=["GET"],
        response_model=CurrentUserResponse,
        responses=_CURRENT_USER_RESPONSES,
    )
    router.add_api_route(
        DEMO_SESSIONS_PATH,
        _demo_session_creator(issuance_limits),
        methods=["POST"],
        status_code=status.HTTP_201_CREATED,
        response_model=DemoSessionCreatedResponse,
        responses=_DEMO_SESSION_CREATED_RESPONSES,
        dependencies=[Depends(require_no_credentials)],
    )
    router.add_api_route(
        CURRENT_DEMO_SESSION_PATH,
        get_current_demo_session,
        methods=["GET"],
        response_model=DemoSessionResponse,
        responses=_CURRENT_DEMO_SESSION_RESPONSES,
    )
    return router
