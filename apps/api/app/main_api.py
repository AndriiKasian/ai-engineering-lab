"""API process composition root.

Builds the FastAPI application. Configuration, infrastructure adapters, module
services and routers are wired here as they are introduced (Architecture §4.6).

Run locally with the application factory:

    uv run uvicorn --factory app.main_api:create_app
"""

from fastapi import FastAPI

from app.api import create_health_router
from app.config import Settings, load_settings


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create a new, independent FastAPI application instance.

    Without explicit ``settings`` the configuration is loaded from the environment
    and ``apps/api/.env``. Invalid configuration raises
    ``pydantic.ValidationError``, and an unreadable settings source raises
    ``pydantic_settings.SettingsError``, before any application is created (fail
    fast); neither error contains configuration values.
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
    )
    application.include_router(create_health_router())
    return application
