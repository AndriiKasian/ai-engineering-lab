"""Tests for the API composition root."""

import asyncio
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, ClassVar

import httpx
import pytest
from fastapi import FastAPI
from pydantic import SecretStr, ValidationError

import app as app_package
from app import main_api
from app.config import Settings
from app.infrastructure.llm.anthropic_adapter import (
    AmbientConfigurationError,
    AnthropicAdapter,
)
from app.infrastructure.llm.gateway import LLMGateway
from app.infrastructure.llm.openai_adapter import OpenAIAdapter, open_openai_adapter
from app.infrastructure.llm.registry import Provider
from app.main_api import create_app
from tests.support.identity import AUTH_ENVIRONMENT, AUTH_SETTINGS

SOURCE_PACKAGE = Path(app_package.__file__).resolve().parent
DOC_PATHS = ("/docs", "/redoc", "/openapi.json")


async def _get(application: FastAPI, path: str) -> httpx.Response:
    transport = httpx.ASGITransport(app=application)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as client:
        return await client.get(path)


# --- bootstrap behavior -------------------------------------------------------


def test_create_app_returns_independent_instances() -> None:
    first = create_app()
    second = create_app()

    assert isinstance(first, FastAPI)
    assert first is not second


def test_openapi_document_has_valid_structure() -> None:
    schema = create_app().openapi()

    assert schema["openapi"].startswith("3.")
    assert schema["info"]["title"] == "AI Engineering Lab API"
    assert schema["info"]["version"] == "0.1.0"
    assert isinstance(schema["paths"], dict)


@pytest.mark.asyncio
async def test_unknown_route_returns_404() -> None:
    response = await _get(create_app(), "/not-a-route")

    assert response.status_code == 404


# --- configuration in the application -----------------------------------------


def test_title_and_version_come_from_settings() -> None:
    application = create_app(Settings(app_name="Custom API", app_version="9.8.7"))

    assert application.title == "Custom API"
    assert application.version == "9.8.7"
    assert application.openapi()["info"] == {"title": "Custom API", "version": "9.8.7"}


def test_settings_from_environment_are_used(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AIEL_APP_NAME", "Env API")
    monkeypatch.setenv("AIEL_ENVIRONMENT", "development")
    monkeypatch.setenv("AIEL_DEBUG", "true")

    application = create_app()

    assert application.title == "Env API"
    assert application.debug is True


def test_default_configuration_has_production_behavior() -> None:
    application = create_app()

    assert application.debug is False
    assert application.openapi_url is None
    assert application.docs_url is None
    assert application.redoc_url is None


@pytest.mark.parametrize("debug", [True, False])
def test_debug_flag_follows_settings(debug: bool) -> None:
    application = create_app(Settings(environment="development", debug=debug))

    assert application.debug is debug


@pytest.mark.asyncio
@pytest.mark.parametrize("path", DOC_PATHS)
async def test_docs_disabled_return_404(path: str) -> None:
    application = create_app(Settings(environment="development"))

    assert (await _get(application, path)).status_code == 404


@pytest.mark.asyncio
@pytest.mark.parametrize("path", DOC_PATHS)
async def test_docs_enabled_are_served(path: str) -> None:
    application = create_app(Settings(environment="development", api_docs_enabled=True))

    response = await _get(application, path)

    assert response.status_code == 200
    if path == "/openapi.json":
        assert response.json()["info"]["title"] == "AI Engineering Lab API"


@pytest.mark.parametrize("docs", [True, False])
def test_in_process_openapi_generation_works_regardless_of_docs(docs: bool) -> None:
    application = create_app(Settings(environment="test", api_docs_enabled=docs))

    schema = application.openapi()

    assert schema["openapi"].startswith("3.")
    assert schema["info"]["version"] == "0.1.0"


# --- fail fast ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("variable", "value"),
    [("AIEL_ENVIRONMENT", "staging"), ("AIEL_DEBUG", "true")],
)
def test_factory_raises_on_invalid_configuration(
    monkeypatch: pytest.MonkeyPatch, variable: str, value: str
) -> None:
    monkeypatch.setenv(variable, value)

    with pytest.raises(ValidationError, match=variable):
        create_app()


