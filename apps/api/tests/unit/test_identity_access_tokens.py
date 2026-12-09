"""Access-token validation (ADR-0008 D3, Security T01): positive and negative cases.

Tokens are signed with synthetic RSA keys and checked against a synthetic key set
served through ``httpx.MockTransport``. Each rejection must carry its fixed reason
and nothing from the token.
"""

import dataclasses
import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
import pytest_asyncio
from jwt.algorithms import get_default_algorithms

from app.modules.identity.access_tokens import (
    REQUIRED_CLAIMS,
    AccessTokenPolicy,
    AccessTokenVerifier,
    InvalidAccessTokenError,
    RejectionReason,
    VerifiedIdentity,
)
from app.modules.identity.signing_keys import (
    SigningKeySource,
    SigningKeysUnavailableError,
)
from tests.support.identity import (
    OMIT,
    SYNTHETIC_AUDIENCE,
    SYNTHETIC_CLIENT_ID,
    SYNTHETIC_ISSUER,
    SYNTHETIC_KEY_SET_URL,
    KeySetServer,
    b64url,
    key_set,
    public_jwk,
    rsa_private_key,
    serving,
    sign,
    unsigned_token,
    valid_claims,
)

KEY_SET = key_set(public_jwk("key-1"), public_jwk("key-2"))


@pytest.fixture
def server() -> KeySetServer:
    return KeySetServer(serving(KEY_SET))


@pytest_asyncio.fixture
async def verifier(server: KeySetServer) -> AsyncIterator[AccessTokenVerifier]:
    async with httpx.AsyncClient(transport=server.transport()) as client:
        keys = SigningKeySource(url=SYNTHETIC_KEY_SET_URL, http_client=client)
        policy = AccessTokenPolicy(
            issuer=SYNTHETIC_ISSUER,
            audience=SYNTHETIC_AUDIENCE,
            allowed_client_ids=frozenset({SYNTHETIC_CLIENT_ID}),
        )
        yield AccessTokenVerifier(policy, keys)


async def _rejected(verifier: AccessTokenVerifier, token: str) -> RejectionReason:
    with pytest.raises(InvalidAccessTokenError) as raised:
        await verifier.verify(token)
    error = raised.value
    # Nothing from the token, and no chained library exception.
    assert error.__cause__ is None
    assert error.__context__ is None
    if token:
        assert token not in str(error)
        assert token not in repr(error)
    return error.reason


# --- valid tokens -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_valid_rfc9068_access_token(verifier: AccessTokenVerifier) -> None:
    claims = valid_claims()

    identity = await verifier.verify(sign(claims))

    assert identity == VerifiedIdentity(
        issuer=SYNTHETIC_ISSUER,
        subject="auth0|synthetic-user-1",
        client_id=SYNTHETIC_CLIENT_ID,
        token_id=claims["jti"],
        issued_at=datetime.fromtimestamp(claims["iat"], tz=UTC),
        expires_at=datetime.fromtimestamp(claims["exp"], tz=UTC),
    )


@pytest.mark.asyncio
async def test_verified_identity_is_immutable(verifier: AccessTokenVerifier) -> None:
    identity = await verifier.verify(sign(valid_claims()))

    with pytest.raises(dataclasses.FrozenInstanceError):
        identity.subject = "auth0|someone-else"  # type: ignore[misc]


@pytest.mark.parametrize(
    "overrides",
    [
        {"aud": SYNTHETIC_AUDIENCE},
        {"nbf": int(time.time()) - 60},
        {"scope": OMIT},
        # Expired 10 s ago: within the clock leeway.
        {"iat": int(time.time()) - 910, "exp": int(time.time()) - 10},
    ],
    ids=["audience-string", "past-nbf", "no-scope", "expired-within-leeway"],
)
@pytest.mark.asyncio
async def test_valid_token_variants(
    verifier: AccessTokenVerifier, overrides: dict[str, Any]
) -> None:
    identity = await verifier.verify(sign(valid_claims(**overrides)))

    assert identity.subject == "auth0|synthetic-user-1"


