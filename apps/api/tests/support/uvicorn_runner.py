"""Run the database error fixture application in a real Uvicorn process."""

import asyncio
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

import httpx
import uvicorn
from fastapi import FastAPI

import app as app_package


@dataclass(frozen=True)
class UvicornRun:
    """Outcome of one ``serve_database_error_app`` run."""

    responses: dict[str, httpx.Response]
    log: str
    returncode: int


_SUPPORT_DIRECTORY = Path(__file__).resolve().parent
_SOURCE_PACKAGE = Path(app_package.__file__).resolve().parent


def serve_database_error_app(
    tmp_path: Path, environment: dict[str, str], paths: Sequence[str]
) -> UvicornRun:
    """Run ``database_error_app.py`` in a real, isolated Uvicorn process.

    Like the isolated runs in ``tests/unit/test_main_api.py``, the child process
    imports a copy of ``app`` placed in ``tmp_path`` (so ``apps/api/.env`` is never
    read) and gets a minimal environment plus ``environment``. It requests each of
    ``paths`` once, stops the server with SIGINT and returns the responses and the
    combined stdout and stderr.
    """
    shutil.copytree(
        _SOURCE_PACKAGE,
        tmp_path / "app",
        ignore=shutil.ignore_patterns("__pycache__"),
        dirs_exist_ok=True,
    )
    shutil.copy(_SUPPORT_DIRECTORY / "database_error_app.py", tmp_path)
    env = {"PATH": os.environ.get("PATH", ""), "PYTHONDONTWRITEBYTECODE": "1"}
    env.update(environment)
    command = [
        sys.executable,
        "-m",
        "uvicorn",
        "--factory",
        "database_error_app:create_app",
        "--app-dir",
        str(tmp_path),
        "--host",
        "127.0.0.1",
        "--port",
        "0",
    ]
    # Fixed argv without a shell; only test-controlled paths are interpolated.
    process = subprocess.Popen(  # noqa: S603
        command,
        cwd=tmp_path,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    output: list[str] = []
    responses: dict[str, httpx.Response] = {}
    try:
        assert process.stdout is not None
        bound: re.Match[str] | None = None
        deadline = time.monotonic() + 30
        while bound is None and time.monotonic() < deadline:
            line = process.stdout.readline()
            if not line:
                break
            output.append(line)
            bound = re.search(r"Uvicorn running on http://127\.0\.0\.1:(\d+)", line)
        assert bound is not None, "".join(output)
        base_url = f"http://127.0.0.1:{bound.group(1)}"
        for path in paths:
            responses[path] = httpx.get(f"{base_url}{path}", timeout=30)
        process.send_signal(signal.SIGINT)
        remaining, _ = process.communicate(timeout=30)
        output.append(remaining)
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
    return UvicornRun(responses, "".join(output), process.returncode)


@asynccontextmanager
async def serve_in_process(application: FastAPI) -> AsyncIterator[int]:
    """Serve ``application`` on a loopback port with a real Uvicorn server.

    The server runs in the test's event loop, so the application's lifespan, its
    ASGI ``receive`` and ``send`` and the kernel's socket buffers are the real
    ones; the test reaches it with real sockets. Yields the port; on exit the
    server is stopped and its lifespan shut down. Nothing leaves the machine.
    """
    config = uvicorn.Config(
        application,
        host="127.0.0.1",
        port=0,
        log_level="critical",
        access_log=False,
        lifespan="on",
    )
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve(), name="test-uvicorn")
    try:
        async with asyncio.timeout(30):
            while not server.started:
                if task.done():
                    task.result()
                await asyncio.sleep(0.01)
        sockets = server.servers[0].sockets
        yield int(sockets[0].getsockname()[1])
    finally:
        server.should_exit = True
        async with asyncio.timeout(30):
            await task
