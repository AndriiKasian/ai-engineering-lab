"""Construction of the access-token verifier for an API process (ADR-0008).

Used by the composition root (``app.main_api``). The HTTP client for the key set
is dedicated to the identity provider: no redirects, no proxy or certificate
settings taken from the process environment (``trust_env=False``), TLS
verification on, and bounded timeouts.
"""

from typing import Final

import httpx

from app.modules.identity.access_tokens import AccessTokenPolicy, AccessTokenVerifier
from app.modules.identity.signing_keys import (
    DEFAULT_FETCH_TIMEOUT_SECONDS,
    SigningKeySource,
    key_set_url,
)

CONNECT_TIMEOUT_SECONDS: Final = 3.0

_MISSING_CONFIGURATION: Final = (
    "Authentication is not configured: AIEL_AUTH_ISSUER, AIEL_AUTH_AUDIENCE and "
    "AIEL_AUTH_CLIENT_ID are required to start the API server"
)


class IdentityConfigurationError(RuntimeError):
    """The API cannot authenticate requests with the given configuration."""


def create_key_set_http_client(
    transport: httpx.AsyncBaseTransport | None = None,
) -> httpx.AsyncClient:
    """Return the HTTP client used only for the identity provider's key set.

    ``transport`` replaces the network in tests; production passes ``None``.
    """
    return httpx.AsyncClient(
        transport=transport,
        timeout=httpx.Timeout(
            DEFAULT_FETCH_TIMEOUT_SECONDS, connect=CONNECT_TIMEOUT_SECONDS
        ),
        follow_redirects=False,
        trust_env=False,
    )


def create_access_token_verifier(
    *,
    issuer: str | None,
    audience: str | None,
    client_id: str | None,
    http_client: httpx.AsyncClient,
) -> AccessTokenVerifier:
    """Build the verifier from validated settings; all three values are required.

    The key-set URL is derived from the configured issuer only.
    """
    if issuer is None or audience is None or client_id is None:
        raise IdentityConfigurationError(_MISSING_CONFIGURATION)
    policy = AccessTokenPolicy(
        issuer=issuer, audience=audience, allowed_client_ids=frozenset({client_id})
    )
    keys = SigningKeySource(url=key_set_url(issuer), http_client=http_client)
    return AccessTokenVerifier(policy, keys)
