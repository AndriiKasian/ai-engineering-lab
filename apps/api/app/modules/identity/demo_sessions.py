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
(no revocation in Block 2.5). Issuance limits, per-session and demo-wide limits
and security audit records follow in Block 2.6; expired-row cleanup and
retention in Stage 10. Until Block 2.6, the demo endpoints must not be deployed
publicly.

Each use case owns one short transaction on a session without one. Nothing is
logged here.
"""

import hashlib
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity.infrastructure.demo_sessions import (
    add_demo_session,
    find_active_demo_session,
)
from app.modules.identity.principals import DemoPrincipal

DEMO_SESSION_LIFETIME: Final = timedelta(hours=2)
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


async def create_demo_session(session: AsyncSession) -> IssuedDemoSession:
    """Issue a new demo session and return its token once."""
    token = secrets.token_urlsafe(32)
    async with session.begin():
        _, expires_at = await add_demo_session(
            session, token_hash=_hash(token), lifetime=DEMO_SESSION_LIFETIME
        )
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
