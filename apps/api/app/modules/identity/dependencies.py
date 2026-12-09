"""FastAPI dependencies of the identity module (its HTTP edge).

Authentication (Block 2.2):

``get_verified_identity`` reads exactly one ``Authorization: Bearer <token>``
header, verifies the token with the process's ``AccessTokenVerifier`` and returns
the ``VerifiedIdentity``. Responses use fixed bodies and never echo the token,
its claims or the reason for rejection (ADR-0008, Architecture §6.2):

- missing credentials: ``401``, ``WWW-Authenticate: Bearer``;
- malformed credentials (wrong scheme, several headers, empty token):
  ``401``, ``WWW-Authenticate: Bearer error="invalid_request"``;
- invalid token: ``401``, ``WWW-Authenticate: Bearer error="invalid_token"``;
- signing keys unavailable (identity provider failure): ``503``, distinct from
  invalid tokens.

Rejections are logged with a fixed reason code only. Authorization decisions
(``403``/``404``) belong to the modules that own the resources.

The verifier is stored on the application state by the API lifespan
(``app.main_api``), so each application instance has its own key cache.

Private principal (Task 2.3.2): ``get_private_principal`` depends on
``get_verified_identity``, so authentication completes (or the request is
rejected with the responses above) before the database is used. It then runs
just-in-time provisioning (``provisioning``) in its own short-lived session from
the process's session factory. That session is closed, and its connection
returned to the pool, before the endpoint runs; the provisioning transaction is
never part of the endpoint's unit of work. FastAPI caches the result per
request, so several consumers in one request share one provisioning. Database
failures propagate to the API's sanitized database error boundary (generic
``500``); no principal is returned.
"""

import logging
from typing import Annotated, Final

from fastapi import Depends, HTTPException, Request, Security, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.infrastructure.database.session import get_database
from app.modules.identity.access_tokens import (
    AccessTokenVerifier,
    InvalidAccessTokenError,
    RejectionReason,
    VerifiedIdentity,
)
from app.modules.identity.principals import PrivatePrincipal
from app.modules.identity.provisioning import provision_private_principal
from app.modules.identity.signing_keys import SigningKeysUnavailableError

_logger = logging.getLogger(__name__)

# Attribute of ``FastAPI.state`` that holds the verifier while the lifespan runs.
VERIFIER_STATE_ATTRIBUTE: Final = "access_token_verifier"

MISSING_CREDENTIALS_DETAIL: Final = "Not authenticated"
INVALID_CREDENTIALS_DETAIL: Final = "Invalid access token"
UNAVAILABLE_DETAIL: Final = "Authentication is temporarily unavailable"

# Documents the bearer scheme in OpenAPI for routes that use the dependency. Its
# own parsing is not used: the header is parsed strictly below.
_bearer_scheme = HTTPBearer(auto_error=False, scheme_name="AccessToken")


def get_access_token_verifier(request: Request) -> AccessTokenVerifier:
    """Return the verifier of the application serving this request."""
    verifier = getattr(request.app.state, VERIFIER_STATE_ATTRIBUTE, None)
    if not isinstance(verifier, AccessTokenVerifier):
        raise RuntimeError(
            "Authentication is not initialized: the application lifespan is not running"
        )
    return verifier


def _unauthorized(detail: str, challenge: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": challenge},
    )


def _bearer_token(request: Request) -> str:
    values = request.headers.getlist("authorization")
    if not values:
        _logger.info("Access token rejected: missing_credentials")
        raise _unauthorized(MISSING_CREDENTIALS_DETAIL, "Bearer")
    scheme, separator, token = values[0].partition(" ")
    if (
        len(values) != 1
        or scheme.lower() != "bearer"
        or not separator
        or not token
        or token != token.strip()
        or " " in token
    ):
        _logger.info("Access token rejected: malformed_credentials")
        raise _unauthorized(
            INVALID_CREDENTIALS_DETAIL, 'Bearer error="invalid_request"'
        )
    return token


async def get_verified_identity(
    request: Request,
    _credentials: Annotated[
        HTTPAuthorizationCredentials | None, Security(_bearer_scheme)
    ],
) -> VerifiedIdentity:
    """Authenticate the request (see the module documentation)."""
    verifier = get_access_token_verifier(request)
    token = _bearer_token(request)
    reason: RejectionReason | None = None
    try:
        return await verifier.verify(token)
    except InvalidAccessTokenError as error:
        reason = error.reason
    except SigningKeysUnavailableError:
        reason = None
    # Raised outside the ``except`` blocks: no chained exception refers to the
    # token or to library errors.
    if reason is None:
        _logger.warning("Access token not verified: signing_keys_unavailable")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=UNAVAILABLE_DETAIL,
        )
    _logger.info("Access token rejected: %s", reason.value)
    raise _unauthorized(INVALID_CREDENTIALS_DETAIL, 'Bearer error="invalid_token"')


CurrentIdentity = Annotated[VerifiedIdentity, Depends(get_verified_identity)]
"""Endpoint parameter type for an authenticated caller."""


async def get_private_principal(
    request: Request, identity: CurrentIdentity
) -> PrivatePrincipal:
    """Resolve the authenticated caller into a private principal (see above)."""
    async with get_database(request).session_factory() as session:
        return await provision_private_principal(session, identity)


CurrentPrincipal = Annotated[PrivatePrincipal, Depends(get_private_principal)]
"""Endpoint parameter type for an authenticated private user."""
