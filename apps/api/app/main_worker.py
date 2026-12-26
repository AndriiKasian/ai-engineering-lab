"""Worker composition root and entry point (Block 4.3; ADR-0010 D3).

``python -m app.main_worker`` (from ``apps/api``) runs the background worker, a
process separate from the API. It connects as the least-privilege role
``aiel_worker`` through ``AIEL_WORKER_DATABASE_URL``, which only the worker needs:
the API starts without it, and the worker never falls back to the API's URL.

Registered here: the job kinds of the ingestion module (so that expired and
obsolete jobs are recovered) and **no handlers yet**: the production handlers
(upload registration, storage cleanup, parsing) belong to Blocks 4.4 and 4.5. A
worker with no handler claims nothing and never reports success for work it did
not do. ``SIGINT`` and ``SIGTERM`` stop it gracefully: no new claims, a bounded
wait for in-flight jobs, then cancellation (unfinished jobs are recovered by
lease expiry).
"""

import asyncio
import logging
import signal
import sys
from collections.abc import Sequence

from pydantic import ValidationError
from pydantic_settings import SettingsError

from app.config import Settings, load_settings
from app.infrastructure.database import (
    Database,
    DatabaseConfigurationError,
    create_database,
)
from app.infrastructure.jobs import HandlerRegistry, JobEngine, JobWorker
from app.modules.ingestion import ingestion_job_kinds

_logger = logging.getLogger("aiel.worker")


def build_registry() -> HandlerRegistry:
    """Specs of every kind this process can settle; handlers are added by tests
    and, from Blocks 4.4 and 4.5, by production code."""
    registry = HandlerRegistry()
    for spec in ingestion_job_kinds():
        registry.register_spec(spec)
    return registry


def create_worker(
    settings: Settings, database: Database, registry: HandlerRegistry
) -> JobWorker:
    """The worker runtime for ``database`` with the configured positive settings."""
    return JobWorker(
        JobEngine(database.session_factory, registry),
        registry,
        concurrency=settings.worker_concurrency,
        poll_interval=settings.worker_poll_interval_seconds,
        recovery_interval=settings.worker_recovery_interval_seconds,
        shutdown_timeout=settings.worker_shutdown_timeout_seconds,
    )


async def run_worker(
    settings: Settings, registry: HandlerRegistry, stop: asyncio.Event
) -> None:
    """Run until ``stop`` is set; always release the database connections."""
    if settings.worker_database_url is None:
        raise DatabaseConfigurationError(
            "AIEL_WORKER_DATABASE_URL is required to run the worker"
        )
    database = create_database(settings.worker_database_url)
    try:
        await create_worker(settings, database, registry).run(stop)
    finally:
        await database.dispose()


def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    try:
        settings = load_settings()
        if settings.worker_database_url is None:
            raise DatabaseConfigurationError(
                "AIEL_WORKER_DATABASE_URL is required to run the worker"
            )
    except (ValidationError, SettingsError, DatabaseConfigurationError) as error:
        # Settings errors are sanitized (rule names and hidden inputs, no values).
        sys.stderr.write(f"worker: configuration error: {error}\n")
        return 2

    async def _main() -> None:
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for signum in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(signum, stop.set)
        await run_worker(settings, build_registry(), stop)

    asyncio.run(_main())
    return 0


if __name__ == "__main__":  # pragma: no cover - process entry point
    raise SystemExit(main())
