"""Trusted signing keys: fetching, bounded caching, rotation and failures (ADR-0008 D5).

All key sets are synthetic and served through ``httpx.MockTransport``.
"""

import asyncio
import json
import logging
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from app.modules.identity.signing_keys import (
    SigningKeySource,
    SigningKeysUnavailableError,
    UnknownSigningKeyError,
    parse_key_set,
)
from tests.support.identity import (
    SYNTHETIC_KEY_SET_URL,
    KeySetServer,
    key_set,
    public_jwk,
    serving,
)


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _source(
    server: KeySetServer, clock: FakeClock | None = None, **options: Any
) -> tuple[SigningKeySource, httpx.AsyncClient]:
    client = httpx.AsyncClient(transport=server.transport())
    source = SigningKeySource(
        url=SYNTHETIC_KEY_SET_URL,
        http_client=client,
        clock=clock or FakeClock(),
        **options,
    )
    return source, client


ONE_KEY = key_set(public_jwk("key-1"))


# --- caching and TTL ------------------------------------------------------------


@pytest.mark.asyncio
async def test_key_set_is_fetched_once_and_reused_within_the_ttl() -> None:
    server = KeySetServer(serving(ONE_KEY))
    clock = FakeClock()
    source, client = _source(server, clock)
    async with client:
        first = await source.get_key("key-1")
        clock.advance(599)
        second = await source.get_key("key-1")

    assert first.public_numbers() == second.public_numbers()
    assert len(server.requests) == 1
    request = server.requests[0]
    assert request.method == "GET"
    assert str(request.url) == SYNTHETIC_KEY_SET_URL


@pytest.mark.asyncio
async def test_expired_key_set_is_fetched_again() -> None:
    server = KeySetServer(serving(ONE_KEY))
    clock = FakeClock()
    source, client = _source(server, clock)
    async with client:
        await source.get_key("key-1")
        clock.advance(600)
        await source.get_key("key-1")

    assert len(server.requests) == 2


@pytest.mark.asyncio
async def test_expired_key_set_is_never_used_after_a_failed_refresh() -> None:
    responses = [httpx.Response(200, json=ONE_KEY), httpx.Response(503)]
    server = KeySetServer(lambda request: responses.pop(0))
    clock = FakeClock()
    source, client = _source(server, clock)
    async with client:
        await source.get_key("key-1")
        clock.advance(600)
        with pytest.raises(SigningKeysUnavailableError):
            await source.get_key("key-1")
        # Still unavailable during the failure backoff, without another fetch.
        clock.advance(1)
        with pytest.raises(SigningKeysUnavailableError):
            await source.get_key("key-1")

    assert len(server.requests) == 2


# --- unknown keys, cooldown and rotation ---------------------------------------------


@pytest.mark.asyncio
async def test_unknown_key_refreshes_at_most_once_per_cooldown() -> None:
    server = KeySetServer(serving(ONE_KEY))
    clock = FakeClock()
    source, client = _source(server, clock)
    async with client:
        await source.get_key("key-1")
        clock.advance(30)
        with pytest.raises(UnknownSigningKeyError):
            await source.get_key("unknown-1")  # refresh allowed: fetch 2
        clock.advance(29)
        for key_id in ("unknown-2", "unknown-3", "unknown-4"):
            with pytest.raises(UnknownSigningKeyError):
                await source.get_key(key_id)  # within the cooldown: no fetch
        clock.advance(1)
        with pytest.raises(UnknownSigningKeyError):
            await source.get_key("unknown-5")  # cooldown over: fetch 3

    assert len(server.requests) == 3


@pytest.mark.asyncio
async def test_unknown_key_right_after_a_fetch_is_not_trusted() -> None:
    server = KeySetServer(serving(ONE_KEY))
    source, client = _source(server)
    async with client:
        await source.get_key("key-1")
        with pytest.raises(UnknownSigningKeyError):
            await source.get_key("key-2")

    assert len(server.requests) == 1


