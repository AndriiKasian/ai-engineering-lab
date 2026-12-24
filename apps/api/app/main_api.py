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

import asyncio
import logging
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import AbstractAsyncContextManager, AsyncExitStack, asynccontextmanager

import httpx
from fastapi import FastAPI
from sqlalchemy.exc import SQLAlchemyError

from app.api import create_health_router
from app.config import Settings, load_settings
from app.infrastructure.database import (
    DATABASE_ERRORS,
    create_database,
    database_error_handler,
)
from app.infrastructure.database.session import DATABASE_STATE_ATTRIBUTE
from app.infrastructure.llm.anthropic_adapter import open_anthropic_adapter
from app.infrastructure.llm.catalog import MODEL_REGISTRY
from app.infrastructure.llm.gateway import LLMGateway, ProviderAdapter
from app.infrastructure.llm.openai_adapter import open_openai_adapter
from app.infrastructure.llm.registry import ModelRegistry, Provider
from app.modules.conversations import (
    CHAT_EXECUTOR_STATE_ATTRIBUTE,
    CHAT_RUNTIME_STATE_ATTRIBUTE,
    ChatExecutor,
    ChatRuntime,
    ExecutionPolicy,
    conversation_quota_policies,
    create_chat_runtime,
    create_conversations_router,
    install_chat_error_handlers,
    install_chat_request_limits,
    publish_run_event_schema,
)
from app.modules.identity import (
    VERIFIER_STATE_ATTRIBUTE,
    create_access_token_verifier,
    create_identity_router,
    create_key_set_http_client,
)
from app.modules.knowledge import (
    create_knowledge_router,
    install_knowledge_error_handlers,
)

_logger = logging.getLogger(__name__)


def _build_adapters(
    settings: Settings, stack: AsyncExitStack
) -> dict[Provider, ProviderAdapter]:
    """Adapters for the configured API keys; a missing key constructs nothing.

    Every client constructed is closed by ``stack``, also when a later step of
    startup fails. Nothing is sent to a provider here.
    """
    connect = float(settings.llm_connect_timeout_seconds)
    adapters: dict[Provider, ProviderAdapter] = {}
    openai = open_openai_adapter(
        settings.openai_api_key, stack, connect_timeout_seconds=connect
    )
    if openai is not None:
        adapters[Provider.OPENAI] = openai
    anthropic = open_anthropic_adapter(
        settings.anthropic_api_key, stack, connect_timeout_seconds=connect
    )
    if anthropic is not None:
        adapters[Provider.ANTHROPIC] = anthropic
    return adapters


# One bounded recovery sweep at startup (ADR-0009 D14): at most this many runs
# and this much time; there is no repeated loop or background worker.
STARTUP_SWEEP_RUNS = 50
STARTUP_SWEEP_SECONDS = 5.0


async def _startup_sweep(executor: ChatExecutor) -> None:
    """Recover stale runs once; a database that is down must not stop startup."""
    try:
        async with asyncio.timeout(STARTUP_SWEEP_SECONDS):
            report = await executor.recover_runs(limit=STARTUP_SWEEP_RUNS)
    except (TimeoutError, SQLAlchemyError, OSError) as error:
        _logger.warning("startup recovery skipped error_type=%s", type(error).__name__)
        return
    if report.runs:
        _logger.info("startup recovery runs=%d", report.runs)


def _create_lifespan(
    settings: Settings,
    key_set_transport: httpx.AsyncBaseTransport | None,
    llm_adapters: Mapping[Provider, ProviderAdapter] | None,
    model_registry: ModelRegistry,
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

    The chat runtime (ADR-0009 D1) is built from the database's session factory,
    the model registry and the provider adapters, and exists exactly while the
    lifespan runs; no request is sent at startup. Every run's execution is
    bounded by the request that started it (``streaming.py``): the lifespan
    starts no background task.

    Provider adapters come from the configured API keys through the adapters'
    own lifecycle factories (this module imports the adapters, never a provider
    SDK; the import contract allows exactly those two edges). Their clients are
    closed with the lifespan, also after a partial startup failure. An injected
    mapping (``llm_adapters``), including an empty one, replaces them and
    constructs no client. A provider without an adapter is refused
    ``provider_not_configured`` before anything is written.
    """

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        database = create_database(settings.database_url)
        try:
            async with (
                AsyncExitStack() as clients,
                create_key_set_http_client(key_set_transport) as http_client,
            ):
                verifier = create_access_token_verifier(
                    issuer=settings.auth_issuer,
                    audience=settings.auth_audience,
                    client_id=settings.auth_client_id,
                    http_client=http_client,
                )
                adapters = (
                    dict(llm_adapters)
                    if llm_adapters is not None
                    else _build_adapters(settings, clients)
                )
                policy = ExecutionPolicy.from_settings(settings)
                executor = ChatExecutor(
                    database.session_factory,
                    LLMGateway(model_registry, adapters),
                    model_registry,
                    policy,
                )
                runtime: ChatRuntime = create_chat_runtime(
                    database.session_factory, executor, policy, settings
                )
                await _startup_sweep(executor)
                setattr(application.state, DATABASE_STATE_ATTRIBUTE, database)
                setattr(application.state, VERIFIER_STATE_ATTRIBUTE, verifier)
                setattr(application.state, CHAT_RUNTIME_STATE_ATTRIBUTE, runtime)
                setattr(application.state, CHAT_EXECUTOR_STATE_ATTRIBUTE, executor)
                try:
                    yield
                finally:
                    delattr(application.state, CHAT_EXECUTOR_STATE_ATTRIBUTE)
                    delattr(application.state, CHAT_RUNTIME_STATE_ATTRIBUTE)
                    delattr(application.state, VERIFIER_STATE_ATTRIBUTE)
                    delattr(application.state, DATABASE_STATE_ATTRIBUTE)
        finally:
            await database.dispose()

    return lifespan


def create_app(
    settings: Settings | None = None,
    *,
    key_set_transport: httpx.AsyncBaseTransport | None = None,
    llm_adapters: Mapping[Provider, ProviderAdapter] | None = None,
    model_registry: ModelRegistry = MODEL_REGISTRY,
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
    set; ``llm_adapters`` replaces the adapters built from the configured API
    keys and ``model_registry`` the catalog (every model of which is disabled
    until verified); all three exist for tests only (synthetic key sets and
    scripted providers, never the hosted tenant or a paid request).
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
        lifespan=_create_lifespan(
            settings, key_set_transport, llm_adapters, model_registry
        ),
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
    publish_run_event_schema(application)
    install_knowledge_error_handlers(application)
    application.include_router(create_knowledge_router())
    return application