@pytest.mark.parametrize("token_type", ["at+jwt", "AT+JWT", "application/at+jwt"])
@pytest.mark.asyncio
async def test_access_token_type_spellings(
    verifier: AccessTokenVerifier, token_type: str
) -> None:
    token = sign(valid_claims(), headers={"typ": token_type})

    assert (await verifier.verify(token)).client_id == SYNTHETIC_CLIENT_ID


@pytest.mark.asyncio
async def test_token_signed_with_the_second_published_key(
    verifier: AccessTokenVerifier,
) -> None:
    identity = await verifier.verify(sign(valid_claims(), key="key-2"))

    assert identity.subject == "auth0|synthetic-user-1"


# --- malformed tokens --------------------------------------------------------------


@pytest.mark.parametrize(
    "token",
    [
        "",
        "abc",
        "a.b",
        "a.b.c.d",
        "a.b.c.d.e",
        "a..c",
        "a b.c.d",
        "a.b.c=",
        "%%%.b.c",
        f"{b64url(b'not json')}.{b64url(b'{}')}.{b64url(b'x')}",
        f"{b64url(b'[1]')}.{b64url(b'{}')}.{b64url(b'x')}",
        "x" * 8193,
    ],
    ids=[
        "empty",
        "one-segment",
        "two-segments",
        "four-segments",
        "jwe-shape",
        "empty-segment",
        "space",
        "padding",
        "non-base64url",
        "header-not-json",
        "header-not-object",
        "too-long",
    ],
)
@pytest.mark.asyncio
async def test_malformed_tokens(verifier: AccessTokenVerifier, token: str) -> None:
    assert await _rejected(verifier, token) is RejectionReason.MALFORMED_TOKEN


@pytest.mark.asyncio
async def test_oversized_valid_token_is_rejected_before_any_key_lookup(
    verifier: AccessTokenVerifier, server: KeySetServer
) -> None:
    token = sign(valid_claims(padding="x" * 8192))

    assert await _rejected(verifier, token) is RejectionReason.MALFORMED_TOKEN
    assert server.requests == []


@pytest.mark.asyncio
async def test_malformed_payload(verifier: AccessTokenVerifier) -> None:
    header = b64url(b'{"alg":"RS256","typ":"at+jwt","kid":"key-1"}')
    token = f"{header}.{b64url(b'not json')}.{b64url(b'x')}"

    assert await _rejected(verifier, token) in {
        RejectionReason.MALFORMED_TOKEN,
        RejectionReason.INVALID_SIGNATURE,
    }


@pytest.mark.parametrize("payload", [b"[1]", b'"claims"', b"null", b"1"])
@pytest.mark.asyncio
async def test_signed_payload_that_is_not_an_object(
    verifier: AccessTokenVerifier, payload: bytes
) -> None:
    header = b64url(b'{"alg":"RS256","typ":"at+jwt","kid":"key-1"}')
    signing_input = f"{header}.{b64url(payload)}".encode("ascii")
    signature = get_default_algorithms()["RS256"].sign(
        signing_input, rsa_private_key("key-1")
    )
    token = f"{signing_input.decode('ascii')}.{b64url(signature)}"

    assert await _rejected(verifier, token) is RejectionReason.MALFORMED_TOKEN


# --- algorithm, type and key source -------------------------------------------------


@pytest.mark.asyncio
async def test_symmetric_algorithm_confusion_is_rejected(
    verifier: AccessTokenVerifier, server: KeySetServer
) -> None:
    token = sign(valid_claims(), algorithm="HS256", key_id="key-1")

    assert await _rejected(verifier, token) is RejectionReason.UNSUPPORTED_ALGORITHM
    assert server.requests == []


@pytest.mark.parametrize("algorithm", ["RS384", "RS512", "PS256"])
@pytest.mark.asyncio
async def test_other_asymmetric_algorithms_are_rejected(
    verifier: AccessTokenVerifier, algorithm: str
) -> None:
    token = sign(valid_claims(), algorithm=algorithm)

    assert await _rejected(verifier, token) is RejectionReason.UNSUPPORTED_ALGORITHM


