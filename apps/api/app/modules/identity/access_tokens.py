"""Access-token validation for the API (ADR-0008 D3, Security §5, T01).

Accepts only RFC 9068 access tokens issued by the configured Auth0 tenant for this
API:

1. **Shape:** a compact JWS (three base64url segments) of bounded length.
2. **Header**, read before any key lookup: ``alg`` must be ``RS256``; ``typ`` must
   be ``at+jwt`` (or ``application/at+jwt``), which rejects ID tokens and other
   JWTs; ``kid`` must be a short printable key ID; headers that name or embed keys
   (``jku``, ``jwk``, ``x5u``, ``x5c``) or critical extensions (``crit``) are
   rejected, never followed.
3. **Key:** only from the trusted key set of the configured issuer
   (``SigningKeySource``).
4. **Signature and registered claims** with PyJWT: RS256 only, exact issuer,
   audience (one of the ``aud`` values), ``exp`` and ``iat`` required, ``nbf``
   when present, with a small clock leeway.
5. **Claim types and contract:** ``exp``, ``iat`` and ``nbf`` are integers and
   ``exp`` is later than ``iat``; ``sub`` and ``jti`` are non-empty printable
   strings; ``client_id`` is one of the allowed SPA client IDs.

Failures raise ``InvalidAccessTokenError`` with a fixed reason code, or
``SigningKeysUnavailableError`` when the provider's keys cannot be obtained. No
exception, message or log entry carries the token, its claims or header values;
library exceptions are replaced, not chained.
"""

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Final

import jwt

from app.modules.identity.signing_keys import (
    KEY_ID_PATTERN,
    SigningKeySource,
    UnknownSigningKeyError,
)

ALGORITHM: Final = "RS256"
ACCESS_TOKEN_TYPES: Final = frozenset({"at+jwt", "application/at+jwt"})
REQUIRED_CLAIMS: Final = ("iss", "aud", "exp", "iat", "sub", "client_id", "jti")
DEFAULT_LEEWAY_SECONDS: Final = 30
MAX_TOKEN_LENGTH: Final = 8192
MAX_CLAIM_LENGTH: Final = 255
# Latest accepted NumericDate (9999-12-31T23:59:59Z); later values are malformed.
_MAX_TIMESTAMP: Final = 253_402_300_799

_COMPACT_JWS: Final = re.compile(
    r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", re.ASCII
)
# Header parameters that name or embed keys, or demand unsupported extensions.
_FORBIDDEN_HEADERS: Final = frozenset({"jku", "jwk", "x5u", "x5c", "crit"})


class RejectionReason(StrEnum):
    """Fixed, loggable reasons for rejecting an access token."""

    MALFORMED_TOKEN = "malformed_token"  # noqa: S105 - a reason code, not a secret
    UNSUPPORTED_ALGORITHM = "unsupported_algorithm"
    INVALID_TOKEN_TYPE = "invalid_token_type"  # noqa: S105 - a reason code
    UNTRUSTED_KEY_SOURCE = "untrusted_key_source"
    UNKNOWN_SIGNING_KEY = "unknown_signing_key"
    INVALID_SIGNATURE = "invalid_signature"
    INVALID_ISSUER = "invalid_issuer"
    INVALID_AUDIENCE = "invalid_audience"
    EXPIRED = "expired"
    NOT_YET_VALID = "not_yet_valid"
    INVALID_CLAIMS = "invalid_claims"
    UNAUTHORIZED_CLIENT = "unauthorized_client"


class InvalidAccessTokenError(Exception):
    """The access token is not acceptable; ``reason`` says why (safe to log)."""

    def __init__(self, reason: RejectionReason) -> None:
        super().__init__(f"Invalid access token: {reason.value}")
        self.reason = reason


@dataclass(frozen=True, slots=True)
class AccessTokenPolicy:
    """What a trusted access token must contain (configured, not token-derived)."""

    issuer: str
    audience: str
    allowed_client_ids: frozenset[str]
    leeway_seconds: int = DEFAULT_LEEWAY_SECONDS

    def __post_init__(self) -> None:
        if not self.allowed_client_ids:
            raise ValueError("At least one allowed client ID is required")


@dataclass(frozen=True, slots=True)
class VerifiedIdentity:
    """The authenticated caller, from a verified access token.

    Holds only what later authorization needs; never the token or raw claims.
    The stable external identity is the ``(issuer, subject)`` pair (ADR-0008).
    """

    issuer: str
    subject: str
    client_id: str
    token_id: str
    issued_at: datetime
    expires_at: datetime