def _isolated_uvicorn_command(
    tmp_path: Path, environment: dict[str, str], dotenv: str | bytes | None
) -> tuple[list[str], dict[str, str]]:
    """Prepare the real ``uvicorn --factory`` CLI for a fully isolated child process.

    The in-process ``.env`` redirect from ``tests/conftest.py`` does not reach
    a child interpreter, so the child instead runs a copy of the ``app`` package
    placed in ``tmp_path``. ``ENV_FILE_PATH`` is derived from the package location,
    so in the child it resolves to ``tmp_path / ".env"`` and the real
    ``apps/api/.env`` is never on the lookup path. The child gets a minimal
    environment, so nothing is inherited from the developer's shell.
    """
    shutil.copytree(
        SOURCE_PACKAGE,
        tmp_path / "app",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    env = {"PATH": os.environ.get("PATH", ""), "PYTHONDONTWRITEBYTECODE": "1"}
    env.update(environment)
    if isinstance(dotenv, bytes):
        (tmp_path / ".env").write_bytes(dotenv)
    elif dotenv is not None:
        (tmp_path / ".env").write_text(dotenv, encoding="utf-8")

    command = [
        sys.executable,
        "-m",
        "uvicorn",
        "--factory",
        "app.main_api:create_app",
        "--app-dir",
        str(tmp_path),
        "--host",
        "127.0.0.1",
        "--port",
        "0",
    ]
    return command, env


def _run_isolated_uvicorn(
    tmp_path: Path, environment: dict[str, str], dotenv: str | bytes | None
) -> subprocess.CompletedProcess[str]:
    """Run isolated Uvicorn to completion (for startups that are expected to fail)."""
    command, env = _isolated_uvicorn_command(tmp_path, environment, dotenv)
    # Fixed argv without a shell; only test-controlled paths are interpolated.
    return subprocess.run(  # noqa: S603
        command,
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


@pytest.mark.parametrize("source", ["environment", "dotenv"])
def test_uvicorn_factory_exits_non_zero_on_invalid_configuration(
    tmp_path: Path, source: str
) -> None:
    if source == "environment":
        result = _run_isolated_uvicorn(tmp_path, {"AIEL_ENVIRONMENT": "staging"}, None)
    else:
        # Only the copy's own .env can make the child fail here: this proves the
        # child resolved its .env inside tmp_path, not at apps/api/.env.
        result = _run_isolated_uvicorn(tmp_path, {}, "AIEL_ENVIRONMENT=staging\n")

    assert result.returncode != 0
    assert "AIEL_ENVIRONMENT" in result.stderr
    # Rejected values are not echoed (secret-safe error rendering).
    assert "staging" not in result.stderr
    # The traceback proves the child imported the isolated copy, not apps/api/app.
    assert str(tmp_path / "app" / "main_api.py") in result.stderr
    assert str(SOURCE_PACKAGE / "main_api.py") not in result.stderr


SYNTHETIC_MARKER = "Synthetic-Secret-7f3a9c"


@pytest.mark.parametrize(
    ("environment", "dotenv", "variable"),
    [
        # Invalid secret value itself, from the environment and from .env.
        (
            {"AIEL_DATABASE_URL": f"postgresql://u:{SYNTHETIC_MARKER}@localhost/aiel"},
            None,
            "AIEL_DATABASE_URL",
        ),
        (
            {},
            f"AIEL_DATABASE_URL=postgres://u:{SYNTHETIC_MARKER}@localhost/aiel\n",
            "AIEL_DATABASE_URL",
        ),
        # Valid secret next to a model-level production rule violation.
        (
            {
                "AIEL_DATABASE_URL": (
                    f"postgresql+psycopg://u:{SYNTHETIC_MARKER}@localhost/aiel"
                ),
                "AIEL_DEBUG": "true",
            },
            None,
            "AIEL_DEBUG",
        ),
        # Settings-source failure before validation: undecodable .env file.
        (
            {},
            (
                f"AIEL_DATABASE_URL=postgresql+psycopg://u:{SYNTHETIC_MARKER}@h/aiel\n"
            ).encode()
            + b"\xff\n",
            "UnicodeDecodeError",
        ),
    ],
)
def test_uvicorn_startup_failure_does_not_disclose_secrets(
    tmp_path: Path,
    environment: dict[str, str],
    dotenv: str | bytes | None,
    variable: str,
) -> None:
    result = _run_isolated_uvicorn(tmp_path, environment, dotenv)

    assert result.returncode != 0
    assert variable in result.stderr
    assert SYNTHETIC_MARKER not in result.stderr
    assert SYNTHETIC_MARKER not in result.stdout


# --- database lifecycle at runtime startup ------------------------------------


def _unused_loopback_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
    return port


def test_uvicorn_startup_requires_database_url(tmp_path: Path) -> None:
    result = _run_isolated_uvicorn(tmp_path, {}, None)

    assert result.returncode != 0
    assert "Application startup failed" in result.stderr
    assert "DatabaseConfigurationError: AIEL_DATABASE_URL is required" in result.stderr


def test_uvicorn_rejects_ambiguous_database_url_without_disclosure(
    tmp_path: Path,
) -> None:
    # Valid for Settings; SQLAlchemy would move the marker into the host name.
    url = f"postgresql+psycopg://u:x@{SYNTHETIC_MARKER}@localhost/aiel"

    result = _run_isolated_uvicorn(tmp_path, {"AIEL_DATABASE_URL": url}, None)

    assert result.returncode != 0
    assert "Application startup failed" in result.stderr
    assert "not parsed consistently" in result.stderr
    assert SYNTHETIC_MARKER not in result.stderr
    assert SYNTHETIC_MARKER not in result.stdout


def test_uvicorn_starts_and_stops_while_the_database_is_unavailable(
    tmp_path: Path,
) -> None:
    """Startup needs the configuration, not a reachable database.

    Nothing listens on the configured loopback port. The server serves
    ``/health`` and shuts down cleanly (engine disposed in the lifespan) on
    SIGINT. No database connection is attempted, so no error is logged.
    """
    port = _unused_loopback_port()
    url = f"postgresql+psycopg://u:{SYNTHETIC_MARKER}@127.0.0.1:{port}/aiel"
    command, env = _isolated_uvicorn_command(
        tmp_path, {"AIEL_DATABASE_URL": url, **AUTH_ENVIRONMENT}, None
    )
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
        response = httpx.get(f"http://127.0.0.1:{bound.group(1)}/health", timeout=10)
        process.send_signal(signal.SIGINT)
        remaining, _ = process.communicate(timeout=30)
        output.append(remaining)
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()

    log = "".join(output)
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert process.returncode == 0
    assert "Application startup complete" in log
    assert "Application shutdown complete" in log
    assert "Traceback" not in log
    assert SYNTHETIC_MARKER not in log


# --- production provider composition (Task 3.8.3 fix) ---------

OPENAI_KEY = SecretStr("synthetic-openai-key-0123456789")
ANTHROPIC_KEY = SecretStr("synthetic-anthropic-key-0123456789")


def _composed(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "environment": "test",
        "database_url": SecretStr(
            "postgresql+psycopg://aiel_app:synthetic@127.0.0.1:1/aiel"
        ),
        **AUTH_SETTINGS,
    }
    values.update(overrides)
    return Settings(**values)


class _RecordingGateway(LLMGateway):
    built: ClassVar[list[dict[Provider, Any]]] = []

    def __init__(self, registry: Any, adapters: Any, **kwargs: Any) -> None:
        _RecordingGateway.built.append(dict(adapters))
        super().__init__(registry, adapters, **kwargs)


@pytest.fixture
def gateways(monkeypatch: pytest.MonkeyPatch) -> list[dict[Provider, Any]]:
    _RecordingGateway.built = []
    monkeypatch.setattr(main_api, "LLMGateway", _RecordingGateway)
    return _RecordingGateway.built


def _forbid_clients(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("a provider client was constructed")

    for module in ("openai_adapter", "anthropic_adapter"):
        name = f"app.infrastructure.llm.{module}.create_{module.split('_')[0]}_client"
        monkeypatch.setattr(name, forbidden)


@pytest.mark.asyncio
async def test_configured_keys_build_adapters_that_are_closed_on_shutdown(
    gateways: list[dict[Provider, Any]],
) -> None:
    application = create_app(
        _composed(openai_api_key=OPENAI_KEY, anthropic_api_key=ANTHROPIC_KEY)
    )

    async with application.router.lifespan_context(application):
        (adapters,) = gateways
        assert isinstance(adapters[Provider.OPENAI], OpenAIAdapter)
        assert isinstance(adapters[Provider.ANTHROPIC], AnthropicAdapter)
        clients = [a._client for a in adapters.values()]
        assert not any(client.is_closed() for client in clients)  # still serving

    assert all(client.is_closed() for client in clients)


@pytest.mark.asyncio
async def test_only_the_configured_provider_gets_a_client(
    monkeypatch: pytest.MonkeyPatch, gateways: list[dict[Provider, Any]]
) -> None:
    monkeypatch.setattr(
        "app.infrastructure.llm.anthropic_adapter.create_anthropic_client",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("no key, no client")),
    )
    application = create_app(_composed(openai_api_key=OPENAI_KEY))

    async with application.router.lifespan_context(application):
        assert set(gateways[0]) == {Provider.OPENAI}


@pytest.mark.asyncio
async def test_missing_keys_construct_no_client(
    monkeypatch: pytest.MonkeyPatch, gateways: list[dict[Provider, Any]]
) -> None:
    _forbid_clients(monkeypatch)
    application = create_app(_composed())

    async with application.router.lifespan_context(application):
        assert gateways == [{}]


class _InjectedOpenAI:
    provider = Provider.OPENAI

    def stream(self, grant: Any, entry: Any, request: Any) -> Any:
        raise AssertionError("never called")


@pytest.mark.asyncio
@pytest.mark.parametrize("mapping", [{}, {Provider.OPENAI: _InjectedOpenAI()}])
async def test_an_injected_mapping_replaces_the_keys_and_builds_no_client(
    monkeypatch: pytest.MonkeyPatch,
    gateways: list[dict[Provider, Any]],
    mapping: dict[Provider, Any],
) -> None:
    _forbid_clients(monkeypatch)
    application = create_app(
        _composed(openai_api_key=OPENAI_KEY, anthropic_api_key=ANTHROPIC_KEY),
        llm_adapters=mapping,
    )

    async with application.router.lifespan_context(application):
        assert gateways == [mapping]  # exactly what was injected, even if empty


@pytest.mark.asyncio
async def test_a_partial_startup_failure_closes_the_clients_already_built(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    built: list[OpenAIAdapter | None] = []
    real = open_openai_adapter

    def spy(*args: Any, **kwargs: Any) -> OpenAIAdapter | None:
        adapter = real(*args, **kwargs)
        built.append(adapter)
        return adapter

    monkeypatch.setattr("app.main_api.open_openai_adapter", spy)
    # The Anthropic factory refuses an ambient header setting, after OpenAI's
    # client exists: startup fails half-built.
    monkeypatch.setenv("ANTHROPIC_CUSTOM_HEADERS", "x: y")
    application = create_app(
        _composed(openai_api_key=OPENAI_KEY, anthropic_api_key=ANTHROPIC_KEY)
    )

    with pytest.raises(AmbientConfigurationError):
        async with application.router.lifespan_context(application):
            pytest.fail("startup must fail")  # pragma: no cover

    (adapter,) = built
    assert adapter is not None
    assert adapter._client.is_closed()
    assert not hasattr(application.state, "chat_runtime")


@pytest.mark.asyncio
async def test_startup_sends_no_provider_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def forbidden(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("a provider request was sent")

    monkeypatch.setattr("httpx2.AsyncClient.send", forbidden)
    monkeypatch.setattr("httpx2.AsyncClient.request", forbidden)
    application = create_app(
        _composed(openai_api_key=OPENAI_KEY, anthropic_api_key=ANTHROPIC_KEY)
    )

    async with application.router.lifespan_context(application):
        await asyncio.sleep(0)  # nothing is scheduled that could send


# --- SDK isolation stays enforced (Import Linter) ------------


def _lint_imports(
    tmp_path: Path, edit: Callable[[Path], None] | None = None
) -> subprocess.CompletedProcess[str]:
    """Run Import Linter on a copy of ``app`` that ``edit`` may break."""
    shutil.copytree(
        SOURCE_PACKAGE,
        tmp_path / "app",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    shutil.copy(SOURCE_PACKAGE.parent / "pyproject.toml", tmp_path / "pyproject.toml")
    if edit is not None:
        edit(tmp_path)
    return subprocess.run(
        [
            sys.executable,
            "-c",
            "from importlinter.cli import lint_imports_command; lint_imports_command()",
        ],
        cwd=tmp_path,
        env={"PATH": os.environ.get("PATH", ""), "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def _append(relative: str, line: str) -> Callable[[Path], None]:
    def edit(root: Path) -> None:
        target = root / relative
        target.write_text(target.read_text() + f"\n{line}\n")

    return edit


def test_the_unmodified_tree_keeps_every_contract(tmp_path: Path) -> None:
    result = _lint_imports(tmp_path)

    assert result.returncode == 0, result.stdout
    assert "Contracts: 14 kept, 0 broken." in result.stdout


@pytest.mark.parametrize(
    ("relative", "line"),
    [
        # A direct SDK import in the composition root itself.
        ("app/main_api.py", "import openai"),
        ("app/main_api.py", "import anthropic"),
        # Indirect paths other than the two exempt edges.
        ("app/main_api.py", "from app.infrastructure.llm import MODEL_REGISTRY"),
        ("app/openapi_export.py", "import anthropic"),
        (
            "app/modules/conversations/api.py",
            "from app.infrastructure.llm.openai_adapter import OpenAIAdapter",
        ),
        ("app/api/__init__.py", "import openai"),
        ("app/infrastructure/llm/gateway.py", "import anthropic"),
        (
            "app/infrastructure/llm/router.py",
            "from app.infrastructure.llm.anthropic_adapter import AnthropicAdapter",
        ),
    ],
)
def test_sdk_imports_outside_the_adapters_stay_forbidden(
    tmp_path: Path, relative: str, line: str
) -> None:
    result = _lint_imports(tmp_path, _append(relative, line))

    assert result.returncode != 0, result.stdout
    assert "Provider SDKs and their HTTP stack are used only by provider" in (
        result.stdout
    )
    assert "BROKEN" in result.stdout


@pytest.mark.parametrize(
    ("relative", "line", "contract"),
    [
        # The generic job queue stays free of domain modules (process layers).
        (
            "app/infrastructure/jobs/repository.py",
            "from app.modules.knowledge import lifecycle",
            "Composition roots on top",
        ),
        (
            "app/infrastructure/jobs/worker.py",
            "import app.modules.ingestion",
            "Composition roots on top",
        ),
        # Ingestion uses the knowledge public interface, never its persistence.
        (
            "app/modules/ingestion/kinds.py",
            "from app.modules.knowledge.infrastructure import versions",
            "Knowledge persistence is private",
        ),
        # Knowledge never depends on ingestion or conversations.
        (
            "app/modules/knowledge/lifecycle.py",
            "import app.modules.ingestion",
            "Knowledge does not depend on the ingestion module",
        ),
        (
            "app/modules/ingestion/retry.py",
            "import app.modules.conversations",
            "Knowledge depends on no other domain module",
        ),
        # The two process entry points stay independent of each other.
        (
            "app/main_worker.py",
            "import app.main_api",
            "Composition roots on top",
        ),
        # The API runtime and the worker import no migration tooling.
        (
            "app/main_worker.py",
            "import alembic",
            "The API runtime does not import migration tooling",
        ),
    ],
)
def test_the_job_and_ingestion_boundaries_stay_enforced(
    tmp_path: Path, relative: str, line: str, contract: str
) -> None:
    result = _lint_imports(tmp_path, _append(relative, line))

    assert result.returncode != 0, result.stdout
    assert contract in result.stdout
    assert "BROKEN" in result.stdout
