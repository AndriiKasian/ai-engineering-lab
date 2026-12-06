"""Request-scoped ``AsyncSession`` for FastAPI endpoints (Architecture §4.6).

The process's ``Database`` is stored on the application state by the API lifespan
(``app.main_api``), so every application instance has its own engine and there is
no module-level database state.
"""

from collections.abc import AsyncIterator
from typing import Annotated, Final

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.database.engine import Database

# Attribute of ``FastAPI.state`` that holds the ``Database`` while the lifespan runs.
DATABASE_STATE_ATTRIBUTE: Final = "database"


def get_database(request: Request) -> Database:
    """Return the ``Database`` of the application serving this request."""
    database = getattr(request.app.state, DATABASE_STATE_ATTRIBUTE, None)
    if not isinstance(database, Database):
        raise RuntimeError(
            "The database is not initialized: the application lifespan is not running"
        )
    return database


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """Provide a new, independent session for one request.

    The dependency never commits. The endpoint's use case owns the transaction
    (``async with session.begin(): ...``); whatever it has not committed is rolled
    back when the session closes. The session is closed when the endpoint
    function returns or raises, also on cancellation, and before the response is
    sent (``scope="function"`` below), so the connection goes back to the pool
    without waiting for the client.
    """
    async with get_database(request).session_factory() as session:
        yield session


DatabaseSession = Annotated[AsyncSession, Depends(get_session, scope="function")]
"""Endpoint parameter type for a request-scoped session."""
