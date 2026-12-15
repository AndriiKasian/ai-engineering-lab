"""Helpers shared by the provider adapters (Blocks 3.3-3.4).

Both official SDKs run on ``httpx2``. These helpers keep the transport,
execution-evidence, ``Retry-After``, cache-write and SDK-logging rules identical
for every provider. Imported only by provider adapters.
"""

import logging
from typing import Final

import httpx2

from app.infrastructure.llm.contracts import UsageFlag

_MAX_RETRY_AFTER_SECONDS: Final = 86_400


def build_http_client(
    connect_timeout_seconds: float, read_timeout_seconds: float
) -> tuple[httpx2.Timeout, httpx2.AsyncClient]:
    """Bounded timeouts and no redirects (ADR-0009 D8)."""
    timeout = httpx2.Timeout(
        connect=connect_timeout_seconds,
        read=read_timeout_seconds,
        write=read_timeout_seconds,
        pool=connect_timeout_seconds,
    )
    return timeout, httpx2.AsyncClient(timeout=timeout, follow_redirects=False)


def cap_sdk_logger(name: str) -> None:
    """Keep an SDK logger at ``WARNING``.

    The SDKs' debug logs can include request options (the Anthropic SDK logs
    the request body), and an SDK logger left at ``NOTSET`` inherits a debug
    root level. Environment switches (``OPENAI_LOG``, ``ANTHROPIC_LOG``) are
    overridden as well.
    """
    logging.getLogger(name).setLevel(logging.WARNING)


def connection_not_established(exc: BaseException) -> bool:
    """True only if the transport failed to establish the connection (D8).

    Both SDKs raise their connection or timeout error ``from`` the transport
    exception, so the cause is the transport evidence.
    """
    return isinstance(exc.__cause__, httpx2.ConnectError | httpx2.ConnectTimeout)


def retry_after_seconds(headers: httpx2.Headers) -> int | None:
    """``Retry-After`` in whole seconds; HTTP dates and junk are ignored."""
    value = headers.get("retry-after", "").strip()
    if value.isascii() and value.isdigit():
        return min(int(value), _MAX_RETRY_AFTER_SECONDS)
    return None


def attribute_cache_writes(
    total: int, short_lived: int, long_lived: int, flags: set[UsageFlag]
) -> tuple[int, int]:
    """Split reported cache writes into the short and long TTL categories.

    Writes the breakdown does not attribute are counted as long-lived, the more
    expensive category, and flagged; nothing reported is dropped. Any cache
    write is flagged because application-controlled caching is off (D19).
    """
    if short_lived + long_lived != total:
        flags.add(UsageFlag.CACHE_WRITE_UNATTRIBUTED)
        long_lived += max(0, total - short_lived - long_lived)
    if short_lived or long_lived:
        flags.add(UsageFlag.CACHE_WRITE_WHILE_DISABLED)
    return short_lived, long_lived


def count(model: object, name: str) -> int:
    """A non-negative integer field, or 0 when absent or not an integer."""
    value = getattr(model, name, None)
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return 0


def extra_fields(prefix: str, model: object) -> list[str]:
    """Names of fields the SDK model does not declare (unknown usage fields)."""
    extra = getattr(model, "model_extra", None) or {}
    return [f"{prefix}{name}" for name in sorted(extra)]