@pytest.mark.parametrize("algorithm", ["none", "None", "", None])
@pytest.mark.asyncio
async def test_unsigned_tokens_are_rejected(
    verifier: AccessTokenVerifier, algorithm: str | None
) -> None:
    token = unsigned_token(
        {"alg": algorithm, "typ": "at+jwt", "kid": "key-1"}, valid_claims()
    )

    assert await _rejected(verifier, token) is RejectionReason.UNSUPPORTED_ALGORITHM


@pytest.mark.asyncio
async def test_unsigned_token_without_signature_segment_is_malformed(
    verifier: AccessTokenVerifier,
) -> None:
    header = b64url(b'{"alg":"none","typ":"at+jwt","kid":"key-1"}')
    token = f"{header}.{b64url(b'{}')}."

    assert await _rejected(verifier, token) is RejectionReason.MALFORMED_TOKEN


@pytest.mark.parametrize(
    "token_type", ["JWT", "jwt", "at+JWT ", "application/jwt", "", 1, OMIT]
)
@pytest.mark.asyncio
async def test_wrong_token_types_are_rejected(
    verifier: AccessTokenVerifier, token_type: Any
) -> None:
    token = sign(valid_claims(), headers={"typ": token_type})

    assert await _rejected(verifier, token) is RejectionReason.INVALID_TOKEN_TYPE


@pytest.mark.asyncio
async def test_id_token_is_rejected(verifier: AccessTokenVerifier) -> None:
    """An ID token: ``typ: JWT``, audience = client ID, no ``client_id`` claim."""
    claims = valid_claims(
        aud=SYNTHETIC_CLIENT_ID,
        client_id=OMIT,
        jti=OMIT,
        nonce="synthetic-nonce",
        email="user@example.com",
    )

    token = sign(claims, headers={"typ": "JWT"})

    assert await _rejected(verifier, token) is RejectionReason.INVALID_TOKEN_TYPE


@pytest.mark.asyncio
async def test_id_token_with_access_token_type_is_still_rejected(
    verifier: AccessTokenVerifier,
) -> None:
    """Defense in depth: its audience is the client ID, not the API."""
    claims = valid_claims(aud=SYNTHETIC_CLIENT_ID)

    assert await _rejected(verifier, sign(claims)) is RejectionReason.INVALID_AUDIENCE


@pytest.mark.parametrize(
    "headers",
    [
        {"jku": "https://attacker.example/jwks.json"},
        {"x5u": "https://attacker.example/cert.pem"},
        {"jwk": {"kty": "RSA", "n": "AQAB", "e": "AQAB"}},
        {"x5c": ["c3ludGhldGlj"]},
        {"crit": ["exp"]},
    ],
    ids=["jku", "x5u", "jwk", "x5c", "crit"],
)
@pytest.mark.asyncio
async def test_token_supplied_key_sources_are_rejected_and_never_fetched(
    verifier: AccessTokenVerifier, server: KeySetServer, headers: dict[str, Any]
) -> None:
    token = sign(valid_claims(), headers=headers)

    # PyJWT itself refuses some ``crit`` values while reading the header.
    assert await _rejected(verifier, token) in {
        RejectionReason.UNTRUSTED_KEY_SOURCE,
        RejectionReason.MALFORMED_TOKEN,
    }
    assert server.requests == []


@pytest.mark.parametrize(
    "key_id", [OMIT, "", "key 1", "k" * 129, 7, ["key-1"], "key-é"]
)
@pytest.mark.asyncio
async def test_invalid_key_ids_are_malformed(
    verifier: AccessTokenVerifier, server: KeySetServer, key_id: Any
) -> None:
    token = sign(valid_claims(), headers={"kid": key_id})

    assert await _rejected(verifier, token) is RejectionReason.MALFORMED_TOKEN
    assert server.requests == []


@pytest.mark.asyncio
async def test_unknown_signing_key_is_rejected(verifier: AccessTokenVerifier) -> None:
    token = sign(valid_claims(), key="untrusted-key")

    assert await _rejected(verifier, token) is RejectionReason.UNKNOWN_SIGNING_KEY


@pytest.mark.asyncio
async def test_signature_by_another_key_is_rejected(
    verifier: AccessTokenVerifier,
) -> None:
    token = sign(valid_claims(), key="untrusted-key", key_id="key-1")

    assert await _rejected(verifier, token) is RejectionReason.INVALID_SIGNATURE


