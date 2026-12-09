"""Trusted signing keys of the identity provider, fetched and cached (ADR-0008 D5).

Keys come only from the key-set URL derived from the configured issuer
(``https://<issuer host>/.well-known/jwks.json``), never from a URL or key named
in a token. The cache is bounded in time and size:

- **TTL:** a key set is used for ``ttl`` seconds after it was fetched (10 minutes).
  An expired key set is never used again, also not when a refresh fails: the
  request then fails with ``SigningKeysUnavailableError``.
- **Unknown key:** a key ID missing from a fresh key set triggers a refresh at most
  once per ``unknown_key_cooldown`` (30 seconds, counted from the last fetch
  attempt); within the cooldown the key is not trusted (``UnknownSigningKeyError``).
- **Single flight:** one fetch at a time. Requests that waited for a fetch share
  its outcome instead of fetching again.
- **Failure backoff:** after a failed fetch, no new fetch starts for
  ``failure_backoff`` seconds, so an unavailable provider is not hammered.
- **Bounds:** total fetch time, response size, number of keys and key-ID length;
  redirects are not followed.

Accepted keys: RSA signing keys (``use`` absent or ``sig``, ``alg`` absent or
``RS256``) of at least 2048 bits, public parts only. Other key types are ignored;
a key set with private key material, duplicate or invalid key IDs, malformed keys
or no usable key is rejected as a whole.

Diagnostics name only a fixed failure category: never response content or key
IDs.
"""

import asyncio
import json
import logging
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Any, Final

import httpx
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey
from jwt.algorithms import RSAAlgorithm

_logger = logging.getLogger(__name__)

KEY_SET_PATH: Final = ".well-known/jwks.json"

DEFAULT_TTL_SECONDS: Final = 600.0
DEFAULT_UNKNOWN_KEY_COOLDOWN_SECONDS: Final = 30.0
DEFAULT_FAILURE_BACKOFF_SECONDS: Final = 5.0
DEFAULT_FETCH_TIMEOUT_SECONDS: Final = 5.0
DEFAULT_MAX_RESPONSE_BYTES: Final = 64 * 1024
DEFAULT_MAX_KEYS: Final = 16
MIN_RSA_KEY_BITS: Final = 2048

# Key IDs accepted from tokens and key sets: short, printable ASCII without spaces.
KEY_ID_PATTERN: Final = re.compile(r"[\x21-\x7e]{1,128}", re.ASCII)

# JWK members that carry private RSA key material (RFC 7518 §6.3.2).
_PRIVATE_MEMBERS: Final = frozenset({"d", "p", "q", "dp", "dq", "qi", "oth"})


class SigningKeysUnavailableError(Exception):
    """The trusted signing keys cannot be obtained (identity provider failure)."""

    def __init__(self) -> None:
        super().__init__("The identity provider's signing keys are unavailable")


class UnknownSigningKeyError(Exception):
    """The token names a key that is not in the trusted key set."""

    def __init__(self) -> None:
        super().__init__("The signing key is not trusted")


class FetchFailure(StrEnum):
    """Fixed categories for failed key-set fetches (safe to log)."""

    TIMEOUT = "timeout"
    TRANSPORT = "transport_error"
    HTTP_STATUS = "unexpected_http_status"
    TOO_LARGE = "response_too_large"
    MALFORMED = "malformed_key_set"


class _FetchError(Exception):
    def __init__(self, failure: FetchFailure) -> None:
        super().__init__(failure.value)
        self.failure = failure


@dataclass(frozen=True, slots=True)
class _KeySet:
    keys: Mapping[str, RSAPublicKey]
    fetched_at: float


def key_set_url(issuer: str) -> str:
    """Return the trusted key-set URL of a validated ``https://<host>/`` issuer."""
    return f"{issuer}{KEY_SET_PATH}"


def parse_key_set(document: object, *, max_keys: int) -> dict[str, RSAPublicKey]:
    """Return the usable RSA signing keys of a key-set document, by key ID.

    Raises ``ValueError`` (with a fixed message) when the document is rejected.
    """
    if not isinstance(document, dict):
        raise ValueError("key set is not an object")
    entries = document.get("keys")
    if not isinstance(entries, list) or not 1 <= len(entries) <= max_keys:
        raise ValueError("key set has no key list of the permitted size")
    keys: dict[str, RSAPublicKey] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("key is not an object")
        if _PRIVATE_MEMBERS & entry.keys():
            raise ValueError("key set contains private key material")
        if (
            entry.get("kty") != "RSA"
            or entry.get("use", "sig") != "sig"
            or entry.get("alg", "RS256") != "RS256"
        ):
            continue  # not an RS256 signing key: ignored
        key_id = entry.get("kid")
        if not isinstance(key_id, str) or KEY_ID_PATTERN.fullmatch(key_id) is None:
            raise ValueError("key has no valid key ID")
        if key_id in keys:
            raise ValueError("duplicate key ID")
        keys[key_id] = _rsa_public_key(entry)
    if not keys:
        raise ValueError("key set has no usable signing key")
    return keys


def _rsa_public_key(entry: dict[str, Any]) -> RSAPublicKey:
    failed = False
    try:
        key = RSAAlgorithm.from_jwk(entry)
    except Exception:  # untrusted input: any parser failure rejects the key
        failed = True
    if failed or not isinstance(key, RSAPublicKey):
        raise ValueError("key is not a valid RSA public key")
    if key.key_size < MIN_RSA_KEY_BITS:
        raise ValueError("RSA key is too short")
    return key


