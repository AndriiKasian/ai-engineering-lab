"""The durable job queue against real PostgreSQL (Block 4.3; ADR-0010 D3).

Every claim, heartbeat, expiry and commit runs as the real least-privilege roles
(``aiel_app`` enqueues, cancels and retries; ``aiel_worker`` claims and settles).
Lease expiry is produced by moving ``lease_expires_at`` into the past as the table
owner, never by sleeping, and the database clock judges it. Races are made
deterministic by holding row locks in a separate transaction.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import pytest
from alembic.config import Config
from pydantic import SecretStr
from sqlalchemy import text

from app.infrastructure.database import Database, create_database
from app.infrastructure.database.migrations import create_migration_engine
from app.infrastructure.jobs import (
    CLEANUP_ORPHANS,
    CLEANUP_VERSION,
    INGEST_VERSION,
    ClaimedJob,
    Completion,
    HandlerRegistry,
    JobEngine,
    JobPolicy,
    cancel_queued_job,
    enqueue_job,
)
from app.infrastructure.jobs.worker import Outcome
from app.modules.ingestion import (
    RetryResult,
    ingestion_job_kinds,
    retry_failed_ingestion,
)
from app.modules.knowledge import (
    begin_processing,
    fail_version,
    reopen_failed_version,
    schedule_retry,
)

POLICY = JobPolicy()  # the approved 60 s lease, 10 s heartbeat, 5 s and 30 s backoff


# --- helpers ---------------------------------------------------------------


def _query(url: SecretStr, sql: str, **parameters: object) -> list[tuple[Any, ...]]:
    engine = create_migration_engine(url)
    try:
        with engine.connect() as connection:
            return [tuple(row) for row in connection.execute(text(sql), parameters)]
    finally:
        engine.dispose()


def _execute(url: SecretStr, sql: str, **parameters: object) -> None:
    engine = create_migration_engine(url)
    try:
        with engine.begin() as connection:
            connection.execute(text(sql), parameters)
    finally:
        engine.dispose()


def _seed_version(
    url: SecretStr, *, deleted: bool = False, status: str = "uploaded"
) -> uuid.UUID:
    collection, document, version = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    _execute(
        url,
        "INSERT INTO aiel.collections (id, owner_kind, owner_id, name) "
        "VALUES (:c, 'demo', gen_random_uuid(), 'seed')",
        c=collection,
    )
    _execute(
        url,
        "INSERT INTO aiel.documents (id, collection_id, title) VALUES (:d, :c, 't')",
        d=document,
        c=collection,
    )
    _execute(
        url,
        "INSERT INTO aiel.document_versions (id, document_id, version_number, status, "
        "storage_key, filename, media_type, size_bytes, sha256, deleted_at) VALUES "
        "(:v, :d, 1, :status, :key, 'a.pdf', 'application/pdf', 1000, "
        "decode(repeat('ab', 32), 'hex'), CASE WHEN :deleted THEN now() END)",
        v=version,
        d=document,
        status="deleted" if deleted else status,
        key=uuid.uuid4().hex,
        deleted=deleted,
    )
    return version


def _version_row(url: SecretStr, version: uuid.UUID) -> tuple[Any, ...]:
    (row,) = _query(
        url,
        "SELECT status, failure_code, deleted_at, object_removed_at, size_bytes "
        "FROM aiel.document_versions WHERE id = :v",
        v=version,
    )
    return row


def _job(url: SecretStr, job: uuid.UUID) -> dict[str, Any]:
    (row,) = _query(
        url,
        "SELECT status, attempts, fencing_token, failure_code, "
        "lease_expires_at IS NOT NULL, finished_at IS NOT NULL, "
        "heartbeat_at IS NOT NULL FROM aiel.jobs WHERE id = :j",
        j=job,
    )
    return dict(
        zip(
            ("status", "attempts", "token", "code", "leased", "finished", "beat"),
            row,
            strict=True,
        )
    )


def _seconds_until_due(url: SecretStr, job: uuid.UUID) -> float:
    (row,) = _query(
        url,
        "SELECT extract(epoch FROM run_after - clock_timestamp()) FROM aiel.jobs "
        "WHERE id = :j",
        j=job,
    )
    return float(row[0])


def _expire_lease(url: SecretStr, job: uuid.UUID) -> None:
    """Move the lease into the past (database clock), as the table owner."""
    _execute(
        url,
        "UPDATE aiel.jobs SET "
        "lease_expires_at = clock_timestamp() - interval '1 second' WHERE id = :j",
        j=job,
    )


def _mark_deleted(url: SecretStr, version: uuid.UUID) -> None:
    _execute(
        url,
        "UPDATE aiel.document_versions SET status = 'deleted', deleted_at = now() "
        "WHERE id = :v",
        v=version,
    )


def _set_job(url: SecretStr, job: uuid.UUID, assignment: str) -> None:
    # ``assignment`` is a literal written in this file, never external input.
    _execute(
        url,
        "UPDATE aiel.jobs SET " + assignment + " WHERE id = :j",  # noqa: S608
        j=job,
    )


def _make_due(url: SecretStr, job: uuid.UUID) -> None:
    _execute(
        url, "UPDATE aiel.jobs SET run_after = clock_timestamp() WHERE id = :j", j=job
    )


async def _noop(job: ClaimedJob) -> None:
    return None


def registry_with_handlers(*kinds: str) -> HandlerRegistry:
    """The ingestion specs, with a no-op handler for each of ``kinds`` only."""
    registry = HandlerRegistry()
    for spec in ingestion_job_kinds():
        registry.register_spec(spec)
    for kind in kinds:
        registry.register_handler(kind, _noop)
    return registry


ALL_KINDS = (INGEST_VERSION, CLEANUP_VERSION, CLEANUP_ORPHANS)


@asynccontextmanager
async def databases(*urls: SecretStr) -> AsyncIterator[tuple[Database, ...]]:
    opened = [create_database(url) for url in urls]
    try:
        yield tuple(opened)
    finally:
        for database in opened:
            await database.dispose()


async def enqueue(
    database: Database, kind: str, subject: uuid.UUID | None
) -> uuid.UUID:
    async with database.session_factory() as session, session.begin():
        job = await enqueue_job(session, kind, subject)
    assert job is not None
    return job


async def claim_and_get(engine: JobEngine, job: uuid.UUID) -> ClaimedJob:
    claimed = await engine.claim()
    assert claimed is not None
    assert claimed.id == job
    return claimed


# --- claiming --------------------------------------------------------------


@pytest.mark.asyncio
async def test_two_independent_workers_never_claim_the_same_job(
    migrated: Config, app_url: SecretStr, worker_url: SecretStr, migrator_url: SecretStr
) -> None:
    version = _seed_version(migrator_url)
    async with databases(app_url, worker_url) as (app_db, worker_db):
        job = await enqueue(app_db, INGEST_VERSION, version)
        engines = [
            JobEngine(worker_db.session_factory, registry_with_handlers(*ALL_KINDS))
            for _ in range(8)
        ]
        results = await asyncio.gather(*(engine.claim() for engine in engines))
    claimed = [r for r in results if r is not None]
    assert [c.id for c in claimed] == [job]
    assert (claimed[0].attempts, claimed[0].fencing_token) == (1, 1)
    assert _job(migrator_url, job)["status"] == "running"


@pytest.mark.asyncio
async def test_different_jobs_are_claimed_concurrently_and_locked_rows_are_skipped(
    migrated: Config, app_url: SecretStr, worker_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with databases(app_url, worker_url) as (app_db, worker_db):
        jobs = [
            await enqueue(app_db, INGEST_VERSION, _seed_version(migrator_url))
            for _ in range(6)
        ]
        engines = [
            JobEngine(worker_db.session_factory, registry_with_handlers(*ALL_KINDS))
            for _ in range(6)
        ]
        results = await asyncio.gather(*(engine.claim() for engine in engines))
        assert sorted(r.id for r in results if r) == sorted(jobs)

        # A row another transaction holds is skipped, not waited for.
        first = await enqueue(app_db, INGEST_VERSION, _seed_version(migrator_url))
        second = await enqueue(app_db, INGEST_VERSION, _seed_version(migrator_url))
        holder = worker_db.session_factory()
        async with holder, holder.begin():
            await holder.execute(
                text("SELECT id FROM jobs WHERE id = :j FOR UPDATE"), {"j": first}
            )
            engine = JobEngine(
                worker_db.session_factory, registry_with_handlers(*ALL_KINDS)
            )
            skipped = await asyncio.wait_for(engine.claim(), timeout=10)
        assert skipped is not None
        assert skipped.id == second


@pytest.mark.asyncio
async def test_delayed_exhausted_finished_and_unhandled_jobs_are_not_claimable(
    migrated: Config, app_url: SecretStr, worker_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with databases(app_url, worker_url) as (app_db, worker_db):
        delayed = await enqueue(app_db, INGEST_VERSION, _seed_version(migrator_url))
        exhausted = await enqueue(app_db, INGEST_VERSION, _seed_version(migrator_url))
        cancelled = await enqueue(app_db, INGEST_VERSION, _seed_version(migrator_url))
        unhandled = await enqueue(
            app_db, CLEANUP_VERSION, _seed_version(migrator_url, deleted=True)
        )
        _execute(
            migrator_url,
            "UPDATE aiel.jobs SET run_after = now() + interval '1 hour' WHERE id = :j",
            j=delayed,
        )
        _execute(
            migrator_url,
            "UPDATE aiel.jobs SET attempts = max_attempts WHERE id = :j",
            j=exhausted,
        )
        _execute(
            migrator_url,
            "UPDATE aiel.jobs SET status = 'cancelled', "
            "finished_at = now() WHERE id = :j",
            j=cancelled,
        )

        only_ingest = JobEngine(
            worker_db.session_factory, registry_with_handlers(INGEST_VERSION)
        )
        assert await only_ingest.claim() is None  # nothing eligible
        # The cleanup job is due, but this worker has no handler for its kind.
        assert _job(migrator_url, unhandled)["status"] == "queued"
        assert _job(migrator_url, exhausted)["attempts"] == 3
        engine = JobEngine(
            worker_db.session_factory, registry_with_handlers(CLEANUP_VERSION)
        )
        claimed = await engine.claim()
        assert claimed is not None
        assert claimed.id == unhandled


@pytest.mark.asyncio
async def test_a_lifecycle_job_is_enqueued_once_per_kind_and_subject(
    migrated: Config, app_url: SecretStr, migrator_url: SecretStr
) -> None:
    version = _seed_version(migrator_url)
    async with databases(app_url) as (app_db,):

        async def attempt(kind: str, subject: uuid.UUID | None) -> uuid.UUID | None:
            async with app_db.session_factory() as session, session.begin():
                return await enqueue_job(session, kind, subject)

        assert await attempt(INGEST_VERSION, version) is not None
        assert await attempt(INGEST_VERSION, version) is None
        assert await attempt(CLEANUP_VERSION, version) is not None
        assert await attempt(CLEANUP_ORPHANS, None) is not None
        assert await attempt(CLEANUP_ORPHANS, None) is None  # one active at a time
    assert _query(migrator_url, "SELECT count(*) FROM aiel.jobs") == [(3,)]


# --- heartbeat and fencing -------------------------------------------------


@pytest.mark.asyncio
async def test_heartbeat_extends_only_the_current_unexpired_lease(
    migrated: Config, app_url: SecretStr, worker_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with databases(app_url, worker_url) as (app_db, worker_db):
        job = await enqueue(app_db, CLEANUP_ORPHANS, None)
        engine = JobEngine(
            worker_db.session_factory, registry_with_handlers(*ALL_KINDS)
        )
        claimed = await claim_and_get(engine, job)
        before = _query(
            migrator_url, "SELECT lease_expires_at FROM aiel.jobs WHERE id = :j", j=job
        )

        assert await engine.heartbeat(claimed) is True
        after = _query(
            migrator_url, "SELECT lease_expires_at FROM aiel.jobs WHERE id = :j", j=job
        )
        assert after[0][0] >= before[0][0]

        stale = ClaimedJob(
            claimed.id,
            claimed.kind,
            None,
            claimed.fencing_token - 1,
            1,
            3,
            claimed.lease_expires_at,
        )
        assert await engine.heartbeat(stale) is False  # a stale token never renews

        _expire_lease(migrator_url, job)
        expired = _query(
            migrator_url, "SELECT lease_expires_at FROM aiel.jobs WHERE id = :j", j=job
        )
        assert (
            await engine.heartbeat(claimed) is False
        )  # an expired lease is not renewed
        assert (
            _query(
                migrator_url,
                "SELECT lease_expires_at FROM aiel.jobs WHERE id = :j",
                j=job,
            )
            == expired
        )


@pytest.mark.asyncio
async def test_stale_fencing_tokens_cannot_renew_or_commit(
    migrated: Config, app_url: SecretStr, worker_url: SecretStr, migrator_url: SecretStr
) -> None:
    version = _seed_version(migrator_url)
    committed: list[str] = []

    async def completion(session: Any) -> None:
        committed.append("written")
        await _parse(version)(session)

    async with databases(app_url, worker_url) as (app_db, worker_db):
        engine = JobEngine(
            worker_db.session_factory, registry_with_handlers(*ALL_KINDS)
        )
        job = await enqueue(app_db, INGEST_VERSION, version)
        first = await claim_and_get(engine, job)
        assert await engine.start(first) is Outcome.PROCEED
        _expire_lease(migrator_url, job)
        assert await engine.recover_expired() == 1
        _make_due(migrator_url, job)
        second = await claim_and_get(engine, job)
        assert (first.fencing_token, second.fencing_token) == (1, 2)

        stale_completion: Completion = completion
        assert await engine.heartbeat(first) is False
        assert await engine.complete(first, stale_completion) is Outcome.LOST
        assert await engine.fail(first, "late", retryable=True) is Outcome.LOST
        assert committed == []
        assert _job(migrator_url, job)["status"] == "running"
        assert _job(migrator_url, job)["token"] == 2

        assert await engine.start(second) is Outcome.PROCEED
        assert await engine.complete(second, stale_completion) is Outcome.SUCCEEDED
    assert committed == ["written"]
    assert _job(migrator_url, job)["status"] == "succeeded"


# --- expiry, backoff and exhaustion ----------------------------------------


@pytest.mark.asyncio
async def test_expired_leases_back_off_and_exhaustion_fails_job_and_version(
    migrated: Config, app_url: SecretStr, worker_url: SecretStr, migrator_url: SecretStr
) -> None:
    version = _seed_version(migrator_url)
    async with databases(app_url, worker_url) as (app_db, worker_db):
        engine = JobEngine(
            worker_db.session_factory, registry_with_handlers(*ALL_KINDS)
        )
        job = await enqueue(app_db, INGEST_VERSION, version)

        # Attempt 1: claimed and started, then the worker dies.
        claimed = await claim_and_get(engine, job)
        assert await engine.start(claimed) is Outcome.PROCEED
        assert _version_row(migrator_url, version)[0] == "processing"
        _expire_lease(migrator_url, job)
        assert await engine.recover_expired() == 1
        row = _job(migrator_url, job)
        assert (row["status"], row["attempts"], row["code"], row["leased"]) == (
            "queued",
            1,
            "lease_expired",
            False,
        )
        assert 3.5 < _seconds_until_due(migrator_url, job) <= 5.0  # 5 s backoff
        assert _version_row(migrator_url, version)[0] == "retry_pending"
        assert await engine.claim() is None  # not due yet

        # Attempt 2.
        _make_due(migrator_url, job)
        claimed = await claim_and_get(engine, job)
        assert await engine.start(claimed) is Outcome.PROCEED
        _expire_lease(migrator_url, job)
        assert await engine.recover_expired() == 1
        assert 28.0 < _seconds_until_due(migrator_url, job) <= 30.0  # 30 s backoff
        assert _version_row(migrator_url, version)[0] == "retry_pending"

        # Attempt 3 exhausts: the job and the version fail together.
        _make_due(migrator_url, job)
        claimed = await claim_and_get(engine, job)
        assert (claimed.attempts, claimed.fencing_token) == (3, 3)
        _expire_lease(migrator_url, job)
        assert await engine.recover_expired() == 1
        row = _job(migrator_url, job)
        assert (row["status"], row["code"], row["leased"], row["finished"]) == (
            "failed",
            "lease_expired",
            False,
            True,
        )
        status, code, *_ = _version_row(migrator_url, version)
        assert (status, code) == ("failed", "lease_expired")
        _make_due(migrator_url, job)
        assert await engine.claim() is None  # exhausted jobs are never claimable


@pytest.mark.asyncio
async def test_a_crash_between_claim_and_processing_is_recoverable(
    migrated: Config, app_url: SecretStr, worker_url: SecretStr, migrator_url: SecretStr
) -> None:
    version = _seed_version(migrator_url)
    async with databases(app_url, worker_url) as (app_db, worker_db):
        engine = JobEngine(
            worker_db.session_factory, registry_with_handlers(*ALL_KINDS)
        )
        job = await enqueue(app_db, INGEST_VERSION, version)
        await claim_and_get(engine, job)  # the worker dies before ``start``
        assert _version_row(migrator_url, version)[0] == "uploaded"
        _expire_lease(migrator_url, job)
        assert await engine.recover_expired() == 1
        assert _job(migrator_url, job)["status"] == "queued"
        assert _version_row(migrator_url, version)[0] == "retry_pending"

        # Exhausted before it ever started: failed from ``uploaded`` too.
        other = _seed_version(migrator_url)
        other_job = await enqueue(app_db, INGEST_VERSION, other)
        _execute(
            migrator_url, "UPDATE aiel.jobs SET attempts = 2 WHERE id = :j", j=other_job
        )
        claimed = await claim_and_get(engine, other_job)
        assert claimed.attempts == 3
        _expire_lease(migrator_url, other_job)
        assert await engine.recover_expired() == 1
        assert _job(migrator_url, other_job)["status"] == "failed"
        assert _version_row(migrator_url, other)[0] == "failed"


@pytest.mark.asyncio
async def test_transient_failures_retry_and_permanent_ones_fail_at_once(
    migrated: Config, app_url: SecretStr, worker_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with databases(app_url, worker_url) as (app_db, worker_db):
        engine = JobEngine(
            worker_db.session_factory, registry_with_handlers(*ALL_KINDS)
        )
        version = _seed_version(migrator_url)
        job = await enqueue(app_db, INGEST_VERSION, version)
        claimed = await claim_and_get(engine, job)
        await engine.start(claimed)
        assert (
            await engine.fail(claimed, "storage_read", retryable=True)
            is Outcome.RETRY_SCHEDULED
        )
        assert _job(migrator_url, job)["code"] == "storage_read"
        assert _version_row(migrator_url, version)[0] == "retry_pending"

        _make_due(migrator_url, job)
        claimed = await claim_and_get(engine, job)
        await engine.start(claimed)
        assert (
            await engine.fail(claimed, "invalid_content", retryable=False)
            is Outcome.FAILED
        )
        assert _job(migrator_url, job)["status"] == "failed"
        assert _version_row(migrator_url, version)[:2] == ("failed", "invalid_content")


# --- manual retry ----------------------------------------------------------


@pytest.mark.asyncio
async def test_manual_retry_requires_a_failed_live_version_and_never_resets_fencing(
    migrated: Config, app_url: SecretStr, worker_url: SecretStr, migrator_url: SecretStr
) -> None:
    version = _seed_version(migrator_url)
    async with databases(app_url, worker_url) as (app_db, worker_db):
        engine = JobEngine(
            worker_db.session_factory, registry_with_handlers(*ALL_KINDS)
        )
        job = await enqueue(app_db, INGEST_VERSION, version)

        async def retry(target: uuid.UUID) -> RetryResult:
            async with app_db.session_factory() as session, session.begin():
                return await retry_failed_ingestion(session, target)

        # Not failed yet: refused, nothing changes.
        assert await retry(version) is RetryResult.NOT_FAILED
        assert await retry(uuid.uuid4()) is RetryResult.MISSING

        for _ in range(3):  # exhaust the three attempts
            _make_due(migrator_url, job)
            claimed = await claim_and_get(engine, job)
            await engine.start(claimed)
            await engine.fail(claimed, "storage_read", retryable=True)
        assert _job(migrator_url, job)["status"] == "failed"
        assert _job(migrator_url, job)["token"] == 3

        assert await retry(version) is RetryResult.RETRIED
        row = _job(migrator_url, job)
        assert (row["status"], row["attempts"], row["token"], row["code"]) == (
            "queued",
            0,
            3,
            None,  # a fresh budget, the same fencing token
        )
        assert _version_row(migrator_url, version)[:2] == ("retry_pending", None)
        claimed = await claim_and_get(engine, job)
        assert claimed.fencing_token == 4  # the next claim increments it
        assert await retry(version) is RetryResult.NOT_FAILED

        # A failed version that was deleted is never reopened.
        deleted = _seed_version(migrator_url)
        _execute(
            migrator_url,
            "UPDATE aiel.document_versions SET failure_code = 'x_code', "
            "status = 'failed' WHERE id = :v",
            v=deleted,
        )
        deleted_job = await enqueue(app_db, INGEST_VERSION, deleted)
        _execute(
            migrator_url,
            "UPDATE aiel.jobs SET status = 'failed', failure_code = 'x', "
            "finished_at = now() WHERE id = :j",
            j=deleted_job,
        )
        _mark_deleted(migrator_url, deleted)
        assert await retry(deleted) is RetryResult.DELETED
        assert _job(migrator_url, deleted_job)["status"] == "failed"
        assert _version_row(migrator_url, deleted)[0] == "deleted"


# --- cleanup jobs and orphan jobs ------------------------------------------


@pytest.mark.asyncio
async def test_failed_or_retried_cleanup_keeps_the_deleted_version_and_accounting(
    migrated: Config, app_url: SecretStr, worker_url: SecretStr, migrator_url: SecretStr
) -> None:
    version = _seed_version(migrator_url, deleted=True)
    before = _version_row(migrator_url, version)
    async with databases(app_url, worker_url) as (app_db, worker_db):
        engine = JobEngine(
            worker_db.session_factory, registry_with_handlers(*ALL_KINDS)
        )
        job = await enqueue(app_db, CLEANUP_VERSION, version)

        claimed = await claim_and_get(engine, job)
        assert await engine.start(claimed) is Outcome.PROCEED
        assert (
            await engine.fail(claimed, "storage_unlink", retryable=True)
            is Outcome.RETRY_SCHEDULED
        )
        assert _version_row(migrator_url, version) == before

        _make_due(migrator_url, job)
        claimed = await claim_and_get(engine, job)
        _expire_lease(migrator_url, job)
        assert await engine.recover_expired() == 1  # expiry: job only
        assert _version_row(migrator_url, version) == before

        _make_due(migrator_url, job)
        claimed = await claim_and_get(engine, job)
        assert (
            await engine.fail(claimed, "storage_unlink", retryable=True)
            is Outcome.FAILED
        )
        assert _job(migrator_url, job)["status"] == "failed"
    # Still deleted, the object not yet removed: its bytes stay counted.
    assert _version_row(migrator_url, version) == before
    assert before[0] == "deleted"
    assert before[3] is None


@pytest.mark.asyncio
async def test_a_cleanup_job_needs_a_deleted_version(
    migrated: Config, app_url: SecretStr, worker_url: SecretStr, migrator_url: SecretStr
) -> None:
    live = _seed_version(migrator_url)
    async with databases(app_url, worker_url) as (app_db, worker_db):
        engine = JobEngine(
            worker_db.session_factory, registry_with_handlers(*ALL_KINDS)
        )
        job = await enqueue(app_db, CLEANUP_VERSION, live)
        claimed = await claim_and_get(engine, job)
        assert await engine.start(claimed) is Outcome.FAILED
    assert _job(migrator_url, job)["code"] == "subject_state_invalid"
    assert _version_row(migrator_url, live)[0] == "uploaded"


@pytest.mark.asyncio
async def test_orphan_job_transitions_need_no_version_lookup(
    migrated: Config, app_url: SecretStr, worker_url: SecretStr, migrator_url: SecretStr
) -> None:
    from sqlalchemy import event

    statements: list[str] = []
    async with databases(app_url, worker_url) as (app_db, worker_db):
        event.listen(
            worker_db.engine.sync_engine,
            "before_cursor_execute",
            lambda conn, cursor, statement, *_: statements.append(statement),
        )
        engine = JobEngine(
            worker_db.session_factory, registry_with_handlers(*ALL_KINDS)
        )
        job = await enqueue(app_db, CLEANUP_ORPHANS, None)

        claimed = await claim_and_get(engine, job)
        assert await engine.start(claimed) is Outcome.PROCEED
        assert (
            await engine.fail(claimed, "storage_list", retryable=True)
            is Outcome.RETRY_SCHEDULED
        )
        _make_due(migrator_url, job)
        claimed = await claim_and_get(engine, job)
        _expire_lease(migrator_url, job)
        assert await engine.recover_expired() == 1
        _make_due(migrator_url, job)
        claimed = await claim_and_get(engine, job)
        assert await engine.complete(claimed, None) is Outcome.SUCCEEDED
        # A new periodic job can be enqueued once the last one finished.
        assert await enqueue(app_db, CLEANUP_ORPHANS, None) != job
    assert statements
    assert not any("document_versions" in s or "documents" in s for s in statements)
    assert _job(migrator_url, job)["status"] == "succeeded"


# --- deletion and obsolete jobs --------------------------------------------


@pytest.mark.asyncio
async def test_deletion_cancels_queued_jobs_and_never_lets_a_job_resurrect_a_version(
    migrated: Config, app_url: SecretStr, worker_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with databases(app_url, worker_url) as (app_db, worker_db):
        engine = JobEngine(
            worker_db.session_factory, registry_with_handlers(*ALL_KINDS)
        )
        ran: list[str] = []

        async def completion(session: Any) -> None:
            ran.append("completion")

        # (a) a queued job is cancelled by the application role; a running one is not.
        queued_version = _seed_version(migrator_url)
        queued = await enqueue(app_db, INGEST_VERSION, queued_version)
        async with app_db.session_factory() as session, session.begin():
            assert await cancel_queued_job(session, INGEST_VERSION, queued_version)
        assert _job(migrator_url, queued)["status"] == "cancelled"
        assert await engine.claim() is None

        running_version = _seed_version(migrator_url)
        running = await enqueue(app_db, INGEST_VERSION, running_version)
        claimed = await claim_and_get(engine, running)
        async with app_db.session_factory() as session, session.begin():
            assert not await cancel_queued_job(session, INGEST_VERSION, running_version)
        assert _job(migrator_url, running)["status"] == "running"

        # (b) the version is deleted under a running job: no result can commit; the
        # job is cancelled and its lease cleared; the version stays deleted.
        _mark_deleted(migrator_url, running_version)
        assert await engine.complete(claimed, completion) is Outcome.CANCELLED
        row = _job(migrator_url, running)
        assert (row["status"], row["leased"], row["finished"], row["code"]) == (
            "cancelled",
            False,
            True,
            "subject_deleted",
        )
        assert _version_row(migrator_url, running_version)[0] == "deleted"
        assert ran == []

        # (c) the first fenced step of a job whose version was deleted meanwhile.
        late_version = _seed_version(migrator_url)
        late = await enqueue(app_db, INGEST_VERSION, late_version)
        claimed = await claim_and_get(engine, late)
        _mark_deleted(migrator_url, late_version)
        assert await engine.start(claimed) is Outcome.CANCELLED
        assert _version_row(migrator_url, late_version)[0] == "deleted"

        # (d) an expired obsolete job is cancelled by recovery, not requeued.
        stale_version = _seed_version(migrator_url)
        stale = await enqueue(app_db, INGEST_VERSION, stale_version)
        await claim_and_get(engine, stale)
        _mark_deleted(migrator_url, stale_version)
        _expire_lease(migrator_url, stale)
        assert await engine.recover_expired() == 1
        assert _job(migrator_url, stale)["status"] == "cancelled"
        assert _version_row(migrator_url, stale_version)[0] == "deleted"

        # (e) no lifecycle operation moves a deleted version.
        for version in (running_version, late_version, stale_version):
            async with worker_db.session_factory() as session, session.begin():
                assert not await begin_processing(session, version)
                assert not await schedule_retry(session, version)
                assert not await fail_version(session, version, "x_code")
                assert not await reopen_failed_version(session, version)
            assert _version_row(migrator_url, version)[0] == "deleted"


# --- races -----------------------------------------------------------------


@asynccontextmanager
async def _deleting(url: SecretStr, version: uuid.UUID) -> AsyncIterator[asyncio.Event]:
    """Hold an uncommitted deletion of ``version`` (its row lock) until released."""
    release = asyncio.Event()
    started = asyncio.Event()

    async def hold() -> None:
        async with (
            databases(url) as (database,),
            database.session_factory() as session,
            session.begin(),
        ):
            await session.execute(
                text(
                    "UPDATE document_versions SET status = 'deleted', "
                    "deleted_at = now() WHERE id = :v"
                ),
                {"v": version},
            )
            started.set()
            await release.wait()

    task = asyncio.create_task(hold())
    await started.wait()
    try:
        yield release
    finally:
        release.set()
        await task


@pytest.mark.asyncio
async def test_a_result_commit_racing_a_deletion_sees_the_deletion(
    migrated: Config, app_url: SecretStr, worker_url: SecretStr, migrator_url: SecretStr
) -> None:
    version = _seed_version(migrator_url)
    ran: list[str] = []

    async def completion(session: Any) -> None:
        ran.append("completion")

    async with databases(app_url, worker_url) as (app_db, worker_db):
        engine = JobEngine(
            worker_db.session_factory, registry_with_handlers(*ALL_KINDS)
        )
        job = await enqueue(app_db, INGEST_VERSION, version)
        claimed = await claim_and_get(engine, job)
        await engine.start(claimed)
        async with _deleting(migrator_url, version) as release:
            commit = asyncio.create_task(engine.complete(claimed, completion))
            done, _ = await asyncio.wait({commit}, timeout=0.5)
            assert not done  # blocked on the version lock the deletion holds
            release.set()
            outcome = await asyncio.wait_for(commit, timeout=10)
    assert outcome is Outcome.CANCELLED
    assert ran == []
    assert _version_row(migrator_url, version)[0] == "deleted"
    assert _job(migrator_url, job)["status"] == "cancelled"


@pytest.mark.asyncio
async def test_recovery_racing_a_deletion_cancels_instead_of_requeueing(
    migrated: Config, app_url: SecretStr, worker_url: SecretStr, migrator_url: SecretStr
) -> None:
    version = _seed_version(migrator_url)
    async with databases(app_url, worker_url) as (app_db, worker_db):
        engine = JobEngine(
            worker_db.session_factory, registry_with_handlers(*ALL_KINDS)
        )
        job = await enqueue(app_db, INGEST_VERSION, version)
        await claim_and_get(engine, job)
        _expire_lease(migrator_url, job)
        async with _deleting(migrator_url, version) as release:
            recovery = asyncio.create_task(engine.recover_expired())
            done, _ = await asyncio.wait({recovery}, timeout=0.5)
            assert not done
            release.set()
            assert await asyncio.wait_for(recovery, timeout=10) == 1
    assert _job(migrator_url, job)["status"] == "cancelled"
    assert _version_row(migrator_url, version)[0] == "deleted"


@pytest.mark.asyncio
async def test_concurrent_recovery_settles_an_expired_job_exactly_once(
    migrated: Config, app_url: SecretStr, worker_url: SecretStr, migrator_url: SecretStr
) -> None:
    version = _seed_version(migrator_url)
    async with databases(app_url, worker_url) as (app_db, worker_db):
        engines = [
            JobEngine(worker_db.session_factory, registry_with_handlers(*ALL_KINDS))
            for _ in range(5)
        ]
        job = await enqueue(app_db, INGEST_VERSION, version)
        await claim_and_get(engines[0], job)
        _expire_lease(migrator_url, job)
        settled = await asyncio.gather(*(e.recover_expired() for e in engines))
    assert sorted(settled) == [0, 0, 0, 0, 1]
    row = _job(migrator_url, job)
    assert (row["status"], row["attempts"]) == ("queued", 1)  # the backoff applied once
    assert 3.5 < _seconds_until_due(migrator_url, job) <= 5.0


@pytest.mark.asyncio
async def test_a_claim_and_a_cancellation_of_one_queued_job_are_consistent(
    migrated: Config, app_url: SecretStr, worker_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with databases(app_url, worker_url) as (app_db, worker_db):
        engine = JobEngine(
            worker_db.session_factory, registry_with_handlers(*ALL_KINDS)
        )
        # Cancellation first (uncommitted): the claim skips the locked row.
        first_version = _seed_version(migrator_url)
        first = await enqueue(app_db, INGEST_VERSION, first_version)
        holder = app_db.session_factory()
        async with holder, holder.begin():
            assert await cancel_queued_job(holder, INGEST_VERSION, first_version)
            assert await asyncio.wait_for(engine.claim(), timeout=10) is None
        assert _job(migrator_url, first)["status"] == "cancelled"
        assert await engine.claim() is None

        # Claim first (committed): the cancellation finds nothing to cancel.
        second_version = _seed_version(migrator_url)
        second = await enqueue(app_db, INGEST_VERSION, second_version)
        await claim_and_get(engine, second)
        async with app_db.session_factory() as session, session.begin():
            assert not await cancel_queued_job(session, INGEST_VERSION, second_version)
        assert _job(migrator_url, second)["status"] == "running"


# --- AIEL-4.3-FIX: lease validity is judged after the row lock --------------

SHORT = JobPolicy(lease_seconds=2.0, heartbeat_seconds=1.0, backoff_seconds=(5.0, 30.0))


@asynccontextmanager
async def _holding_job_lock(
    url: SecretStr, job: uuid.UUID
) -> AsyncIterator[asyncio.Event]:
    """Hold the job row lock without modifying the row, until released."""
    release = asyncio.Event()
    started = asyncio.Event()

    async def hold() -> None:
        async with (
            databases(url) as (database,),
            database.session_factory() as session,
            session.begin(),
        ):
            await session.execute(
                text("SELECT id FROM jobs WHERE id = :j FOR UPDATE"), {"j": job}
            )
            started.set()
            await release.wait()

    task = asyncio.create_task(hold())
    await started.wait()
    try:
        yield release
    finally:
        release.set()
        await task


async def _waiting_on_a_lock(url: SecretStr) -> None:
    deadline = asyncio.get_running_loop().time() + 10
    while asyncio.get_running_loop().time() < deadline:
        (row,) = _query(
            url,
            "SELECT count(*) FROM pg_locks WHERE NOT granted",
        )
        if row[0]:
            return
        await asyncio.sleep(0.05)
    raise AssertionError("no operation is waiting for a row lock")


async def _past_lease(url: SecretStr, job: uuid.UUID) -> None:
    deadline = asyncio.get_running_loop().time() + 10
    while asyncio.get_running_loop().time() < deadline:
        (row,) = _query(
            url,
            "SELECT clock_timestamp() > lease_expires_at FROM aiel.jobs WHERE id = :j",
            j=job,
        )
        if row[0]:
            return
        await asyncio.sleep(0.1)
    raise AssertionError("the lease did not expire")


@pytest.mark.asyncio
async def test_a_heartbeat_that_waited_for_the_lock_never_renews_an_expired_lease(
    migrated: Config, app_url: SecretStr, worker_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with databases(app_url, worker_url) as (app_db, worker_db):
        engine = JobEngine(
            worker_db.session_factory, registry_with_handlers(*ALL_KINDS), SHORT
        )
        job = await enqueue(app_db, CLEANUP_ORPHANS, None)
        claimed = await claim_and_get(engine, job)
        before = _query(
            migrator_url, "SELECT lease_expires_at FROM aiel.jobs WHERE id = :j", j=job
        )
        async with _holding_job_lock(migrator_url, job) as release:
            beat = asyncio.create_task(engine.heartbeat(claimed))  # lease still valid
            await _waiting_on_a_lock(migrator_url)
            assert not beat.done()
            await _past_lease(migrator_url, job)
            release.set()
            assert await asyncio.wait_for(beat, timeout=10) is False
    after = _query(
        migrator_url, "SELECT lease_expires_at FROM aiel.jobs WHERE id = :j", j=job
    )
    assert after == before


@pytest.mark.asyncio
async def test_a_result_that_waited_for_the_lock_after_expiry_is_lost(
    migrated: Config, app_url: SecretStr, worker_url: SecretStr, migrator_url: SecretStr
) -> None:
    version = _seed_version(migrator_url)
    ran: list[str] = []

    async def completion(session: Any) -> None:
        ran.append("completion")
        await session.execute(
            text("UPDATE document_versions SET page_count = 9 WHERE id = :v"),
            {"v": version},
        )

    async with databases(app_url, worker_url) as (app_db, worker_db):
        engine = JobEngine(
            worker_db.session_factory, registry_with_handlers(*ALL_KINDS), SHORT
        )
        job = await enqueue(app_db, INGEST_VERSION, version)
        claimed = await claim_and_get(engine, job)
        assert await engine.start(claimed) is Outcome.PROCEED
        before = _version_row(migrator_url, version)
        async with _holding_job_lock(migrator_url, job) as release:
            commit = asyncio.create_task(engine.complete(claimed, completion))
            await _waiting_on_a_lock(migrator_url)
            assert not commit.done()
            await _past_lease(migrator_url, job)
            release.set()
            assert await asyncio.wait_for(commit, timeout=10) is Outcome.LOST
    assert ran == []
    assert _version_row(migrator_url, version) == before
    assert _job(migrator_url, job)["status"] == "running"


@pytest.mark.asyncio
async def test_a_failure_that_waited_for_the_lock_after_expiry_is_lost(
    migrated: Config, app_url: SecretStr, worker_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with databases(app_url, worker_url) as (app_db, worker_db):
        engine = JobEngine(
            worker_db.session_factory, registry_with_handlers(*ALL_KINDS), SHORT
        )
        job = await enqueue(app_db, CLEANUP_ORPHANS, None)
        claimed = await claim_and_get(engine, job)
        async with _holding_job_lock(migrator_url, job) as release:
            failure = asyncio.create_task(engine.fail(claimed, "late", retryable=True))
            await _waiting_on_a_lock(migrator_url)
            await _past_lease(migrator_url, job)
            release.set()
            assert await asyncio.wait_for(failure, timeout=10) is Outcome.LOST
    assert _job(migrator_url, job)["status"] == "running"


@pytest.mark.asyncio
async def test_recovery_that_waited_for_the_lock_judges_expiry_after_it(
    migrated: Config, app_url: SecretStr, worker_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with databases(app_url, worker_url) as (app_db, worker_db):
        engine = JobEngine(
            worker_db.session_factory, registry_with_handlers(*ALL_KINDS), SHORT
        )
        job = await enqueue(app_db, CLEANUP_ORPHANS, None)
        claimed = await claim_and_get(engine, job)
        async with _holding_job_lock(migrator_url, job) as release:
            # The lease is still valid when recovery starts and has expired when
            # the lock is released: the verdict is taken after the lock.
            recovery = asyncio.create_task(
                engine.expire(job, CLEANUP_ORPHANS, None, claimed.fencing_token)
            )
            await _waiting_on_a_lock(migrator_url)
            await _past_lease(migrator_url, job)
            release.set()
            assert (
                await asyncio.wait_for(recovery, timeout=10) is Outcome.RETRY_SCHEDULED
            )
    assert _job(migrator_url, job)["status"] == "queued"


# --- AIEL-4.3-FIX: a job-only start is fenced too ----------------------------


@pytest.mark.asyncio
async def test_a_job_only_start_verifies_ownership_before_any_handler_runs(
    migrated: Config, app_url: SecretStr, worker_url: SecretStr, migrator_url: SecretStr
) -> None:
    async with databases(app_url, worker_url) as (app_db, worker_db):
        engine = JobEngine(
            worker_db.session_factory, registry_with_handlers(*ALL_KINDS)
        )
        job = await enqueue(app_db, CLEANUP_ORPHANS, None)
        claimed = await claim_and_get(engine, job)

        expires = claimed.lease_expires_at
        stale = ClaimedJob(job, CLEANUP_ORPHANS, None, 99, 1, 3, expires)
        missing = ClaimedJob(uuid.uuid4(), CLEANUP_ORPHANS, None, 1, 1, 3, expires)
        assert await engine.start(stale) is Outcome.LOST
        assert await engine.start(missing) is Outcome.LOST

        _expire_lease(migrator_url, job)
        assert await engine.start(claimed) is Outcome.LOST  # expired lease

        assert await engine.recover_expired() == 1  # now queued again
        assert await engine.start(claimed) is Outcome.LOST  # not running

        _make_due(migrator_url, job)
        second = await claim_and_get(engine, job)
        assert await engine.complete(second, None) is Outcome.SUCCEEDED
        assert await engine.start(second) is Outcome.LOST  # terminal

        fresh = await enqueue(app_db, CLEANUP_ORPHANS, None)
        current = await claim_and_get(engine, fresh)
        assert await engine.start(current) is Outcome.PROCEED


# --- AIEL-4.3-FIX: a successful ingestion needs a parsed version -------------


def _parse(version: uuid.UUID) -> Completion:
    async def completion(session: Any) -> None:
        await session.execute(
            text(
                "UPDATE document_versions SET status = 'parsed', parsed_at = now(), "
                "chunking_config = CAST('{}' AS jsonb), page_count = 1 WHERE id = :v"
            ),
            {"v": version},
        )

    return completion


def _leave_processing(version: uuid.UUID) -> Completion:
    async def completion(session: Any) -> None:
        await session.execute(
            text("UPDATE document_versions SET page_count = 7 WHERE id = :v"),
            {"v": version},
        )

    return completion


def _parse_another(other: uuid.UUID) -> Completion:
    return _parse(other)


@pytest.mark.asyncio
@pytest.mark.parametrize("shape", ["none", "unparsed", "other_version", "parsed"])
async def test_a_successful_ingestion_requires_its_own_version_to_be_parsed(
    migrated: Config,
    app_url: SecretStr,
    worker_url: SecretStr,
    migrator_url: SecretStr,
    shape: str,
) -> None:
    version = _seed_version(migrator_url)
    other = _seed_version(migrator_url)
    completions: dict[str, Completion | None] = {
        "none": None,
        "unparsed": _leave_processing(version),
        "other_version": _parse_another(other),
        "parsed": _parse(version),
    }
    async with databases(app_url, worker_url) as (app_db, worker_db):
        engine = JobEngine(
            worker_db.session_factory, registry_with_handlers(*ALL_KINDS)
        )
        job = await enqueue(app_db, INGEST_VERSION, version)
        claimed = await claim_and_get(engine, job)
        assert await engine.start(claimed) is Outcome.PROCEED
        outcome = await engine.complete(claimed, completions[shape])
    row = _job(migrator_url, job)
    if shape == "parsed":
        assert outcome is Outcome.SUCCEEDED
        assert row["status"] == "succeeded"
        assert _version_row(migrator_url, version)[0] == "parsed"
        return
    assert outcome is Outcome.FAILED
    assert (row["status"], row["code"], row["leased"]) == (
        "failed",
        "completion_invalid",
        False,
    )
    failed = _version_row(migrator_url, version)
    assert (failed[0], failed[1], failed[4]) == ("failed", "completion_invalid", 1000)
    # The rejected result left no trace: neither the page count nor the other version.
    (pages,) = _query(
        migrator_url,
        "SELECT page_count FROM aiel.document_versions WHERE id = :v",
        v=version,
    )
    assert pages[0] is None
    assert _version_row(migrator_url, other)[0] == "uploaded"
