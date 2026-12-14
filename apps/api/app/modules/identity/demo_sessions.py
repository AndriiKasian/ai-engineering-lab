"""Demo session use cases (Block 2.5, ADR-0008 D6).

A demo session is an anonymous, bounded access mode for the public demo. Its
credential is a server-issued opaque token with 256 bits of entropy
(``secrets.token_urlsafe(32)``, 43 URL-safe characters). Only its SHA-256 hash is
stored: a high-entropy random token needs no salt or slow hash, and a database
leak does not reveal usable tokens. The token is returned once by
``create_demo_session`` and appears nowhere else — not in the database, logs,
errors or URLs.

Sessions live for a fixed ``DEMO_SESSION_LIFETIME`` without renewal; after
expiry the visitor starts a new session. Ending a demo in the frontend only
discards the token there: the server-side session stays valid until it expires
(no revocation). Expired-row cleanup and retention follow in Stage 10.

Issuance (Block 2.6): ``create_demo_session`` owns one transaction that
consumes the shared, anonymous issuance limits (``quotas``), inserts the session
and writes the mandatory ``demo_session.issued`` audit record. Any failure rolls
all three back, so no session exists without its quota consumption and audit
record (fail closed). When a limit is exceeded, nothing is issued; a second short
transaction then counts the rejection (with at most one ``quota.exceeded`` audit
record per counter window) and ``QuotaExceededError`` propagates to the caller.

Each use case owns its transactions on a session without one. Nothing is
logged here.
"""

import hashlib
import re
import secrets
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.telemetry import (
    SecurityEvent,
    SubjectKind,
    record_security_event,
)
from app.modules.identity.infrastructure.demo_sessions import (
    add_demo_session,
    find_active_demo_session,
)
from app.modules.identity.principals import DemoPrincipal
from app.modules.identity.quotas import (
    QuotaExceededError,
    QuotaLimit,
    consume_demo_issuance_quota,
    record_quota_rejection,
)

DEMO_SESSION_LIFETIME: Final = timedelta(hours=2)
DEMO_SESSION_ISSUED_EVENT: Final = "demo_session.issued"
ISSUE_DEMO_SESSION_ACTION: Final = "issue_demo_session"


def demo_issuance_limits(*, per_hour: int, per_day: int) -> tuple[QuotaLimit, ...]:
    """The shared limits on anonymous demo session issuance."""
    return (
        QuotaLimit(ISSUE_DEMO_SESSION_ACTION, per_hour, timedelta(hours=1)),
        QuotaLimit(ISSUE_DEMO_SESSION_ACTION, per_day, timedelta(days=1)),
    )


# The exact shape of ``secrets.token_urlsafe(32)``.
_TOKEN_PATTERN: Final = re.compile(r"[A-Za-z0-9_-]{43}", re.ASCII)


@dataclass(frozen=True, slots=True)
class IssuedDemoSession:
    """A new demo session: the token (returned once) and its expiry."""

    token: str
    expires_at: datetime

    def __repr__(self) -> str:
        # Never render the token, for example in tracebacks or test output.
        return f"IssuedDemoSession(expires_at={self.expires_at!r})"


def is_well_formed_demo_token(token: str) -> bool:
    """Whether ``token`` has the shape of an issued token (no lookup)."""
    return _TOKEN_PATTERN.fullmatch(token) is not None


def _hash(token: str) -> bytes:
    return hashlib.sha256(token.encode("ascii")).digest()


async def create_demo_session(
    session: AsyncSession, issuance_limits: Sequence[QuotaLimit]
) -> IssuedDemoSession:
    """Issue a new demo session and return its token once.

    Raises ``QuotaExceededError`` when an issuance limit is reached.
    """
    token = secrets.token_urlsafe(32)
    rejected: QuotaExceededError | None = None
    try:
        async with session.begin():
            await consume_demo_issuance_quota(session, issuance_limits)
            created, expires_at = await add_demo_session(
                session, token_hash=_hash(token), lifetime=DEMO_SESSION_LIFETIME
            )
            await record_security_event(
                session,
                SecurityEvent(
                    event_type=DEMO_SESSION_ISSUED_EVENT,
                    reason_code="anonymous_request",
                    subject_kind=SubjectKind.DEMO_SESSION,
                    subject_id=created.id,
                ),
            )
    except QuotaExceededError as exceeded:
        rejected = exceeded
    if rejected is not None:
        # The admission transaction has rolled back; account for the rejection
        # outside the ``except`` block, so a failure here is not chained to it.
        async with session.begin():
            await record_quota_rejection(session, rejected)
        raise rejected
    # Reached only after a successful commit.
    return IssuedDemoSession(token=token, expires_at=expires_at)


async def resolve_demo_principal(
    session: AsyncSession, token: str
) -> DemoPrincipal | None:
    """Return the principal of an unexpired session, or ``None``.

    ``token`` must already be well formed (``is_well_formed_demo_token``).
    """
    async with session.begin():
        found = await find_active_demo_session(session, token_hash=_hash(token))
        if found is None:
            return None
        return DemoPrincipal(session_id=found.id, expires_at=found.expires_at)
