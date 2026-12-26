"""Durable PostgreSQL job queue: shared infrastructure (Block 4.3; ADR-0010 D3).

Generic and domain-agnostic: imports no domain module. Modules register job
kinds (:class:`JobKindSpec`); the worker process registers handlers. The queue
provides transactional enqueue, atomic claim, lease, heartbeat, fencing, bounded
retries with backoff, guarded recovery of expired jobs and a worker runtime.
"""

from app.infrastructure.jobs.contracts import (
    ClaimedJob,
    Completion,
    Handler,
    HandlerRegistry,
    JobKindSpec,
    JobPolicy,
    JobRecord,
    LeaseLostError,
    PermanentJobError,
    SubjectSpec,
    SubjectState,
    TransientJobError,
)
from app.infrastructure.jobs.models import (
    CLEANUP_ORPHANS,
    CLEANUP_VERSION,
    INGEST_VERSION,
    JOB_KINDS,
    Job,
)
from app.infrastructure.jobs.repository import (
    cancel_queued_job,
    claim_job,
    enqueue_job,
    heartbeat,
    job_of,
    retry_failed_job,
)
from app.infrastructure.jobs.worker import JobEngine, JobWorker

__all__ = [
    "CLEANUP_ORPHANS",
    "CLEANUP_VERSION",
    "INGEST_VERSION",
    "JOB_KINDS",
    "ClaimedJob",
    "Completion",
    "Handler",
    "HandlerRegistry",
    "Job",
    "JobEngine",
    "JobKindSpec",
    "JobPolicy",
    "JobRecord",
    "JobWorker",
    "LeaseLostError",
    "PermanentJobError",
    "SubjectSpec",
    "SubjectState",
    "TransientJobError",
    "cancel_queued_job",
    "claim_job",
    "enqueue_job",
    "heartbeat",
    "job_of",
    "retry_failed_job",
]