@pytest.mark.asyncio
async def test_rotated_key_is_found_by_an_unknown_key_refresh() -> None:
    published = [ONE_KEY]
    server = KeySetServer(lambda request: httpx.Response(200, json=published[0]))
    clock = FakeClock()
    source, client = _source(server, clock)
    async with client:
        old = await source.get_key("key-1")
        # The provider publishes the next key before signing with it.
        published[0] = key_set(public_jwk("key-1"), public_jwk("key-2"))
        clock.advance(30)
        new = await source.get_key("key-2")
        still_old = await source.get_key("key-1")

    assert new.public_numbers() != old.public_numbers()
    assert still_old.public_numbers() == old.public_numbers()
    assert len(server.requests) == 2


@pytest.mark.asyncio
async def test_revoked_key_is_no_longer_trusted_after_the_ttl() -> None:
    published = [key_set(public_jwk("key-1"), public_jwk("key-2"))]
    server = KeySetServer(lambda request: httpx.Response(200, json=published[0]))
    clock = FakeClock()
    source, client = _source(server, clock)
    async with client:
        await source.get_key("key-1")
        published[0] = key_set(public_jwk("key-2"))
        clock.advance(600)
        with pytest.raises(UnknownSigningKeyError):
            await source.get_key("key-1")


# --- single flight and concurrency ----------------------------------------------------


def _blocking(
    release: asyncio.Event, response: Callable[[], httpx.Response]
) -> Callable[[httpx.Request], Any]:
    async def respond(request: httpx.Request) -> httpx.Response:
        await release.wait()
        return response()

    return respond


@pytest.mark.asyncio
async def test_concurrent_requests_share_one_fetch() -> None:
    release = asyncio.Event()
    server = KeySetServer(_blocking(release, lambda: httpx.Response(200, json=ONE_KEY)))
    source, client = _source(server)
    async with client:
        tasks = [asyncio.create_task(source.get_key("key-1")) for _ in range(25)]
        await asyncio.sleep(0)
        release.set()
        keys = await asyncio.gather(*tasks)

    assert len(server.requests) == 1
    assert len({key.public_numbers().n for key in keys}) == 1


@pytest.mark.asyncio
async def test_concurrent_requests_share_a_failed_fetch() -> None:
    release = asyncio.Event()
    server = KeySetServer(_blocking(release, lambda: httpx.Response(500)))
    source, client = _source(server)
    async with client:
        tasks = [asyncio.create_task(source.get_key("key-1")) for _ in range(25)]
        await asyncio.sleep(0)
        release.set()
        results = await asyncio.gather(*tasks, return_exceptions=True)

    assert len(server.requests) == 1
    assert all(isinstance(result, SigningKeysUnavailableError) for result in results)


@pytest.mark.asyncio
async def test_concurrent_unknown_key_requests_share_one_refresh() -> None:
    server = KeySetServer(serving(ONE_KEY))
    clock = FakeClock()
    source, client = _source(server, clock)
    async with client:
        await source.get_key("key-1")
        clock.advance(30)
        results = await asyncio.gather(
            *(source.get_key(f"unknown-{index}") for index in range(10)),
            return_exceptions=True,
        )

    assert len(server.requests) == 2
    assert all(isinstance(result, UnknownSigningKeyError) for result in results)


@pytest.mark.asyncio
async def test_failure_backoff_then_recovery() -> None:
    responses = [httpx.Response(500), httpx.Response(200, json=ONE_KEY)]
    server = KeySetServer(lambda request: responses.pop(0))
    clock = FakeClock()
    source, client = _source(server, clock)
    async with client:
        with pytest.raises(SigningKeysUnavailableError):
            await source.get_key("key-1")
        clock.advance(4.9)
        with pytest.raises(SigningKeysUnavailableError):
            await source.get_key("key-1")
        clock.advance(0.1)
        key = await source.get_key("key-1")

    assert key.key_size == 2048
    assert len(server.requests) == 2


# --- fetch failures --------------------------------------------------------------


def _raise(error: Exception) -> Callable[[httpx.Request], httpx.Response]:
    def respond(request: httpx.Request) -> httpx.Response:
        raise error

    return respond


