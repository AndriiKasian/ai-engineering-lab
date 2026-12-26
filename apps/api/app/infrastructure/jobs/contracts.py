"""Contracts of the durable job queue (Block 4.3; ADR-0010 D3).

Everything here is domain-agnostic: this package imports no domain module. A
module that owns a kind of job registers a :class:`JobKindSpec` (how its subject
is locked and moved through its states) and, in the worker process only, a
handler. The queue never stores or runs code from the database: handlers are
registered by the worker's composition root, by kind.

Subject hooks run **inside the queue's guarded transaction**, after the subject
row is locked and before the job row is (the global lock order of ADR-0010 D3),
so a job transition and the subject's state change commit or fail together. A
hook returns ``False`` when the subject is not in a state the transition may
leave; the queue then fails the job instead of guessing.
"""

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from sqlalchemy.ext.asyncio import AsyncSession


class SubjectState(StrEnum):
    """Where a job's subject stands, as the owning module reports it."""

    LIVE = "live"
    DELETED = "deleted"
    MISSING = "missing"


@dataclass(frozen=True, slots=True)
class JobPolicy:
    """Timing of the queue. The defaults are the approved values (ADR-0010 D3)."""

    lease_seconds: float = 60.0
    heartbeat_seconds: float = 10.0
    # Delay after the first and the second failed attempt; the third exhausts.
    backoff_seconds: tuple[float, ...] = (5.0, 30.0)

    def __post_init__(self) -> None:
        if self.lease_seconds <= 0 or self.heartbeat_seconds <= 0:
            raise ValueError("lease and heartbeat must be positive")
        if self.heartbeat_seconds >= self.lease_seconds:
            raise ValueError("the heartbeat must be shorter than the lease")
        if any(delay < 0 for delay in self.backoff_seconds):
            raise ValueError("backoff delays must not be negative")

    def backoff_after(self, attempts: int) -> float:
        """Delay before the next attempt, after ``attempts`` attempts were made."""
        index = min(max(attempts, 1), len(self.backoff_seconds)) - 1
        return self.backoff_seconds[index]


@dataclass(frozen=True, slots=True)
class ClaimedJob:
    """A job as its worker sees it right after the claim."""

    id: uuid.UUID
    kind: str
    subject_id: uuid.UUID | None
    fencing_token: int
    attempts: int
    max_attempts: int
    lease_expires_at: datetime


@dataclass(frozen=True, slots=True)
class JobRecord:
    """A job row read under its lock (``lease_valid`` is judged by database time)."""

    id: uuid.UUID
    kind: str
    subject_id: uuid.UUID | None
    status: str
    attempts: int
    max_attempts: int
    fencing_token: int
    lease_valid: bool
    lease_expired: bool


SubjectLock = Callable[[AsyncSession, uuid.UUID], Awaitable[SubjectState]]
SubjectHook = Callable[[AsyncSession, uuid.UUID], Awaitable[bool]]
FailureHook = Callable[[AsyncSession, uuid.UUID, str], Awaitable[bool]]


@dataclass(frozen=True, slots=True)
class SubjectSpec:
    """How the queue handles the subject of a kind of job.

    ``lock`` locks the subject row (``FOR UPDATE``) and reports its state;
    ``required`` is the state a live job needs (an ingestion job needs a live
    version, a cleanup job a deleted one). The hooks are optional: a cleanup kind
    has none, so a retry or a failure never touches the deleted subject.
    ``on_success`` is the success postcondition: it runs in the result transaction
    after the completion step and before the job is marked succeeded, and returns
    ``False`` when the subject is not in the state a success requires.
    """

    required: SubjectState
    lock: SubjectLock
    on_start: SubjectHook | None = None
    on_success: SubjectHook | None = None
    on_retry: SubjectHook | None = None
    on_failure: FailureHook | None = None


@dataclass(frozen=True, slots=True)
class JobKindSpec:
    """Registration of one kind of job; ``subject`` is ``None`` for job-only kinds."""

    kind: str
    subject: SubjectSpec | None = None


# A handler may return a commit step. It runs inside the fenced result
# transaction (the subject and job rows locked and verified), so the handler's
# domain writes and the job's success commit together or not at all.
Completion = Callable[[AsyncSession], Awaitable[None]]
Handler = Callable[[ClaimedJob], Awaitable[Completion | None]]


class PermanentJobError(Exception):
    """The job cannot succeed by retrying; fail it now with this safe code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class TransientJobError(Exception):
    """The attempt failed for a reason that may pass; retry within the limits."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class LeaseLostError(Exception):
    """The worker no longer owns the job (stale token, expired lease or taken)."""


@dataclass(slots=True)
class HandlerRegistry:
    """The job kinds a process knows (specs) and can execute (handlers)."""

    specs: dict[str, JobKindSpec] = field(default_factory=dict)
    handlers: dict[str, Handler] = field(default_factory=dict)

    def register_spec(self, spec: JobKindSpec) -> None:
        if spec.kind in self.specs:
            raise ValueError(f"job kind already registered: {spec.kind}")
        self.specs[spec.kind] = spec

    def register_handler(self, kind: str, handler: Handler) -> None:
        """Register the executable handler of a kind that has a spec."""
        if kind not in self.specs:
            raise ValueError(f"no spec registered for job kind: {kind}")
        if kind in self.handlers:
            raise ValueError(f"handler already registered: {kind}")
        self.handlers[kind] = handler

    def claimable_kinds(self) -> tuple[str, ...]:
        """Only kinds with an executable handler are ever claimed."""
        return tuple(sorted(self.handlers))

    def recoverable_kinds(self) -> tuple[str, ...]:
        """Kinds whose expired or obsolete jobs this process may settle."""
        return tuple(sorted(self.specs))
