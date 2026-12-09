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

The router carries the ``/api/v1`` prefix itself, so the stored route paths are
the real paths. Bearer security is declared by the route's dependency only;
public routes such as ``GET /health`` are unaffected.
"""

import uuid
from typing import Any, Final

from fastapi import APIRouter, Response
from pydantic import BaseModel, ConfigDict

from app.modules.identity.dependencies import CurrentPrincipal

API_PREFIX: Final = "/api/v1"
CURRENT_USER_PATH: Final = "/me"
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


def create_identity_router() -> APIRouter:
    """Build a new router with the identity module's routes.

    A new router per application keeps every ``create_app()`` result independent
    (see ``app.api.health``).
    """
    router = APIRouter(prefix=API_PREFIX, tags=["identity"])
    router.add_api_route(
        CURRENT_USER_PATH,
        get_current_user,
        methods=["GET"],
        response_model=CurrentUserResponse,
        responses=_CURRENT_USER_RESPONSES,
    )
    return router
