"""The worker runtime against real PostgreSQL (Block 4.3; ADR-0010 D3).

Controlled test handlers stand in for the production handlers of Blocks 4.4 and
4.5. Short lease, heartbeat and backoff values keep the tests fast; the database
clock still decides every lease and due time.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

import pytest
from alembic.config import Config
from pydantic import SecretStr
from sqlalchemy import text

from app.infrastructure.database import Database
from app.infrastructure.database.migrations import create_migration_engine
from app.infrastructure.jobs import (
    CLEANUP_ORPHANS,
    INGEST_VERSION,
    ClaimedJob,
    Completion,
    Handler,
    HandlerRegistry,
    JobEngine,
    JobPolicy,
    JobWorker,
    PermanentJobError,
    TransientJobError,
)
from app.infrastructure.jobs.worker import Outcome
from app.modules.ingestion import ingestion_job_kinds
from tests.integration.test_jobs import (
    _expire_lease,
    _job,
    _seed_version,
    _version_row,
    databases,
    enqueue,
)

FAST = JobPolicy(lease_seconds=1.5, heartbeat_seconds=0.3, backoff_seconds=(0.2, 0.4))


def _registry(handlers: dict[str, Handler]) -> HandlerRegistry:
    registry = HandlerRegistry()
    for spec in ingestion_job_kinds():
        registry.register_spec(spec)
    for kind, handler in handlers.items():
        registry.register_handler(kind, handler)
    return registry


def _parse_completion(version: uuid.UUID) -> Completion:
    """A commit step that marks the version parsed, in the fenced transaction."""

    async def completion(session: Any) -> None:
        await session.execute(
            text(
                "UPDATE document_versions SET status = 'parsed', parsed_at = now(), "
                'chunking_config = CAST(\'{"tokenizer": "cl100k_base"}\' AS jsonb) '
                "WHERE id = :v"
            ),
            {"v": version},
        )

    return completion


def _subject(job: ClaimedJob) -> uuid.UUID:
    assert job.subject_id is not None
    return job.subject_id


@asynccontextmanager
async def running_worker(
    database: Database,
    registry: HandlerRegistry,
    *,
    concurrency: int = 1,
    shutdown_timeout: float = 5.0,
) -> AsyncIterator[tuple[JobWorker, asyncio.Event, asyncio.Task[None]]]:
    engine = JobEngine(database.session_factory, registry, FAST)
    worker = JobWorker(
        engine,
        registry,
        concurrency=concurrency,
        poll_interval=0.1,
        recovery_interval=0.2,
        shutdown_timeout=shutdown_timeout,
    )
    stop = asyncio.Event()
    task = asyncio.create_task(worker.run(stop))
    try:
        yield worker, stop, task
    finally:
        stop.set()
        await asyncio.wait_for(task, timeout=shutdown_timeout + 10)


async def until(condition: Callable[[], bool], seconds: float = 20.0) -> None:
    deadline = asyncio.get_running_loop().time() + seconds
    while not condition():
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError("the condition did not become true in time")
        await asyncio.sleep(0.05)


def _leaks(database: Database) -> tuple[int, list[str]]:
    current = asyncio.current_task()
    stray = [
        task.get_name()
        for task in asyncio.all_tasks()
        if task is not current and task.get_name().startswith("job-")
    ]
    return database.engine.sync_engine.pool.checkedout(), stray  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_a_handler_runs_and_its_result_commits_with_the_job_and_version(
    migrated: Config, app_url: SecretStr, worker_url: SecretStr, migrator_url: SecretStr
) -> None:
    version = _seed_version(migrator_url)
    seen: list[str] = []

    async def handler(job: ClaimedJob) -> Completion:
        seen.append(_version_row(migrator_url, version)[0])  # the start step ran first
        return _parse_completion(version)

    async with databases(app_url, worker_url) as (app_db, worker_db):
        job = await enqueue(app_db, INGEST_VERSION, version)
        async with running_worker(worker_db, _registry({INGEST_VERSION: handler})):
            await until(lambda: _job(migrator_url, job)["status"] == "succeeded")
        assert _leaks(worker_db) == (0, [])
    assert seen == ["processing"]
    assert _version_row(migrator_url, version)[0] == "parsed"
    row = _job(migrator_url, job)
    assert (row["attempts"], row["token"], row["leased"]) == (1, 1, False)


@pytest.mark.asyncio
async def test_a_kind_without_a_handler_is_never_claimed_or_reported_done(
    migrated: Config, app_url: SecretStr, worker_url: SecretStr, migrator_url: SecretStr
) -> None:
    async def handler(job: ClaimedJob) -> Completion:
        return _parse_completion(_subject(job))

    async with databases(app_url, worker_url) as (app_db, worker_db):
        orphan = await enqueue(app_db, CLEANUP_ORPHANS, None)
        version = _seed_version(migrator_url)
        ingest = await enqueue(app_db, INGEST_VERSION, version)
        async with running_worker(worker_db, _registry({INGEST_VERSION: handler})):
            await until(lambda: _job(migrator_url, ingest)["status"] == "succeeded")
            await asyncio.sleep(1.0)  # several polls
    row = _job(migrator_url, orphan)
    assert (row["status"], row["attempts"], row["token"]) == ("queued", 0, 0)


@pytest.mark.asyncio
async def test_transient_failures_retry_with_backoff_then_succeed(
    migrated: Config, app_url: SecretStr, worker_url: SecretStr, migrator_url: SecretStr
) -> None:
    version = _seed_version(migrator_url)
    calls: list[int] = []

    async def handler(job: ClaimedJob) -> Completion:
        calls.append(job.attempts)
        if job.attempts == 1:
            raise TransientJobError("storage_read")
        if job.attempts == 2:
            raise RuntimeError("unexpected")  # any other error is retried too
        return _parse_completion(version)

    async with databases(app_url, worker_url) as (app_db, worker_db):
        job = await enqueue(app_db, INGEST_VERSION, version)
        async with running_worker(worker_db, _registry({INGEST_VERSION: handler})):
            await until(lambda: _job(migrator_url, job)["status"] == "succeeded")
    assert calls == [1, 2, 3]
    row = _job(migrator_url, job)
    assert (row["attempts"], row["token"]) == (3, 3)
    assert _version_row(migrator_url, version)[0] == "parsed"


@pytest.mark.asyncio
async def test_a_permanent_failure_fails_the_job_and_the_version_at_once(
    migrated: Config, app_url: SecretStr, worker_url: SecretStr, migrator_url: SecretStr
) -> None:
    version = _seed_version(migrator_url)

    async def handler(job: ClaimedJob) -> None:
        raise PermanentJobError("invalid_content")

    async with databases(app_url, worker_url) as (app_db, worker_db):
        job = await enqueue(app_db, INGEST_VERSION, version)
        async with running_worker(worker_db, _registry({INGEST_VERSION: handler})):
            await until(lambda: _job(migrator_url, job)["status"] == "failed")
    assert _job(migrator_url, job)["attempts"] == 1
    assert _version_row(migrator_url, version)[:2] == ("failed", "invalid_content")


@pytest.mark.asyncio
async def test_the_heartbeat_keeps_a_long_job_alive_beyond_its_lease(
    migrated: Config, app_url: SecretStr, worker_url: SecretStr, migrator_url: SecretStr
) -> None:
    version = _seed_version(migrator_url)

    async def handler(job: ClaimedJob) -> Completion:
        await asyncio.sleep(3 * FAST.lease_seconds)  # three leases long
        return _parse_completion(version)

    async with databases(app_url, worker_url) as (app_db, worker_db):
        job = await enqueue(app_db, INGEST_VERSION, version)
        async with running_worker(worker_db, _registry({INGEST_VERSION: handler})):
            await until(lambda: _job(migrator_url, job)["status"] == "succeeded", 30)
    # Never recovered by the sweep (it runs every 0.2 s): one attempt, one token.
    row = _job(migrator_url, job)
    assert (row["attempts"], row["token"]) == (1, 1)


@pytest.mark.asyncio
async def test_a_lost_lease_cancels_the_handler_without_a_commit_and_recovery_retries(
    migrated: Config, app_url: SecretStr, worker_url: SecretStr, migrator_url: SecretStr
) -> None:
    version = _seed_version(migrator_url)
    cancelled: list[bool] = []
    committed: list[str] = []

    async def handler(job: ClaimedJob) -> Completion:
        if job.attempts == 1:
            try:
                await asyncio.Event().wait()  # hangs until the lease is lost
            except asyncio.CancelledError:
                cancelled.append(True)
                raise

        parse = _parse_completion(version)

        async def completion(session: Any) -> None:
            committed.append(f"attempt {job.attempts}")
            await parse(session)

        return completion

    async with databases(app_url, worker_url) as (app_db, worker_db):
        job = await enqueue(app_db, INGEST_VERSION, version)
        async with running_worker(worker_db, _registry({INGEST_VERSION: handler})):
            await until(lambda: _job(migrator_url, job)["status"] == "running")
            await asyncio.sleep(0.5)
            _expire_lease(migrator_url, job)  # the next heartbeat finds it expired
            await until(lambda: _job(migrator_url, job)["status"] == "succeeded", 30)
    assert cancelled == [True]
    assert committed == ["attempt 2"]
    assert _job(migrator_url, job)["token"] == 2


@pytest.mark.asyncio
async def test_no_transaction_is_open_while_a_handler_runs(
    migrated: Config, app_url: SecretStr, worker_url: SecretStr, migrator_url: SecretStr
) -> None:
    version = _seed_version(migrator_url)
    observed: list[tuple[int, int]] = []

    async def handler(job: ClaimedJob) -> Completion:
        await asyncio.sleep(0.5)  # heartbeats and polls run meanwhile
        observed.append(await asyncio.to_thread(_worker_sessions, worker_url))
        return _parse_completion(_subject(job))

    async with databases(app_url, worker_url) as (app_db, worker_db):
        job = await enqueue(app_db, INGEST_VERSION, version)
        async with running_worker(worker_db, _registry({INGEST_VERSION: handler})):
            await until(lambda: _job(migrator_url, job)["status"] == "succeeded")
    assert observed
    assert all(visible >= 1 for visible, _ in observed)  # observer can see
    assert all(idle == 0 for _, idle in observed)


def _worker_sessions(url: SecretStr) -> tuple[int, int]:
    """(worker sessions whose state is visible, those idle in a transaction).

    Observed as ``aiel_worker`` itself (``url``): PostgreSQL shows ``state`` only
    for sessions the observer's role owns (or with ``pg_read_all_stats``), so an
    observer of another role sees no state at all and a check would pass vacuously.
    """
    from tests.integration.test_jobs import _query

    (row,) = _query(
        url,
        "SELECT count(*) FILTER (WHERE state IS NOT NULL), "
        "count(*) FILTER (WHERE state LIKE 'idle in transaction%') "
        "FROM pg_stat_activity WHERE usename = 'aiel_worker'",
    )
    return int(row[0]), int(row[1])


@pytest.mark.parametrize("concurrency", [1, 2])
@pytest.mark.asyncio
async def test_concurrency_bounds_the_jobs_run_at_once(
    migrated: Config,
    app_url: SecretStr,
    worker_url: SecretStr,
    migrator_url: SecretStr,
    concurrency: int,
) -> None:
    running = 0
    peak = 0

    async def handler(job: ClaimedJob) -> Completion:
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        await asyncio.sleep(0.6)
        running -= 1
        return _parse_completion(_subject(job))

    async with databases(app_url, worker_url) as (app_db, worker_db):
        jobs = [
            await enqueue(app_db, INGEST_VERSION, _seed_version(migrator_url))
            for _ in range(2)
        ]
        async with running_worker(
            worker_db, _registry({INGEST_VERSION: handler}), concurrency=concurrency
        ):
            await until(
                lambda: all(
                    _job(migrator_url, j)["status"] == "succeeded" for j in jobs
                )
            )
    assert peak == concurrency


@pytest.mark.asyncio
async def test_shutdown_waits_for_in_flight_work_without_claiming_more(
    migrated: Config, app_url: SecretStr, worker_url: SecretStr, migrator_url: SecretStr
) -> None:
    first_version, second_version = (
        _seed_version(migrator_url),
        _seed_version(migrator_url),
    )
    started = asyncio.Event()

    async def handler(job: ClaimedJob) -> Completion:
        started.set()
        await asyncio.sleep(0.8)
        return _parse_completion(job.subject_id or uuid.uuid4())

    async with databases(app_url, worker_url) as (app_db, worker_db):
        first = await enqueue(app_db, INGEST_VERSION, first_version)
        registry = _registry({INGEST_VERSION: handler})
        async with running_worker(worker_db, registry) as (_, stop, task):
            await started.wait()
            second = await enqueue(app_db, INGEST_VERSION, second_version)
            stop.set()  # in-flight work finishes; nothing new is claimed
            await asyncio.wait_for(task, timeout=20)
        assert _leaks(worker_db) == (0, [])
    assert _job(migrator_url, first)["status"] == "succeeded"
    assert _job(migrator_url, second)["status"] == "queued"


@pytest.mark.asyncio
async def test_a_bounded_shutdown_leaves_unfinished_work_recoverable_after_restart(
    migrated: Config, app_url: SecretStr, worker_url: SecretStr, migrator_url: SecretStr
) -> None:
    version = _seed_version(migrator_url)
    cancelled: list[bool] = []

    async def hanging(job: ClaimedJob) -> None:
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.append(True)
            raise

    async def healthy(job: ClaimedJob) -> Completion:
        return _parse_completion(version)

    async with databases(app_url, worker_url) as (app_db, worker_db):
        job = await enqueue(app_db, INGEST_VERSION, version)
        loop = asyncio.get_running_loop()
        async with running_worker(
            worker_db, _registry({INGEST_VERSION: hanging}), shutdown_timeout=0.5
        ) as (_, stop, task):
            await until(lambda: _job(migrator_url, job)["status"] == "running")
            began = loop.time()
            stop.set()
            await asyncio.wait_for(task, timeout=20)
            assert loop.time() - began < 5  # bounded, not waiting for the hang
        assert cancelled == [True]
        assert _leaks(worker_db) == (0, [])
        # Interrupted, not lost: still running with its lease, never succeeded.
        assert _job(migrator_url, job)["status"] == "running"
        assert _version_row(migrator_url, version)[0] == "processing"

        # A restarted worker recovers it once the lease has expired.
        _expire_lease(migrator_url, job)
        async with running_worker(worker_db, _registry({INGEST_VERSION: healthy})):
            await until(lambda: _job(migrator_url, job)["status"] == "succeeded", 30)
    row = _job(migrator_url, job)
    assert (row["attempts"], row["token"]) == (2, 2)
    assert _version_row(migrator_url, version)[0] == "parsed"


@pytest.mark.asyncio
async def test_a_worker_stopped_before_it_starts_returns_promptly_and_cleanly(
    migrated: Config, worker_url: SecretStr
) -> None:
    async with databases(worker_url) as (worker_db,):
        async with running_worker(worker_db, _registry({})) as (_, stop, task):
            stop.set()
            await asyncio.wait_for(task, timeout=10)
        assert _leaks(worker_db) == (0, [])


@pytest.mark.asyncio
async def test_a_claim_returned_after_the_stop_signal_is_never_started() -> None:
    """A claim already in flight when stop is set stays running (lease recovery)."""
    stop = asyncio.Event()
    claim_started = asyncio.Event()
    release_claim = asyncio.Event()
    calls: list[str] = []
    job = ClaimedJob(
        uuid.uuid4(), INGEST_VERSION, uuid.uuid4(), 1, 1, 3, datetime.now(UTC)
    )

    class StubEngine:
        policy = FAST

        async def claim(self) -> ClaimedJob | None:
            claim_started.set()
            await release_claim.wait()
            return job

        async def start(self, claimed: ClaimedJob) -> Outcome:
            calls.append("start")
            return Outcome.PROCEED

        async def heartbeat(self, claimed: ClaimedJob) -> bool:
            calls.append("heartbeat")
            return True

        async def recover_expired(self) -> int:
            return 0

    async def handler(claimed: ClaimedJob) -> None:
        calls.append("handler")

    worker = JobWorker(
        StubEngine(),  # type: ignore[arg-type]
        _registry({INGEST_VERSION: handler}),
        poll_interval=0.05,
        recovery_interval=0.05,
        shutdown_timeout=5.0,
    )
    run = asyncio.create_task(worker.run(stop))
    await claim_started.wait()
    stop.set()  # the claim is in flight
    release_claim.set()
    await asyncio.wait_for(run, timeout=5)
    assert calls == []


@asynccontextmanager
async def _open_worker_transaction(url: SecretStr) -> AsyncIterator[None]:
    """Hold one worker transaction open (idle in transaction) until the block ends."""
    engine = create_migration_engine(url)
    try:
        with engine.connect() as connection:
            transaction = connection.begin()
            connection.execute(text("SELECT 1"))
            try:
                yield
            finally:
                transaction.rollback()
    finally:
        engine.dispose()


@pytest.mark.asyncio
async def test_the_transaction_observer_detects_a_deliberately_open_worker_transaction(
    migrated: Config, worker_url: SecretStr, migrator_url: SecretStr
) -> None:
    """Negative control: the observer reports an open worker transaction, then not."""
    before = await asyncio.to_thread(_worker_sessions, worker_url)
    async with _open_worker_transaction(worker_url):
        during = await asyncio.to_thread(_worker_sessions, worker_url)
    after = await asyncio.to_thread(_worker_sessions, worker_url)
    assert before[1] == 0
    assert during[1] >= 1
    assert after[1] == 0