@pytest.mark.parametrize(
    ("responder", "category"),
    [
        (lambda request: httpx.Response(500), "unexpected_http_status"),
        (lambda request: httpx.Response(404), "unexpected_http_status"),
        (
            lambda request: httpx.Response(
                302, headers={"Location": "https://attacker.example/jwks.json"}
            ),
            "unexpected_http_status",
        ),
        (_raise(httpx.ConnectError("synthetic")), "transport_error"),
        (_raise(httpx.ReadTimeout("synthetic")), "transport_error"),
        (
            lambda request: httpx.Response(200, content=b"x" * (64 * 1024 + 1)),
            "response_too_large",
        ),
        (lambda request: httpx.Response(200, content=b"not json"), "malformed_key_set"),
        (
            lambda request: httpx.Response(200, content=b"[" * 50_000),
            "malformed_key_set",
        ),
    ],
    ids=[
        "http-500",
        "http-404",
        "redirect-not-followed",
        "connect-error",
        "transport-timeout",
        "too-large",
        "not-json",
        "deeply-nested-json",
    ],
)
@pytest.mark.asyncio
async def test_fetch_failures_make_the_keys_unavailable(
    responder: Callable[[httpx.Request], httpx.Response],
    category: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    server = KeySetServer(responder)
    source, client = _source(server)
    async with client:
        with pytest.raises(SigningKeysUnavailableError) as raised:
            await source.get_key("key-1")

    assert len(server.requests) == 1  # redirects are not followed
    assert raised.value.__cause__ is None
    assert raised.value.__context__ is None
    assert category in caplog.text
    assert "key-1" not in caplog.text
    assert "attacker" not in caplog.text


@pytest.mark.asyncio
async def test_fetch_time_is_bounded() -> None:
    async def slow(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(10)
        return httpx.Response(200, json=ONE_KEY)

    server = KeySetServer(slow)
    source, client = _source(server, fetch_timeout=0.05)
    async with client:
        with pytest.raises(SigningKeysUnavailableError):
            await source.get_key("key-1")


@pytest.mark.asyncio
async def test_fetch_deadline_covers_a_slowly_streamed_body() -> None:
    """Each chunk arrives quickly, but the whole body would take 2 s: the 0.2 s
    deadline is total, not per read."""

    async def drip() -> Any:
        for _ in range(100):
            await asyncio.sleep(0.02)
            yield b" "

    server = KeySetServer(lambda request: httpx.Response(200, content=drip()))
    source, client = _source(server, fetch_timeout=0.2)
    loop = asyncio.get_running_loop()
    started = loop.time()
    async with client:
        with pytest.raises(SigningKeysUnavailableError):
            await source.get_key("key-1")

    assert loop.time() - started < 1.0


@pytest.mark.asyncio
async def test_fetches_stay_bounded_under_sustained_concurrent_load() -> None:
    """A failing provider, 20 concurrent requests per simulated second for 60 s:
    at most one fetch per failure backoff (5 s)."""
    server = KeySetServer(lambda request: httpx.Response(503))
    clock = FakeClock()
    source, client = _source(server, clock)
    async with client:
        for _ in range(60):
            results = await asyncio.gather(
                *(source.get_key("key-1") for _ in range(20)), return_exceptions=True
            )
            assert all(isinstance(r, SigningKeysUnavailableError) for r in results)
            clock.advance(1)

    assert len(server.requests) == 12


@pytest.mark.asyncio
async def test_unknown_key_refreshes_stay_bounded_under_sustained_load() -> None:
    """Random key IDs against a healthy provider, 20 per simulated second for
    120 s: one refresh per 30 s cooldown however many requests arrive."""
    server = KeySetServer(serving(ONE_KEY))
    clock = FakeClock()
    source, client = _source(server, clock)
    async with client:
        await source.get_key("key-1")
        for second in range(120):
            await asyncio.gather(
                *(source.get_key(f"forged-{second}-{n}") for n in range(20)),
                return_exceptions=True,
            )
            clock.advance(1)

    # The initial fetch, then refreshes at 30, 60 and 90 s.
    assert len(server.requests) == 4


@pytest.mark.asyncio
async def test_streamed_response_size_is_bounded() -> None:
    async def chunks() -> Any:
        for _ in range(100):
            yield b"x" * 1024

    server = KeySetServer(lambda request: httpx.Response(200, content=chunks()))
    source, client = _source(server)
    async with client:
        with pytest.raises(SigningKeysUnavailableError):
            await source.get_key("key-1")


def test_key_set_url_must_use_https() -> None:
    with pytest.raises(ValueError, match="https"):
        SigningKeySource(
            url="http://aiel-test-tenant.auth.example/.well-known/jwks.json",
            http_client=httpx.AsyncClient(),
        )


# --- key-set parsing --------------------------------------------------------------


def _without(jwk: dict[str, Any], member: str) -> dict[str, Any]:
    return {name: value for name, value in jwk.items() if name != member}


@pytest.mark.parametrize(
    "document",
    [
        [],
        "keys",
        {},
        {"keys": "key-1"},
        {"keys": []},
        key_set(*(public_jwk(f"key-{index}") for index in range(17))),
        {"keys": ["not an object"]},
        key_set(public_jwk("key-1", d="private-exponent")),
        key_set(public_jwk("key-1"), public_jwk("key-2", key_id="key-1")),
        {"keys": [_without(public_jwk("key-1"), "kid")]},
        key_set(public_jwk("key-1", key_id="key 1")),
        key_set(public_jwk("key-1", key_id="k" * 129)),
        key_set(public_jwk("key-1", kid=7)),
        key_set(public_jwk("key-1", n="!!not-base64!!")),
        {"keys": [_without(public_jwk("key-1"), "e")]},
        key_set(public_jwk("short-key", bits=1024)),
        key_set({"kty": "EC", "kid": "ec-1", "crv": "P-256", "x": "AA", "y": "AA"}),
        key_set({"kty": "oct", "kid": "hmac-1", "k": "c2VjcmV0"}),
        key_set(public_jwk("key-1", use="enc")),
        key_set(public_jwk("key-1", alg="RS512")),
    ],
    ids=[
        "list",
        "string",
        "no-keys",
        "keys-not-list",
        "empty",
        "too-many-keys",
        "key-not-object",
        "private-key-material",
        "duplicate-key-id",
        "missing-key-id",
        "key-id-with-space",
        "key-id-too-long",
        "key-id-not-string",
        "invalid-modulus",
        "missing-exponent",
        "rsa-1024",
        "only-ec-key",
        "only-symmetric-key",
        "only-encryption-key",
        "only-other-algorithm",
    ],
)
def test_rejected_key_sets(document: Any) -> None:
    with pytest.raises(ValueError):  # noqa: PT011 - fixed messages, checked below
        parse_key_set(document, max_keys=16)


def test_rejection_messages_do_not_quote_the_document() -> None:
    marker = "Synthetic-Marker-31c9"
    with pytest.raises(ValueError, match="key ID") as raised:
        parse_key_set(key_set(public_jwk("key-1", key_id=f"{marker} x")), max_keys=16)
    assert marker not in str(raised.value)


def test_other_keys_are_ignored_beside_a_valid_signing_key() -> None:
    keys = parse_key_set(
        key_set(
            {"kty": "EC", "kid": "ec-1", "crv": "P-256", "x": "AA", "y": "AA"},
            public_jwk("enc-1", use="enc"),
            public_jwk("key-1"),
            _without(_without(public_jwk("key-2"), "use"), "alg"),
        ),
        max_keys=16,
    )

    assert sorted(keys) == ["key-1", "key-2"]


def test_real_world_key_set_shape_is_accepted() -> None:
    """Shape published by Auth0: x5c, x5t and n/e beside kid, use and alg."""
    jwk = public_jwk("key-1", x5t="c3ludGhldGlj", x5c=["c3ludGhldGlj"])
    keys = parse_key_set(json.loads(json.dumps(key_set(jwk))), max_keys=16)

    assert list(keys) == ["key-1"]