class SigningKeySource:
    """Cached, bounded access to the identity provider's trusted signing keys.

    One instance per API process (created in the lifespan). Not thread-safe; use
    from one event loop.
    """

    def __init__(
        self,
        *,
        url: str,
        http_client: httpx.AsyncClient,
        ttl: float = DEFAULT_TTL_SECONDS,
        unknown_key_cooldown: float = DEFAULT_UNKNOWN_KEY_COOLDOWN_SECONDS,
        failure_backoff: float = DEFAULT_FAILURE_BACKOFF_SECONDS,
        fetch_timeout: float = DEFAULT_FETCH_TIMEOUT_SECONDS,
        max_response_bytes: int = DEFAULT_MAX_RESPONSE_BYTES,
        max_keys: int = DEFAULT_MAX_KEYS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if not url.startswith("https://"):
            raise ValueError("The key-set URL must use https")
        self._url = url
        self._http_client = http_client
        self._ttl = ttl
        self._unknown_key_cooldown = unknown_key_cooldown
        self._failure_backoff = failure_backoff
        self._fetch_timeout = fetch_timeout
        self._max_response_bytes = max_response_bytes
        self._max_keys = max_keys
        self._clock = clock
        self._lock = asyncio.Lock()
        self._key_set: _KeySet | None = None
        # Completed fetch attempts (successful or not). A request that saw a
        # different count before waiting for the lock shares the newer outcome.
        self._completed_fetches = 0
        self._last_attempt_at: float | None = None
        self._last_attempt_failed = False

    async def get_key(self, key_id: str) -> RSAPublicKey:
        """Return the trusted public key with this ID.

        Raises ``UnknownSigningKeyError`` when the key is not trusted and
        ``SigningKeysUnavailableError`` when no valid key set can be obtained.
        """
        key_set = self._key_set
        completed = self._completed_fetches
        if key_set is None or not self._is_fresh(key_set):
            key_set = await self._refresh(completed)
        elif key_id not in key_set.keys:
            if not self._unknown_key_refresh_allowed():
                raise UnknownSigningKeyError
            key_set = await self._refresh(completed)
        key = key_set.keys.get(key_id)
        if key is None:
            raise UnknownSigningKeyError
        return key

    def _is_fresh(self, key_set: _KeySet) -> bool:
        return self._clock() - key_set.fetched_at < self._ttl

    def _unknown_key_refresh_allowed(self) -> bool:
        last = self._last_attempt_at
        return last is None or self._clock() - last >= self._unknown_key_cooldown

    async def _refresh(self, seen_completed: int) -> _KeySet:
        """Fetch a new key set, or share the outcome of a fetch that ran meanwhile."""
        async with self._lock:
            if self._completed_fetches != seen_completed:
                # A fetch completed while this request waited: share its outcome.
                shared = self._key_set
                if self._last_attempt_failed or shared is None:
                    raise SigningKeysUnavailableError
                if not self._is_fresh(shared):
                    raise SigningKeysUnavailableError
                return shared
            last = self._last_attempt_at
            if (
                self._last_attempt_failed
                and last is not None
                and self._clock() - last < self._failure_backoff
            ):
                raise SigningKeysUnavailableError
            self._last_attempt_at = self._clock()
            failure: FetchFailure | None = None
            try:
                keys = await self._fetch()
            except _FetchError as error:
                failure = error.failure
            self._completed_fetches += 1
            if failure is not None:
                self._last_attempt_failed = True
                _logger.warning(
                    "Identity provider signing keys could not be fetched: %s",
                    failure.value,
                )
                # The previous key set is kept but never extended: it is used
                # only while it is still fresh.
                raise SigningKeysUnavailableError
            self._last_attempt_failed = False
            self._key_set = _KeySet(
                keys=MappingProxyType(keys), fetched_at=self._clock()
            )
            return self._key_set

    async def _fetch(self) -> dict[str, RSAPublicKey]:
        body = await self._download()
        failed = False
        try:
            document = json.loads(body)
            keys = parse_key_set(document, max_keys=self._max_keys)
        except (ValueError, RecursionError):
            failed = True
        if failed:
            raise _FetchError(FetchFailure.MALFORMED)
        return keys

    async def _download(self) -> bytes:
        failure: FetchFailure | None = None
        body = bytearray()
        try:
            async with asyncio.timeout(self._fetch_timeout):
                async with self._http_client.stream(
                    "GET",
                    self._url,
                    headers={"Accept": "application/json"},
                    follow_redirects=False,
                ) as response:
                    if response.status_code != httpx.codes.OK:
                        raise _FetchError(FetchFailure.HTTP_STATUS)
                    async for chunk in response.aiter_bytes():
                        body.extend(chunk)
                        if len(body) > self._max_response_bytes:
                            raise _FetchError(FetchFailure.TOO_LARGE)
        except _FetchError as error:
            failure = error.failure
        except TimeoutError:
            failure = FetchFailure.TIMEOUT
        except httpx.HTTPError:
            failure = FetchFailure.TRANSPORT
        if failure is not None:
            raise _FetchError(failure)
        return bytes(body)
