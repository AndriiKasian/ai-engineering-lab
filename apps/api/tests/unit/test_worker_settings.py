"""Worker settings and the worker's configuration requirements (Block 4.3)."""

import pytest
from pydantic import ValidationError

from app.config import Settings
from app.main_worker import build_registry, main

URL = "postgresql+psycopg://aiel_worker:not-a-secret@localhost:5432/aiel"


def test_worker_settings_default_to_the_approved_initial_values() -> None:
    settings = Settings()
    assert settings.worker_database_url is None
    assert settings.worker_concurrency == 1
    assert settings.worker_poll_interval_seconds == 1
    assert settings.worker_recovery_interval_seconds == 5


def test_the_api_settings_need_no_worker_credential() -> None:
    # Constructing Settings without AIEL_WORKER_DATABASE_URL is the API's case.
    assert Settings().worker_database_url is None


def test_the_worker_url_is_secret_and_validated_like_the_other_database_urls() -> None:
    settings = Settings(AIEL_WORKER_DATABASE_URL=URL)  # type: ignore[call-arg]
    assert settings.worker_database_url is not None
    assert "not-a-secret" not in repr(settings)
    with pytest.raises(ValidationError) as refused:
        Settings(AIEL_WORKER_DATABASE_URL="mysql://x/y")  # type: ignore[call-arg]
    assert "mysql" not in str(refused.value)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("AIEL_WORKER_CONCURRENCY", 0),
        ("AIEL_WORKER_CONCURRENCY", 17),
        ("AIEL_WORKER_POLL_INTERVAL_SECONDS", 0),
        ("AIEL_WORKER_RECOVERY_INTERVAL_SECONDS", -1),
        ("AIEL_WORKER_SHUTDOWN_TIMEOUT_SECONDS", 3601),
    ],
)
def test_worker_settings_must_be_positive_and_bounded(name: str, value: int) -> None:
    with pytest.raises(ValidationError) as refused:
        Settings(**{name: value})  # type: ignore[arg-type]
    assert str(value) not in str(refused.value).replace("3600", "")


def test_the_production_registry_registers_kinds_but_no_handlers() -> None:
    registry = build_registry()
    assert set(registry.recoverable_kinds()) == {
        "ingest_version",
        "cleanup_version",
        "cleanup_orphans",
    }
    # Production handlers belong to Blocks 4.4 and 4.5: nothing is claimable, so
    # the worker cannot report success for work it does not do.
    assert registry.claimable_kinds() == ()


def test_the_worker_refuses_to_start_without_its_own_credential(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("AIEL_WORKER_DATABASE_URL", raising=False)
    monkeypatch.setenv("AIEL_DATABASE_URL", URL.replace("aiel_worker", "aiel_app"))

    assert main([]) == 2
    error = capsys.readouterr().err
    assert "AIEL_WORKER_DATABASE_URL" in error
    assert "aiel_app" not in error  # it never falls back to the API's URL
