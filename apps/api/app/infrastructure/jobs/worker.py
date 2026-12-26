"""Fenced job transactions and the worker runtime (Block 4.3; ADR-0010 D3).

:class:`JobEngine` holds every transaction that moves a job: claim, heartbeat,
start, result commit, failure, expiry. Each transaction that touches more than
the job row locks the subject first and the job after it (the global lock
order), then verifies, **inside the transaction and by database time**, that:

- the job is still ``running`` with the worker's fencing token and, for worker
  transactions, an unexpired lease (a stale token or expired lease writes
  nothing: :attr:`Outcome.LOST`);
- the subject is in the state the kind requires (an ingestion job needs a live
  version, a cleanup job a deleted one). A deleted version makes an ingestion
  job obsolete: it is cancelled and its lease cleared, and the version is never
  touched, so an obsolete job cannot resurrect it.

Claim and heartbeat are job-only. A kind without a subject (orphan cleanup) never
looks a subject up.

:class:`JobWorker` is the process runtime: it claims only kinds that have a
registered handler, supervises each job's heartbeat in a task of its own, runs
the recovery sweep, and shuts down gracefully (no new claims, a bounded wait,
then cancellation; unfinished jobs are recovered by lease expiry). The timeout
bounds the wait for cooperative handlers (those that yield to the event loop and
honour cancellation); blocking or cancellation-resistant code can outlive it, and
the process manager's own kill deadline remains the final bound. No database
transaction stays open while a handler runs.
"""

import asyncio
import contextlib
import logging
import time
import uuid
from enum import StrEnum
from typing import Any, Final

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.infrastructure.jobs.contracts import (
    ClaimedJob,
    Completion,
    Handler,
    HandlerRegistry,
    JobKindSpec,
    JobPolicy,
    JobRecord,
    PermanentJobError,
    SubjectState,
    TransientJobError,
)
from app.infrastructure.jobs.repository import (
    claim_job,
    expired_candidates,
    heartbeat,
    lock_job,
    mark_cancelled,
    mark_failed,
    mark_requeued,
    mark_succeeded,
)

_logger = logging.getLogger("aiel.jobs")

# Safe, fixed codes (never a message or a value).
SUBJECT_DELETED: Final = "subject_deleted"
SUBJECT_MISSING: Final = "subject_missing"
SUBJECT_STATE_INVALID: Final = "subject_state_invalid"
COMPLETION_INVALID: Final = "completion_invalid"
LEASE_EXPIRED: Final = "lease_expired"
HANDLER_ERROR: Final = "handler_error"
COMMIT_FAILED: Final = "commit_failed"
_RECOVERY_BATCH: Final = 20


async def _invoke(handler: Handler, job: ClaimedJob) -> Completion | None:
    return await handler(job)


class _CompletionRejectedError(Exception):
    """The success postcondition failed: roll the result transaction back."""


class Outcome(StrEnum):
    """What a guarded transaction did."""

    PROCEED = "proceed"
    SUCCEEDED = "succeeded"
    RETRY_SCHEDULED = "retry_scheduled"
    FAILED = "failed"
    CANCELLED = "cancelled"
    LOST = "lost"  # the worker no longer owns the job; nothing was written
    NOOP = "noop"