@pytest.mark.asyncio
async def test_tampered_payload_is_rejected(verifier: AccessTokenVerifier) -> None:
    header, _, signature = sign(valid_claims()).split(".")
    forged = b64url(
        b'{"iss":"https://aiel-test-tenant.auth.example/","sub":"auth0|admin"}'
    )

    token = f"{header}.{forged}.{signature}"

    assert await _rejected(verifier, token) is RejectionReason.INVALID_SIGNATURE


# --- issuer, audience and client ------------------------------------------------------


@pytest.mark.parametrize(
    "issuer",
    [
        "https://attacker.example/",
        SYNTHETIC_ISSUER.rstrip("/"),
        SYNTHETIC_ISSUER.upper(),
        f"{SYNTHETIC_ISSUER} ",
        "",
        [SYNTHETIC_ISSUER],
    ],
)
@pytest.mark.asyncio
async def test_wrong_issuer_is_rejected(
    verifier: AccessTokenVerifier, issuer: Any
) -> None:
    reason = await _rejected(verifier, sign(valid_claims(iss=issuer)))

    assert reason in {RejectionReason.INVALID_ISSUER, RejectionReason.INVALID_CLAIMS}


@pytest.mark.parametrize(
    "audience",
    [
        "https://other-api.example",
        ["https://other-api.example", f"{SYNTHETIC_ISSUER}userinfo"],
        [],
        f"{SYNTHETIC_AUDIENCE}/",
        SYNTHETIC_CLIENT_ID,
        [7],
    ],
)
@pytest.mark.asyncio
async def test_wrong_audience_is_rejected(
    verifier: AccessTokenVerifier, audience: Any
) -> None:
    reason = await _rejected(verifier, sign(valid_claims(aud=audience)))

    assert reason in {RejectionReason.INVALID_AUDIENCE, RejectionReason.INVALID_CLAIMS}


@pytest.mark.parametrize(
    "client_id",
    [
        "OtherSpaClient",
        "",
        SYNTHETIC_CLIENT_ID.lower(),
        f" {SYNTHETIC_CLIENT_ID}",
        f"{SYNTHETIC_CLIENT_ID}\n",
    ],
)
@pytest.mark.asyncio
async def test_unauthorized_client_is_rejected(
    verifier: AccessTokenVerifier, client_id: str
) -> None:
    token = sign(valid_claims(client_id=client_id))

    assert await _rejected(verifier, token) is RejectionReason.UNAUTHORIZED_CLIENT


# --- required claims and their types --------------------------------------------------


@pytest.mark.parametrize("claim", REQUIRED_CLAIMS)
@pytest.mark.asyncio
async def test_missing_required_claim_is_rejected(
    verifier: AccessTokenVerifier, claim: str
) -> None:
    token = sign(valid_claims(**{claim: OMIT}))

    assert await _rejected(verifier, token) is RejectionReason.INVALID_CLAIMS


@pytest.mark.parametrize(
    "overrides",
    [
        {"sub": ""},
        {"sub": " auth0|padded"},
        {"sub": "auth0|line\nbreak"},
        {"sub": "s" * 256},
        {"sub": 42},
        {"jti": ""},
        {"jti": 42},
        {"client_id": 42},
        {"client_id": [SYNTHETIC_CLIENT_ID]},
        {"client_id": None},
        {"client_id": {"id": SYNTHETIC_CLIENT_ID}},
        {"iat": str(int(time.time()))},
        {"iat": time.time()},
        {"iat": True},
        {"exp": float(int(time.time()) + 900)},
        {"nbf": float(int(time.time()) - 60)},
        {"exp": 10**13},
        {"iat": -1},
    ],
    ids=[
        "empty-subject",
        "padded-subject",
        "control-character-subject",
        "long-subject",
        "numeric-subject",
        "empty-jti",
        "numeric-jti",
        "numeric-client-id",
        "list-client-id",
        "null-client-id",
        "object-client-id",
        "string-iat",
        "float-iat",
        "boolean-iat",
        "float-exp",
        "float-nbf",
        "exp-beyond-range",
        "negative-iat",
    ],
)
@pytest.mark.asyncio
async def test_invalid_claim_values_are_rejected(
    verifier: AccessTokenVerifier, overrides: dict[str, Any]
) -> None:
    token = sign(valid_claims(**overrides))

    assert await _rejected(verifier, token) is RejectionReason.INVALID_CLAIMS


