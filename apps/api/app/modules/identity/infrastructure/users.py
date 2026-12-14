"""Data access for application users (Architecture §4.7).

These functions run statements in the caller's session and never commit, roll
back or close it: the application use case owns the transaction
(``async with session.begin(): ...``). They make no network call, so they are
safe inside a transaction.

``add_user_if_absent`` is safe under concurrent requests for the same identity
at the default isolation level (``READ COMMITTED``): ``INSERT ... ON CONFLICT
DO NOTHING`` waits for a concurrent, uncommitted insert of the same issuer and
subject, then either inserts (the other transaction rolled back) or does
nothing (it committed), and the following ``SELECT`` sees the committed row. It
needs only the ``SELECT`` and ``INSERT`` privileges.
"""

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity.infrastructure.models import User


async def find_user(session: AsyncSession, *, issuer: str, subject: str) -> User | None:
    """Return the user with this external identity, or ``None``."""
    statement = select(User).where(User.issuer == issuer, User.subject == subject)
    return (await session.execute(statement)).scalar_one_or_none()


async def add_user_if_absent(
    session: AsyncSession, *, issuer: str, subject: str
) -> tuple[User, bool]:
    """Return the user with this external identity, inserting it if it is new.

    The flag is ``True`` only when this call inserted the user (Block 2.6: the
    provisioning audit record). The values must already be validated
    (``VerifiedIdentity``); the database rejects empty or over-long values as
    well.
    """
    statement = (
        insert(User)
        .values(issuer=issuer, subject=subject)
        .on_conflict_do_nothing(index_elements=[User.issuer, User.subject])
        .returning(User)
    )
    inserted = (await session.execute(statement)).scalar_one_or_none()
    if inserted is not None:
        return inserted, True
    existing = await find_user(session, issuer=issuer, subject=subject)
    if existing is None:
        # Not reachable at READ COMMITTED while the runtime cannot delete users.
        raise RuntimeError("The user could neither be inserted nor found")
    return existing, False
