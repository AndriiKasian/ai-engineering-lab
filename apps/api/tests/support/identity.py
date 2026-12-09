"""Synthetic identity-provider fixtures: configuration, RSA keys, tokens, key sets.

Everything here is generated for tests (ADR-0008): no hosted Auth0 tenant, real
credential or network access. The issuer and audience use the reserved
``.example`` domain.
"""

import base64
import json
import time
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from functools import cache
from typing import Any, TypedDict

import httpx
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from jwt.algorithms import RSAAlgorithm, get_default_algorithms

SYNTHETIC_ISSUER = "https://aiel-test-tenant.auth.example/"
SYNTHETIC_AUDIENCE = "https://api.ai-engineering-lab.example"
SYNTHETIC_CLIENT_ID = "SyntheticSpaClient0001"
SYNTHETIC_KEY_SET_URL = f"{SYNTHETIC_ISSUER}.well-known/jwks.json"


class AuthSettings(TypedDict):
    """Typed ``Settings`` keyword arguments, so ``**AUTH_SETTINGS`` type-checks."""

    auth_issuer: str
    auth_audience: str
    auth_client_id: str


# ``Settings`` field values and the equivalent environment variables.
AUTH_SETTINGS: AuthSettings = {
    "auth_issuer": SYNTHETIC_ISSUER,
    "auth_audience": SYNTHETIC_AUDIENCE,
    "auth_client_id": SYNTHETIC_CLIENT_ID,
}
AUTH_ENVIRONMENT: dict[str, str] = {
    "AIEL_AUTH_ISSUER": SYNTHETIC_ISSUER,
    "AIEL_AUTH_AUDIENCE": SYNTHETIC_AUDIENCE,
    "AIEL_AUTH_CLIENT_ID": SYNTHETIC_CLIENT_ID,
}


_OMIT: Any = object()
OMIT: Any = _OMIT
"""Claim or header value that removes the entry."""


def rsa_private_key(name: str, bits: int = 2048) -> rsa.RSAPrivateKey:
    """Return a synthetic RSA key, generated once per test session, name and size."""
    return _rsa_private_key(name, bits)


@cache
def _rsa_private_key(name: str, bits: int) -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=bits)


def public_jwk(
    name: str, key_id: str | None = None, bits: int = 2048, **members: Any
) -> dict[str, Any]:
    """Return the public JWK of a synthetic key, as an identity provider lists it."""
    jwk: dict[str, Any] = RSAAlgorithm.to_jwk(
        rsa_private_key(name, bits).public_key(), as_dict=True
    )
    jwk.update({"kid": key_id or name, "use": "sig", "alg": "RS256"})
    jwk.update(members)
    return jwk


def key_set(*jwks: Mapping[str, Any]) -> dict[str, Any]:
    return {"keys": [dict(jwk) for jwk in jwks]}


def valid_claims(**overrides: Any) -> dict[str, Any]:
    """Claims of an RFC 9068 access token for the synthetic API and SPA."""
    now = int(time.time())
    claims: dict[str, Any] = {
        "iss": SYNTHETIC_ISSUER,
        "sub": "auth0|synthetic-user-1",
        "aud": [SYNTHETIC_AUDIENCE, f"{SYNTHETIC_ISSUER}userinfo"],
        "iat": now,
        "exp": now + 900,
        "client_id": SYNTHETIC_CLIENT_ID,
        "jti": uuid.uuid4().hex,
        "scope": "openid profile email",
    }
    claims.update(overrides)
    return {name: value for name, value in claims.items() if value is not _OMIT}


def sign(
    claims: Mapping[str, Any],
    *,
    key: str = "key-1",
    key_id: Any = None,
    algorithm: str = "RS256",
    headers: Mapping[str, Any] | None = None,
) -> str:
    """Sign claims with a synthetic key; the header defaults to an RFC 9068 token.

    The JWS is assembled here, not with ``jwt.encode``, so that tests can sign
    headers and claims that PyJWT's encoder would refuse (wrong types, unknown
    parameters).
    """
    header: dict[str, Any] = {"alg": algorithm, "typ": "at+jwt"}
    header["kid"] = key if key_id is None else key_id
    header.update(headers or {})
    header = {name: value for name, value in header.items() if value is not _OMIT}
    signing_input = ".".join(
        (
            b64url(json.dumps(header).encode()),
            b64url(json.dumps(dict(claims)).encode()),
        )
    ).encode("ascii")
    implementation = get_default_algorithms()[algorithm]
    signing_key: Any = rsa_private_key(key)
    if algorithm.startswith("HS"):
        # Algorithm confusion: the public key's PEM used as an HMAC secret.
        signing_key = (
            rsa_private_key(key)
            .public_key()
            .public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo)
        )
    signature = implementation.sign(signing_input, signing_key)
    return f"{signing_input.decode('ascii')}.{b64url(signature)}"


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def unsigned_token(header: Mapping[str, Any], claims: Mapping[str, Any]) -> str:
    """Build a token with an arbitrary header and an empty-ish signature segment."""
    return ".".join(
        (
            b64url(json.dumps(dict(header)).encode()),
            b64url(json.dumps(dict(claims)).encode()),
            b64url(b"not-a-signature"),
        )
    )


@dataclass
class KeySetServer:
    """A controlled key-set endpoint for ``httpx.MockTransport``.

    ``responder`` builds each response (or awaitable response); ``requests``
    records the fetches.
    """

    responder: Callable[[httpx.Request], Any]
    requests: list[httpx.Request] = field(default_factory=list)

    def handle(self, request: httpx.Request) -> Any:
        self.requests.append(request)
        return self.responder(request)

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)


def serving(document: Any) -> Callable[[httpx.Request], httpx.Response]:
    def respond(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=document)

    return respond
