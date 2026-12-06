"""API process composition root.

Builds the FastAPI application. Configuration, infrastructure adapters, module
services and routers are wired here as they are introduced (Architecture §4.6).

Run locally with the application factory; the server requires
``AIEL_DATABASE_URL`` (environment or ``apps/api/.env``), but not a reachable
database:

    uv run --locked uvicorn --factory app.main_api:create_app
"""

from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager

from fastapi import FastAPI

from app.api import create_health_router
from app.config import Settings, load_settings
from app.infrastructure.database import (
    DATABASE_ERRORS,
    create_database,
    database_error_handler,
)
from app.infrastructure.database.session import DATABASE_STATE_ATTRIBUTE


def _create_lifespan(
    settings: Settings,
) -> Callable[[FastAPI], AbstractAsyncContextManager[None]]:
    """Build the lifespan that owns this application's database resources.

    Startup requires ``AIEL_DATABASE_URL`` (ADR-0005) and creates the engine and
    session factory without connecting, so the process starts even while the
    database is unavailable; no schema is created or migrated. Once the engine
    exists it is disposed on every exit: shutdown, a failure to register it on the
    application state, and any failure while the lifespan runs. Building the
    application or its OpenAPI document does not run the lifespan and needs no
    database.
    """

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        database = create_database(settings.database_url)
        try:
            setattr(application.state, DATABASE_STATE_ATTRIBUTE, database)
            try:
                yield
            finally:
                delattr(application.state, DATABASE_STATE_ATTRIBUTE)
        finally:
            await database.dispose()

    return lifespan


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create a new, independent FastAPI application instance.

    Without explicit ``settings`` the configuration is loaded from the environment
    and ``apps/api/.env``. Invalid configuration raises
    ``pydantic.ValidationError``, and an unreadable settings source raises
    ``pydantic_settings.SettingsError``, before any application is created (fail
    fast); neither error contains configuration values. Database configuration is
    checked when the application starts serving (its lifespan), so the application
    and its OpenAPI document can be built without it. Database exceptions raised
    while a request is handled are logged without their messages and answered
    with a generic 500 (``app.infrastructure.database.errors``).
    """
    if settings is None:
        settings = load_settings()

    docs_enabled = settings.api_docs_enabled
    application = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        debug=settings.debug,
        docs_url="/docs" if docs_enabled else None,
        redoc_url="/redoc" if docs_enabled else None,
        openapi_url="/openapi.json" if docs_enabled else None,
        lifespan=_create_lifespan(settings),
    )
    for error_type in DATABASE_ERRORS:
        application.add_exception_handler(error_type, database_error_handler)
    application.include_router(create_health_router())
    return application
