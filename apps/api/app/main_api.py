"""API process composition root.

Builds the FastAPI application. Configuration, infrastructure adapters, module
services and routers are wired here as they are introduced (Architecture §4.6).

Run locally with the application factory; the server requires
``AIEL_DATABASE_URL`` and the authentication settings ``AIEL_AUTH_ISSUER``,
``AIEL_AUTH_AUDIENCE`` and ``AIEL_AUTH_CLIENT_ID`` (environment or
``apps/api/.env``), but neither a reachable database nor a reachable identity
provider:

    uv run --locked uvicorn --factory app.main_api:create_app
"""

from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager

import httpx
from fastapi import FastAPI

from app.api import create_health_router
from app.config import Settings, load_settings
from app.infrastructure.database import (
    DATABASE_ERRORS,
    create_database,
    database_error_handler,
)
from app.infrastructure.database.session import DATABASE_STATE_ATTRIBUTE
from app.modules.conversations import (
    conversation_quota_policies,
    create_conversations_router,
    install_chat_error_handlers,
    install_chat_request_limits,
)
from app.modules.identity import (
    VERIFIER_STATE_ATTRIBUTE,
    create_access_token_verifier,
    create_identity_router,
    create_key_set_http_client,
)


def _create_lifespan(
    settings: Settings,
    key_set_transport: httpx.AsyncBaseTransport | None,
) -> Callable[[FastAPI], AbstractAsyncContextManager[None]]:
    """Build the lifespan that owns this application's database and identity resources.

    Startup requires ``AIEL_DATABASE_URL`` (ADR-0005) and creates the engine and
    session factory without connecting, so the process starts even while the
    database is unavailable; no schema is created or migrated. Once the engine
    exists it is disposed on every exit: shutdown, a failure to register it on the
    application state, and any failure while the lifespan runs. Building the
    application or its OpenAPI document does not run the lifespan and needs no
    database.

    Startup then requires the authentication settings (ADR-0008) and creates the
    access-token verifier with its own key-set HTTP client. Nothing is fetched at
    startup: the identity provider's keys are fetched on the first authenticated
    request, so startup and ``/health`` do not depend on the provider. The client
    is closed on every exit.
    """

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        database = create_database(settings.database_url)
        try:
            async with create_key_set_http_client(key_set_transport) as http_client:
                verifier = create_access_token_verifier(
                    issuer=settings.auth_issuer,
                    audience=settings.auth_audience,
                    client_id=settings.auth_client_id,
                    http_client=http_client,
                )
                setattr(application.state, DATABASE_STATE_ATTRIBUTE, database)
                setattr(application.state, VERIFIER_STATE_ATTRIBUTE, verifier)
                try:
                    yield
                finally:
                    delattr(application.state, VERIFIER_STATE_ATTRIBUTE)
                    delattr(application.state, DATABASE_STATE_ATTRIBUTE)
        finally:
            await database.dispose()

    return lifespan


def create_app(
    settings: Settings | None = None,
    *,
    key_set_transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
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

    ``key_set_transport`` replaces the network for the identity provider's key
    set; it exists for tests only (synthetic key sets, never the hosted tenant).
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
        lifespan=_create_lifespan(settings, key_set_transport),
    )
    for error_type in DATABASE_ERRORS:
        application.add_exception_handler(error_type, database_error_handler)
    application.include_router(create_health_router())
    application.include_router(
        create_identity_router(
            demo_sessions_per_hour=settings.demo_issuance_limit_per_hour,
            demo_sessions_per_day=settings.demo_issuance_limit_per_day,
        )
    )
    install_chat_error_handlers(application)
    install_chat_request_limits(application, max_bytes=settings.chat_max_request_bytes)
    application.include_router(
        create_conversations_router(
            *conversation_quota_policies(
                private_per_hour=settings.chat_private_conversations_per_hour,
                private_per_day=settings.chat_private_conversations_per_day,
                demo_per_10_minutes=settings.chat_demo_conversations_per_10_minutes,
                demo_per_session=settings.chat_demo_conversations_per_session,
                demo_per_day=settings.chat_demo_conversations_per_day,
            )
        )
    )
    return application