class JobEngine:
    """Every guarded transaction of the queue."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        registry: HandlerRegistry,
        policy: JobPolicy | None = None,
    ) -> None:
        self._sessions = session_factory
        self._registry = registry
        self.policy = policy or JobPolicy()

    # --- job-only operations -------------------------------------------------

    async def claim(self) -> ClaimedJob | None:
        """Claim a due job of a kind with an executable handler."""
        async with self._sessions() as session, session.begin():
            return await claim_job(
                session, self._registry.claimable_kinds(), self.policy
            )

    async def heartbeat(self, job: ClaimedJob) -> bool:
        async with self._sessions() as session, session.begin():
            return await heartbeat(session, job.id, job.fencing_token, self.policy)

    # --- guarded transactions ------------------------------------------------

    async def _lock(
        self,
        session: AsyncSession,
        job_id: uuid.UUID,
        kind: str,
        subject_id: uuid.UUID | None,
    ) -> tuple[JobKindSpec, SubjectState | None, JobRecord | None]:
        """Subject first, then the job (the global lock order)."""
        spec = self._registry.specs[kind]
        state: SubjectState | None = None
        if spec.subject is not None and subject_id is not None:
            state = await spec.subject.lock(session, subject_id)
        return spec, state, await lock_job(session, job_id)

    @staticmethod
    def _owned(record: JobRecord | None, job: ClaimedJob) -> bool:
        return (
            record is not None
            and record.status == "running"
            and record.fencing_token == job.fencing_token
            and record.lease_valid
        )

    async def _obsolete(
        self,
        session: AsyncSession,
        spec: JobKindSpec,
        state: SubjectState | None,
        job_id: uuid.UUID,
    ) -> Outcome | None:
        """Settle a job whose subject is not in the state its kind requires."""
        if spec.subject is None or state == spec.subject.required:
            return None
        if state == SubjectState.DELETED:
            await mark_cancelled(session, job_id, SUBJECT_DELETED)
            return Outcome.CANCELLED
        code = (
            SUBJECT_MISSING if state == SubjectState.MISSING else SUBJECT_STATE_INVALID
        )
        await mark_failed(session, job_id, code)
        return Outcome.FAILED

    async def start(self, job: ClaimedJob) -> Outcome:
        """The first fenced step: verify ownership and the target, enter processing.

        Every kind is fenced, a job-only kind included: a missing, expired,
        terminal or stale-token job never reaches its handler. A kind without a
        subject takes a job-only transaction and looks no subject up.
        """
        async with self._sessions() as session, session.begin():
            spec, state, record = await self._lock(
                session, job.id, job.kind, job.subject_id
            )
            if not self._owned(record, job):
                return Outcome.LOST
            settled = await self._obsolete(session, spec, state, job.id)
            if settled is not None:
                return settled
            hook = spec.subject.on_start if spec.subject else None
            if (
                hook is not None
                and job.subject_id is not None
                and not await hook(session, job.subject_id)
            ):
                await mark_failed(session, job.id, SUBJECT_STATE_INVALID)
                return Outcome.FAILED
            return Outcome.PROCEED

    async def complete(self, job: ClaimedJob, completion: Completion | None) -> Outcome:
        """Commit a handler's result under the fence, with its own writes.

        The kind's success postcondition is checked in the same transaction,
        after the completion step and before the job is marked succeeded. When it
        does not hold, the whole result transaction is rolled back (the
        completion's writes included) and the job fails through the guarded
        failure policy.
        """
        try:
            async with self._sessions() as session, session.begin():
                spec, state, record = await self._lock(
                    session, job.id, job.kind, job.subject_id
                )
                if not self._owned(record, job):
                    return Outcome.LOST
                settled = await self._obsolete(session, spec, state, job.id)
                if settled is not None:
                    return settled
                if completion is not None:
                    await completion(session)
                check = spec.subject.on_success if spec.subject else None
                if (
                    check is not None
                    and job.subject_id is not None
                    and not await check(session, job.subject_id)
                ):
                    raise _CompletionRejectedError
                await mark_succeeded(session, job.id)
                return Outcome.SUCCEEDED
        except _CompletionRejectedError:
            _logger.warning("job %s result rejected: postcondition failed", job.id)
            return await self.fail(job, COMPLETION_INVALID, retryable=False)

    async def fail(self, job: ClaimedJob, code: str, *, retryable: bool) -> Outcome:
        """Record a failed attempt under the fence: retry with backoff, or fail."""
        async with self._sessions() as session, session.begin():
            spec, state, record = await self._lock(
                session, job.id, job.kind, job.subject_id
            )
            if record is None or not self._owned(record, job):
                return Outcome.LOST
            settled = await self._obsolete(session, spec, state, job.id)
            if settled is not None:
                return settled
            return await self._settle_attempt(session, spec, record, code, retryable)

    async def _settle_attempt(
        self,
        session: AsyncSession,
        spec: JobKindSpec,
        record: JobRecord,
        code: str,
        retryable: bool,
    ) -> Outcome:
        """Requeue (attempts remain) or fail, with the subject's state beside it."""
        subject = spec.subject
        retry = retryable and record.attempts < record.max_attempts
        hook_ok = True
        if record.subject_id is not None and subject is not None:
            if retry and subject.on_retry is not None:
                hook_ok = await subject.on_retry(session, record.subject_id)
            elif not retry and subject.on_failure is not None:
                hook_ok = await subject.on_failure(session, record.subject_id, code)
        if not hook_ok:
            await mark_failed(session, record.id, SUBJECT_STATE_INVALID)
            return Outcome.FAILED
        if retry:
            delay = self.policy.backoff_after(record.attempts)
            await mark_requeued(session, record.id, delay=delay, code=code)
            return Outcome.RETRY_SCHEDULED
        await mark_failed(session, record.id, code)
        return Outcome.FAILED

    async def expire(
        self, job_id: uuid.UUID, kind: str, subject_id: uuid.UUID | None, token: int
    ) -> Outcome:
        """Settle one expired running job through a guarded transition.

        The candidate was read without locks; under the locks the job must still
        be ``running`` with the same token and an expired lease, judged by the
        database clock. Otherwise nothing happens (it was renewed, finished or
        already recovered).
        """
        async with self._sessions() as session, session.begin():
            spec, state, record = await self._lock(session, job_id, kind, subject_id)
            if (
                record is None
                or record.status != "running"
                or record.fencing_token != token
                or not record.lease_expired
            ):
                return Outcome.NOOP
            settled = await self._obsolete(session, spec, state, job_id)
            if settled is not None:
                return settled
            return await self._settle_attempt(
                session, spec, record, LEASE_EXPIRED, True
            )

    async def recover_expired(self, limit: int = _RECOVERY_BATCH) -> int:
        """Settle expired running jobs of every kind this process knows."""
        async with self._sessions() as session:
            candidates = await expired_candidates(
                session, self._registry.recoverable_kinds(), limit
            )
        settled = 0
        for job_id, kind, subject_id, token in candidates:
            outcome = await self.expire(job_id, kind, subject_id, token)
            if outcome is not Outcome.NOOP:
                settled += 1
                _logger.info("job %s expired: %s", job_id, outcome.value)
        return settled


class JobWorker:
    """The worker process runtime."""

    def __init__(
        self,
        engine: JobEngine,
        registry: HandlerRegistry,
        *,
        concurrency: int = 1,
        poll_interval: float = 1.0,
        recovery_interval: float = 5.0,
        shutdown_timeout: float = 30.0,
    ) -> None:
        if concurrency < 1 or poll_interval <= 0 or recovery_interval <= 0:
            raise ValueError("concurrency and intervals must be positive")
        if shutdown_timeout <= 0:
            raise ValueError("the shutdown timeout must be positive")
        self._engine = engine
        self._registry = registry
        self._concurrency = concurrency
        self._poll = poll_interval
        self._recovery = recovery_interval
        self._shutdown_timeout = shutdown_timeout

    async def run(self, stop: asyncio.Event) -> None:
        """Run until ``stop`` is set, then shut down within the bounded timeout."""
        if not self._registry.claimable_kinds():
            _logger.warning("no job handlers are registered: nothing will be claimed")
        runners = [
            asyncio.create_task(self._runner(stop), name=f"job-runner-{n}")
            for n in range(self._concurrency)
        ]
        sweeper = asyncio.create_task(self._sweeper(stop), name="job-recovery")
        try:
            await stop.wait()
        finally:
            sweeper.cancel()
            _done, pending = await asyncio.wait(runners, timeout=self._shutdown_timeout)
            for task in pending:
                task.cancel()
            await asyncio.gather(sweeper, *runners, return_exceptions=True)

    async def _sleep(self, stop: asyncio.Event, seconds: float) -> None:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), seconds)

    async def _runner(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                job = await self._engine.claim()
            except Exception:
                _logger.exception("job claim failed")
                job = None
            if job is None:
                await self._sleep(stop, self._poll)
                continue
            if stop.is_set():
                # Claimed while the stop signal arrived: never start it. It stays
                # running and is recovered once its lease expires.
                _logger.info("job %s claimed during shutdown; not started", job.id)
                return
            try:
                await self._run_job(job)
            except Exception:
                # Left running: its lease expires and recovery settles it.
                _logger.exception("job %s abandoned", job.id)

    async def _sweeper(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                await self._engine.recover_expired()
            except Exception:
                _logger.exception("job recovery sweep failed")
            await self._sleep(stop, self._recovery)

    async def _heartbeats(self, job: ClaimedJob, lost: asyncio.Event) -> None:
        """Renew the lease on a task of its own, independent of the handler."""
        policy = self._engine.policy
        last_renewed = time.monotonic()
        while True:
            await asyncio.sleep(policy.heartbeat_seconds)
            try:
                renewed: bool | None = await self._engine.heartbeat(job)
            except Exception:
                renewed = None  # a database error: try again until the lease is gone
            if renewed is False:
                lost.set()
                return
            if renewed:
                last_renewed = time.monotonic()
            elif time.monotonic() - last_renewed >= policy.lease_seconds:
                lost.set()
                return

    async def _run_job(self, job: ClaimedJob) -> None:
        lost = asyncio.Event()
        tasks: list[asyncio.Task[Any]] = []
        beat = asyncio.create_task(self._heartbeats(job, lost))
        tasks.append(beat)
        try:
            if await self._engine.start(job) is not Outcome.PROCEED:
                return
            handler = self._registry.handlers[job.kind]
            work: asyncio.Task[Completion | None] = asyncio.create_task(
                _invoke(handler, job)
            )
            tasks.append(work)
            watch = asyncio.create_task(lost.wait())
            tasks.append(watch)
            await asyncio.wait({work, watch}, return_when=asyncio.FIRST_COMPLETED)
            if not work.done():
                _logger.warning("job %s lost its lease; handler cancelled", job.id)
                return
            await self._settle(job, work)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _settle(
        self, job: ClaimedJob, work: asyncio.Task[Completion | None]
    ) -> None:
        try:
            completion = work.result()
        except PermanentJobError as failure:
            await self._engine.fail(job, failure.code, retryable=False)
            return
        except TransientJobError as failure:
            await self._engine.fail(job, failure.code, retryable=True)
            return
        except asyncio.CancelledError:
            raise
        except Exception:
            _logger.exception("job %s handler failed", job.id)
            await self._engine.fail(job, HANDLER_ERROR, retryable=True)
            return
        try:
            await self._engine.complete(job, completion)
        except Exception:
            _logger.exception("job %s result commit failed", job.id)
            await self._engine.fail(job, COMMIT_FAILED, retryable=True)
