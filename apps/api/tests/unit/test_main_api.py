"""Tests for the API composition root."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from pydantic import ValidationError

import app as app_package
from app.config import Settings
from app.main_api import create_app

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


@pytest.mark.parametrize("source", ["environment", "dotenv"])
def test_uvicorn_factory_exits_non_zero_on_invalid_configuration(
    tmp_path: Path, source: str
) -> None:
    """Run the real ``uvicorn --factory`` CLI in a fully isolated child process.

    The in-process ``.env`` redirect from ``tests/unit/conftest.py`` does not reach
    a child interpreter, so the child instead runs a copy of the ``app`` package
    placed in ``tmp_path``. ``ENV_FILE_PATH`` is derived from the package location,
    so in the child it resolves to ``tmp_path / ".env"`` and the real
    ``apps/api/.env`` is never on the lookup path. The child gets a minimal
    environment, so nothing is inherited from the developer's shell.
    """
    source_package = Path(app_package.__file__).resolve().parent
    shutil.copytree(
        source_package,
        tmp_path / "app",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    env = {"PATH": os.environ.get("PATH", ""), "PYTHONDONTWRITEBYTECODE": "1"}
    if source == "environment":
        env["AIEL_ENVIRONMENT"] = "staging"
    else:
        # Only the copy's own .env can make the child fail here: this proves the
        # child resolved its .env inside tmp_path, not at apps/api/.env.
        (tmp_path / ".env").write_text("AIEL_ENVIRONMENT=staging\n", encoding="utf-8")

    # Fixed argv without a shell; only test-controlled paths are interpolated.
    result = subprocess.run(  # noqa: S603
        [
            sys.executable,
            "-m",
            "uvicorn",
            "--factory",
            "app.main_api:create_app",
            "--app-dir",
            str(tmp_path),
            "--port",
            "0",
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert result.returncode != 0
    assert "AIEL_ENVIRONMENT" in result.stderr
    assert "staging" in result.stderr
    # The traceback proves the child imported the isolated copy, not apps/api/app.
    assert str(tmp_path / "app" / "main_api.py") in result.stderr
    assert str(source_package / "main_api.py") not in result.stderr
