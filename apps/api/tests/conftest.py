"""Fixtures shared by the unit and integration test suites."""

import os
from pathlib import Path

import pytest

from app.config import Settings


@pytest.fixture(autouse=True)
def isolated_settings_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Isolate every test from the developer's shell and from ``apps/api/.env``.

    Removes all ``AIEL_*`` variables from the process environment and points the
    settings ``.env`` lookup at a per-test path that does not exist yet. Tests that
    need a ``.env`` file write it to the returned path. The real ``apps/api/.env``
    is never read, created, modified or deleted.
    """
    for name in list(os.environ):
        if name.upper().startswith("AIEL_"):
            monkeypatch.delenv(name)
    env_file = tmp_path / "test.env"
    monkeypatch.setitem(Settings.model_config, "env_file", env_file)
    return env_file