class AccessTokenVerifier:
    """Verifies access tokens against a policy and the trusted signing keys."""

    def __init__(self, policy: AccessTokenPolicy, keys: SigningKeySource) -> None:
        self._policy = policy
        self._keys = keys

    async def verify(self, token: str) -> VerifiedIdentity:
        """Return the verified identity, or raise (see the module documentation)."""
        key_id = _checked_header_key_id(token)
        trusted = True
        try:
            key = await self._keys.get_key(key_id)
        except UnknownSigningKeyError:
            trusted = False
        if not trusted:
            raise InvalidAccessTokenError(RejectionReason.UNKNOWN_SIGNING_KEY)
        claims = self._decode(token, key)
        return self._identity(claims)

    def _decode(self, token: str, key: Any) -> dict[str, Any]:
        policy = self._policy
        reason: RejectionReason | None = None
        claims: dict[str, Any] = {}
        try:
            claims = jwt.decode(
                token,
                key=key,
                algorithms=[ALGORITHM],
                audience=policy.audience,
                issuer=policy.issuer,
                leeway=policy.leeway_seconds,
                options={"require": list(REQUIRED_CLAIMS)},
            )
        except jwt.PyJWTError as error:
            reason = _reason_for(error)
        except (TypeError, ValueError):
            # Untrusted claim shapes that the library reports as plain errors.
            reason = RejectionReason.INVALID_CLAIMS
        if reason is not None:
            raise InvalidAccessTokenError(reason)
        return claims

    def _identity(self, claims: dict[str, Any]) -> VerifiedIdentity:
        issued_at = claims["iat"]
        expires_at = claims["exp"]
        not_before = claims.get("nbf")
        if (
            not _is_integer(issued_at)
            or not _is_integer(expires_at)
            or (not_before is not None and not _is_integer(not_before))
            or expires_at <= issued_at
        ):
            raise InvalidAccessTokenError(RejectionReason.INVALID_CLAIMS)
        subject = claims["sub"]
        token_id = claims["jti"]
        client_id = claims["client_id"]
        if not (
            _is_claim_string(subject)
            and _is_claim_string(token_id)
            and isinstance(client_id, str)
        ):
            raise InvalidAccessTokenError(RejectionReason.INVALID_CLAIMS)
        if client_id not in self._policy.allowed_client_ids:
            raise InvalidAccessTokenError(RejectionReason.UNAUTHORIZED_CLIENT)
        issued = _timestamp(issued_at)
        expires = _timestamp(expires_at)
        if issued is None or expires is None:
            raise InvalidAccessTokenError(RejectionReason.INVALID_CLAIMS)
        return VerifiedIdentity(
            issuer=self._policy.issuer,
            subject=subject,
            client_id=client_id,
            token_id=token_id,
            issued_at=issued,
            expires_at=expires,
        )


def _checked_header_key_id(token: str) -> str:
    """Check the token shape and header; return the key ID to look up."""
    if len(token) > MAX_TOKEN_LENGTH or _COMPACT_JWS.fullmatch(token) is None:
        raise InvalidAccessTokenError(RejectionReason.MALFORMED_TOKEN)
    header: dict[str, Any] | None = None
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError:
        header = None
    if header is None:
        raise InvalidAccessTokenError(RejectionReason.MALFORMED_TOKEN)
    if _FORBIDDEN_HEADERS & header.keys():
        raise InvalidAccessTokenError(RejectionReason.UNTRUSTED_KEY_SOURCE)
    if header.get("alg") != ALGORITHM:
        raise InvalidAccessTokenError(RejectionReason.UNSUPPORTED_ALGORITHM)
    token_type = header.get("typ")
    if not isinstance(token_type, str) or token_type.lower() not in ACCESS_TOKEN_TYPES:
        raise InvalidAccessTokenError(RejectionReason.INVALID_TOKEN_TYPE)
    key_id = header.get("kid")
    if not isinstance(key_id, str) or KEY_ID_PATTERN.fullmatch(key_id) is None:
        raise InvalidAccessTokenError(RejectionReason.MALFORMED_TOKEN)
    return key_id


# Most specific PyJWT exceptions first: several are subclasses of others.
_REASONS: Final[tuple[tuple[type[jwt.PyJWTError], RejectionReason], ...]] = (
    (jwt.ExpiredSignatureError, RejectionReason.EXPIRED),
    (jwt.ImmatureSignatureError, RejectionReason.NOT_YET_VALID),
    (jwt.InvalidAudienceError, RejectionReason.INVALID_AUDIENCE),
    (jwt.InvalidIssuerError, RejectionReason.INVALID_ISSUER),
    (jwt.InvalidSignatureError, RejectionReason.INVALID_SIGNATURE),
    (jwt.InvalidAlgorithmError, RejectionReason.UNSUPPORTED_ALGORITHM),
    (jwt.MissingRequiredClaimError, RejectionReason.INVALID_CLAIMS),
    (jwt.InvalidIssuedAtError, RejectionReason.INVALID_CLAIMS),
    (jwt.exceptions.InvalidSubjectError, RejectionReason.INVALID_CLAIMS),
    (jwt.exceptions.InvalidJTIError, RejectionReason.INVALID_CLAIMS),
    (jwt.DecodeError, RejectionReason.MALFORMED_TOKEN),
)


def _reason_for(error: jwt.PyJWTError) -> RejectionReason:
    for error_type, reason in _REASONS:
        if isinstance(error, error_type):
            return reason
    return RejectionReason.INVALID_CLAIMS


def _is_integer(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_claim_string(value: object) -> bool:
    return (
        isinstance(value, str)
        and 0 < len(value) <= MAX_CLAIM_LENGTH
        and value.isprintable()
        and value.strip() == value
    )


def _timestamp(value: int) -> datetime | None:
    """Convert a NumericDate; ``None`` when it is outside the supported range."""
    if not 0 < value <= _MAX_TIMESTAMP:
        return None
    return datetime.fromtimestamp(value, tz=UTC)
