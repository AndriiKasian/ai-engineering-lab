"""Data access for demo sessions (Block 2.5).

Statements run in the caller's session and never commit, roll back or close it;
the use case owns the transaction (``app.modules.identity.demo_sessions``).
Expiry is decided by the database clock (``now()``) for both creation and
lookup, so application and database clocks cannot disagree. They need only the
``SELECT`` and ``INSERT`` privileges.
"""

from datetime import datetime, timedelta

from sqlalchemy import func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity.infrastructure.models import DemoSession


async def add_demo_session(
    session: AsyncSession, *, token_hash: bytes, lifetime: timedelta
) -> tuple[DemoSession, datetime]:
    """Insert a session for this token hash, expiring ``lifetime`` from now."""
    statement = (
        insert(DemoSession)
        .values(token_hash=token_hash, expires_at=func.now() + lifetime)
        .returning(DemoSession)
    )
    created = (await session.execute(statement)).scalar_one()
    return created, created.expires_at


async def find_active_demo_session(
    session: AsyncSession, *, token_hash: bytes
) -> DemoSession | None:
    """Return the unexpired session with this token hash, or ``None``."""
    statement = select(DemoSession).where(
        DemoSession.token_hash == token_hash, DemoSession.expires_at > func.now()
    )
    return (await session.execute(statement)).scalar_one_or_none()
