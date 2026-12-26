"""Job queue policy, registry and constants (Block 4.3; no database)."""

import pytest

from app.infrastructure.jobs import (
    CLEANUP_ORPHANS,
    CLEANUP_VERSION,
    INGEST_VERSION,
    JOB_KINDS,
    HandlerRegistry,
    JobKindSpec,
    JobPolicy,
    SubjectSpec,
    SubjectState,
)
from app.modules.ingestion import ingestion_job_kinds


def test_the_default_policy_is_the_approved_one() -> None:
    policy = JobPolicy()
    assert policy.lease_seconds == 60
    assert policy.heartbeat_seconds == 10
    assert policy.backoff_seconds == (5, 30)


@pytest.mark.parametrize(
    ("attempts", "delay"), [(1, 5), (2, 30), (3, 30), (0, 5), (9, 30)]
)
def test_backoff_follows_the_attempts_made(attempts: int, delay: float) -> None:
    assert JobPolicy().backoff_after(attempts) == delay


@pytest.mark.parametrize(
    "arguments",
    [
        {"lease_seconds": 0},
        {"heartbeat_seconds": 0},
        {"lease_seconds": 10, "heartbeat_seconds": 10},
        {"lease_seconds": 10, "heartbeat_seconds": 11},
        {"backoff_seconds": (5, -1)},
    ],
)
def test_an_inconsistent_policy_is_refused(arguments: dict[str, float]) -> None:
    with pytest.raises(ValueError, match="must"):
        JobPolicy(**arguments)  # type: ignore[arg-type]


async def _noop(*_: object) -> None:
    return None


def test_only_kinds_with_a_registered_handler_are_claimable() -> None:
    registry = HandlerRegistry()
    for kind in JOB_KINDS:
        registry.register_spec(JobKindSpec(kind))
    assert registry.claimable_kinds() == ()
    assert set(registry.recoverable_kinds()) == set(JOB_KINDS)

    registry.register_handler(CLEANUP_ORPHANS, _noop)
    assert registry.claimable_kinds() == (CLEANUP_ORPHANS,)


def test_registration_is_explicit_and_refuses_duplicates_and_unknown_kinds() -> None:
    registry = HandlerRegistry()
    with pytest.raises(ValueError, match="no spec"):
        registry.register_handler(INGEST_VERSION, _noop)
    registry.register_spec(JobKindSpec(INGEST_VERSION))
    with pytest.raises(ValueError, match="already registered"):
        registry.register_spec(JobKindSpec(INGEST_VERSION))
    registry.register_handler(INGEST_VERSION, _noop)
    with pytest.raises(ValueError, match="already registered"):
        registry.register_handler(INGEST_VERSION, _noop)


def test_the_ingestion_kinds_match_the_corrected_adr() -> None:
    specs = {spec.kind: spec for spec in ingestion_job_kinds()}
    assert set(specs) == set(JOB_KINDS)

    ingest = specs[INGEST_VERSION].subject
    assert ingest is not None
    assert ingest.required is SubjectState.LIVE
    assert ingest.on_start is not None
    assert ingest.on_retry is not None
    assert ingest.on_failure is not None

    # Cleanup of a deleted version never touches the version on retry or failure.
    cleanup = specs[CLEANUP_VERSION].subject
    assert isinstance(cleanup, SubjectSpec)
    assert cleanup.required is SubjectState.DELETED
    assert (cleanup.on_start, cleanup.on_retry, cleanup.on_failure) == (None,) * 3

    # Orphan cleanup has no subject: job-only transitions, no version lookup.
    assert specs[CLEANUP_ORPHANS].subject is None
