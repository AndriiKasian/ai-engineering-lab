"""Run the real ``alembic`` command line in an isolated child process."""

import os
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

import app as app_package

API_ROOT = Path(app_package.__file__).resolve().parents[1]
ALEMBIC_INI = API_ROOT / "alembic.ini"
MIGRATIONS = API_ROOT / "migrations"


def prepare_isolated_project(tmp_path: Path) -> Path:
    """Copy ``app``, ``alembic.ini`` and ``migrations`` into ``tmp_path``.

    The child process imports the copied ``app`` package, so ``apps/api/.env`` is
    never read (the settings look for ``.env`` next to the package). Returns the
    path of the copied ``alembic.ini``.
    """
    ignore = shutil.ignore_patterns("__pycache__")
    shutil.copytree(
        API_ROOT / "app", tmp_path / "app", ignore=ignore, dirs_exist_ok=True
    )
    shutil.copytree(MIGRATIONS, tmp_path / "migrations", ignore=ignore)
    shutil.copy(ALEMBIC_INI, tmp_path / "alembic.ini")
    return tmp_path / "alembic.ini"


def run_alembic(
    tmp_path: Path, arguments: Sequence[str], environment: dict[str, str]
) -> subprocess.CompletedProcess[str]:
    """Run ``python -m alembic`` on the isolated copy with a minimal environment.

    The environment holds only ``PATH`` plus ``environment``: no ``AIEL_*`` or
    ``PG*`` variable of the test process is inherited. ``prepare_isolated_project``
    must have been called for ``tmp_path``. stdout and stderr are combined.
    """
    env = {"PATH": os.environ.get("PATH", ""), "PYTHONDONTWRITEBYTECODE": "1"}
    env.update(environment)
    command = [
        sys.executable,
        "-m",
        "alembic",
        "-c",
        str(tmp_path / "alembic.ini"),
        *arguments,
    ]
    # Fixed argv without a shell; only test-controlled values are interpolated.
    return subprocess.run(  # noqa: S603
        command,
        cwd=tmp_path,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=60,
        check=False,
    )
