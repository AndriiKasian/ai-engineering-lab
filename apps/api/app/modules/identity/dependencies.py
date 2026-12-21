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

Demo principal (Block 2.5, ADR-0008 D6): ``get_demo_principal`` reads exactly one
``Authorization: Demo <token>`` header and resolves the demo session. It never
consults the identity provider, and ``get_verified_identity`` never consults demo
sessions: each scheme is accepted only by its own dependency, so a Bearer token
on a demo endpoint and a Demo token on a private endpoint are both rejected, and
there is no fallback between them. A request carries one ``Authorization``
header at most, so a request with both credentials is rejected as malformed.
Responses mirror the private ones with a ``Demo`` challenge: missing (``401``,
``Demo``), malformed (``401``, ``Demo error="invalid_request"``), unknown or
expired (``401``, ``Demo error="invalid_token"``). ``require_no_credentials``
guards the anonymous session-creation endpoint: any ``Authorization`` header
there is rejected with ``400`` instead of being ignored.
"""

import logging
from typing import Annotated, Final

from fastapi import Depends, HTTPException, Request, Security, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.security.http import HTTPBase

from app.infrastructure.database.session import get_database
from app.modules.identity.access_tokens import (
    AccessTokenVerifier,
    InvalidAccessTokenError,
    RejectionReason,
    VerifiedIdentity,
)
from app.modules.identity.demo_sessions import (
    is_well_formed_demo_token,
    resolve_demo_principal,
)
from app.modules.identity.principals import DemoPrincipal, PrivatePrincipal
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
# Documents the separate demo scheme (``Authorization: Demo <token>``) in OpenAPI;
# the header is parsed strictly below.
_demo_scheme = HTTPBase(scheme="Demo", auto_error=False, scheme_name="DemoSession")

INVALID_DEMO_SESSION_DETAIL: Final = "Invalid demo session"
UNEXPECTED_CREDENTIALS_DETAIL: Final = "Demo sessions are created without credentials"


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


def _demo_token(request: Request) -> str:
    values = request.headers.getlist("authorization")
    if not values:
        _logger.info("Demo session rejected: missing_credentials")
        raise _unauthorized(MISSING_CREDENTIALS_DETAIL, "Demo")
    scheme, separator, token = values[0].partition(" ")
    if (
        len(values) != 1
        or scheme.lower() != "demo"
        or not separator
        or not is_well_formed_demo_token(token)
    ):
        _logger.info("Demo session rejected: malformed_credentials")
        raise _unauthorized(INVALID_DEMO_SESSION_DETAIL, 'Demo error="invalid_request"')
    return token


async def get_demo_principal(
    request: Request,
    _credentials: Annotated[
        HTTPAuthorizationCredentials | None, Security(_demo_scheme)
    ],
) -> DemoPrincipal:
    """Resolve the demo session of the request (see the module documentation)."""
    token = _demo_token(request)
    async with get_database(request).session_factory() as session:
        principal = await resolve_demo_principal(session, token)
    if principal is None:
        _logger.info("Demo session rejected: unknown_or_expired")
        raise _unauthorized(INVALID_DEMO_SESSION_DETAIL, 'Demo error="invalid_token"')
    return principal


CurrentDemoPrincipal = Annotated[DemoPrincipal, Depends(get_demo_principal)]
"""Endpoint parameter type for an anonymous public demo visitor."""


CHAT_CHALLENGE: Final = "Bearer, Demo"


async def get_chat_principal(
    request: Request,
    _access_token: Annotated[
        HTTPAuthorizationCredentials | None, Security(_bearer_scheme)
    ],
    _demo_session: Annotated[
        HTTPAuthorizationCredentials | None, Security(_demo_scheme)
    ],
) -> PrivatePrincipal | DemoPrincipal:
    """Resolve a private or a demo caller on an endpoint that serves both.

    Block 3.8 (ADR-0009 D14): chat endpoints use the same paths for both kinds.
    Exactly one ``Authorization`` header is accepted, and its scheme selects the
    existing path: ``Bearer`` is verified and provisioned exactly like
    ``CurrentPrincipal`` (``401`` for invalid tokens, ``503`` when signing keys
    are unavailable); ``Demo`` is resolved exactly like ``CurrentDemoPrincipal``.
    No credentials, several ``Authorization`` headers or any other scheme are
    rejected with ``401`` and a challenge naming both schemes; nothing falls back
    from one scheme to the other.
    """
    values = request.headers.getlist("authorization")
    if not values:
        _logger.info("Chat principal rejected: missing_credentials")
        raise _unauthorized(MISSING_CREDENTIALS_DETAIL, CHAT_CHALLENGE)
    scheme = values[0].partition(" ")[0].lower()
    if len(values) != 1 or scheme not in ("bearer", "demo"):
        _logger.info("Chat principal rejected: malformed_credentials")
        raise _unauthorized(INVALID_CREDENTIALS_DETAIL, CHAT_CHALLENGE)
    if scheme == "bearer":
        identity = await get_verified_identity(request, None)
        return await get_private_principal(request, identity)
    return await get_demo_principal(request, None)


CurrentChatPrincipal = Annotated[
    PrivatePrincipal | DemoPrincipal, Depends(get_chat_principal)
]
"""Endpoint parameter type for a private user or a demo visitor (chat paths)."""


def require_no_credentials(request: Request) -> None:
    """Reject any ``Authorization`` header on an anonymous endpoint (``400``)."""
    if request.headers.getlist("authorization"):
        _logger.info("Demo session creation rejected: unexpected_credentials")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=UNEXPECTED_CREDENTIALS_DETAIL,
        )