@pytest.mark.parametrize("claim", ["exp", "iat", "nbf"])
@pytest.mark.parametrize(
    "kind", ["true", "false", "float", "integral-float", "numeric-string"]
)
@pytest.mark.asyncio
async def test_temporal_claims_must_be_json_integers(
    verifier: AccessTokenVerifier, claim: str, kind: str
) -> None:
    """Booleans, floats and numeric strings are rejected, even when PyJWT's own
    ``int()`` conversion would accept them."""
    base = {"exp": int(time.time()) + 900, "iat": int(time.time()), "nbf": 0}
    value = {
        "true": True,
        "false": False,
        "float": base[claim] + 0.5,
        "integral-float": float(base[claim]),
        "numeric-string": str(base[claim]),
    }[kind]

    reason = await _rejected(verifier, sign(valid_claims(**{claim: value})))

    assert reason in {
        RejectionReason.INVALID_CLAIMS,
        RejectionReason.EXPIRED,
        RejectionReason.MALFORMED_TOKEN,
    }


@pytest.mark.parametrize("value", ["soon", None, {"t": 1}])
@pytest.mark.asyncio
async def test_non_numeric_temporal_claims_are_rejected(
    verifier: AccessTokenVerifier, value: Any
) -> None:
    for claim in ("exp", "iat", "nbf"):
        token = sign(valid_claims(**{claim: value}))
        reason = await _rejected(verifier, token)
        assert reason in {
            RejectionReason.INVALID_CLAIMS,
            RejectionReason.MALFORMED_TOKEN,
        }, claim


# --- time ----------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_expired_token_is_rejected(verifier: AccessTokenVerifier) -> None:
    now = int(time.time())
    token = sign(valid_claims(iat=now - 1000, exp=now - 31))

    assert await _rejected(verifier, token) is RejectionReason.EXPIRED


@pytest.mark.parametrize(
    "overrides",
    [
        {"iat": int(time.time()) + 120, "exp": int(time.time()) + 1020},
        {"nbf": int(time.time()) + 120},
    ],
    ids=["future-iat", "future-nbf"],
)
@pytest.mark.asyncio
async def test_not_yet_valid_token_is_rejected(
    verifier: AccessTokenVerifier, overrides: dict[str, Any]
) -> None:
    token = sign(valid_claims(**overrides))

    assert await _rejected(verifier, token) is RejectionReason.NOT_YET_VALID


@pytest.mark.asyncio
async def test_expiry_not_after_issue_is_rejected(
    verifier: AccessTokenVerifier,
) -> None:
    now = int(time.time())
    token = sign(valid_claims(iat=now, exp=now))

    assert await _rejected(verifier, token) is RejectionReason.INVALID_CLAIMS


# --- provider availability ------------------------------------------------------------


@pytest.mark.asyncio
async def test_unavailable_keys_are_distinct_from_invalid_tokens() -> None:
    server = KeySetServer(lambda request: httpx.Response(503))
    async with httpx.AsyncClient(transport=server.transport()) as client:
        verifier = AccessTokenVerifier(
            AccessTokenPolicy(
                issuer=SYNTHETIC_ISSUER,
                audience=SYNTHETIC_AUDIENCE,
                allowed_client_ids=frozenset({SYNTHETIC_CLIENT_ID}),
            ),
            SigningKeySource(url=SYNTHETIC_KEY_SET_URL, http_client=client),
        )
        with pytest.raises(SigningKeysUnavailableError):
            await verifier.verify(sign(valid_claims()))


def test_policy_requires_an_allowed_client() -> None:
    with pytest.raises(ValueError, match="client ID"):
        AccessTokenPolicy(
            issuer=SYNTHETIC_ISSUER,
            audience=SYNTHETIC_AUDIENCE,
            allowed_client_ids=frozenset(),
        )
