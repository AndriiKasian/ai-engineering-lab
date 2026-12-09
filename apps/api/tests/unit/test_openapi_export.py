"""Tests for the deterministic OpenAPI export (``app.openapi_export``)."""

import json
import os
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute

import app as app_package
from app import main_api
from app.config import Settings
from app.main_api import create_app
from app.openapi_export import (
    build_openapi_document,
    contract_settings,
    export_openapi,
    main,
    render_openapi_document,
)

API_ROOT = Path(app_package.__file__).resolve().parent.parent
DEFAULTS = Settings.model_fields

# Values that would change or break a normally configured application.
HOSTILE_ENVIRONMENT = {
    "AIEL_APP_NAME": "Hostile Name",
    "AIEL_APP_VERSION": "9.9.9",
    "AIEL_ENVIRONMENT": "development",
    "AIEL_DEBUG": "true",
    "AIEL_API_DOCS_ENABLED": "true",
    # Unreachable on purpose: the export must never connect.
    "AIEL_DATABASE_URL": "postgresql+psycopg://user:secret@192.0.2.1:5432/db",
    # Invalid on purpose: authentication settings are not needed for the export.
    "AIEL_AUTH_ISSUER": "http://hostile.example",
    "AIEL_AUTH_AUDIENCE": "hostile audience",
    "AIEL_AUTH_CLIENT_ID": "hostile/client",
}


def _run_export(
    extra_env: dict[str, str], *args: str
) -> subprocess.CompletedProcess[bytes]:
    """Run the documented export command in a fresh interpreter."""
    env = {
        name: value
        for name, value in os.environ.items()
        if not name.upper().startswith(("AIEL_", "PG"))
    }
    env.update(extra_env)
    # Fixed argv without a shell; only test-controlled values are interpolated.
    return subprocess.run(  # noqa: S603
        [sys.executable, "-m", "app.openapi_export", *args],
        cwd=API_ROOT,
        env=env,
        capture_output=True,
        timeout=60,
        check=False,
    )


# --- correctness ----------------------------------------------------------------


def test_document_is_the_applications_own_openapi() -> None:
    # The autouse fixture isolates the environment and .env, so Settings() holds
    # the defaults here: the reference is the normally built application.
    reference = create_app(Settings()).openapi()

    assert build_openapi_document() == reference


def _schema_routes(application: FastAPI) -> set[tuple[str, str]]:
    """Collect (path, method) of every schema-visible route, included routers too.

    FastAPI 0.165 keeps an included router behind a wrapper that references the
    original router (``original_router``, an internal attribute; see the TB-002
    lessons learned). Assumes ``include_router`` adds no prefix: a router that
    needs one carries it itself (``APIRouter(prefix="/api/v1")``, Task 2.3.3), so
    its stored route paths are the real paths.
    """
    found: set[tuple[str, str]] = set()
    pending: list[Any] = list(application.routes)
    while pending:
        route = pending.pop()
        if isinstance(route, APIRoute):
            if route.include_in_schema:
                methods = route.methods or set()
                found.update((route.path, method.lower()) for method in methods)
        elif (included := getattr(route, "original_router", None)) is not None:
            pending.extend(included.routes)
    return found


def test_document_covers_exactly_the_real_routes() -> None:
    routes = _schema_routes(create_app(contract_settings()))
    document = build_openapi_document()
    operations = {
        (path, method) for path, item in document["paths"].items() for method in item
    }

    assert operations == routes
    assert ("/health", "get") in operations
    assert ("/api/v1/me", "get") in operations


def test_health_contract_is_exported() -> None:
    document = build_openapi_document()

    assert document["openapi"].startswith("3.1.")
    response = document["paths"]["/health"]["get"]["responses"]["200"]
    schema_ref = response["content"]["application/json"]["schema"]["$ref"]
    assert schema_ref == "#/components/schemas/HealthResponse"
    health = document["components"]["schemas"]["HealthResponse"]
    assert health["required"] == ["status"]
    assert health["properties"]["status"]["const"] == "ok"
    assert health["additionalProperties"] is False


def test_info_uses_the_settings_defaults() -> None:
    info = build_openapi_document()["info"]

    assert info == {
        "title": DEFAULTS["app_name"].default,
        "version": DEFAULTS["app_version"].default,
    }


# --- canonical rendering and determinism ------------------------------------------


def test_rendering_is_canonical_json() -> None:
    document = build_openapi_document()
    text = render_openapi_document(document)

    assert json.loads(text) == document
    assert text.endswith("}\n")
    assert not text.endswith("\n\n")
    assert "\r" not in text
    assert text == json.dumps(json.loads(text), indent=2, sort_keys=True) + "\n"


def test_rendering_does_not_depend_on_key_order() -> None:
    document: dict[str, Any] = {"b": {"y": 1, "x": [2, 1]}, "a": "ä"}
    reordered: dict[str, Any] = {"a": "ä", "b": {"x": [2, 1], "y": 1}}

    rendered = render_openapi_document(document)
    assert rendered == render_openapi_document(reordered)
    # Lists keep their order; only object keys are sorted. Non-ASCII stays UTF-8.
    assert json.loads(rendered)["b"]["x"] == [2, 1]
    assert '"a": "ä"' in rendered


def test_export_is_stable_within_a_process() -> None:
    assert export_openapi() == export_openapi()


@pytest.mark.parametrize("hash_seed", ["0", "1", "4242"])
def test_export_command_is_byte_identical_across_processes(hash_seed: str) -> None:
    result = _run_export({"PYTHONHASHSEED": hash_seed})

    assert result.returncode == 0, result.stderr
    assert result.stderr == b""
    assert result.stdout == export_openapi().encode("utf-8")


# --- independence from configuration and runtime services ---------------------------


def test_export_ignores_the_environment() -> None:
    result = _run_export(HOSTILE_ENVIRONMENT)

    assert result.returncode == 0, result.stderr
    assert result.stdout == export_openapi().encode("utf-8")
    assert b"Hostile" not in result.stdout
    assert b"secret" not in result.stdout


def test_export_succeeds_with_invalid_environment_configuration() -> None:
    # The application's normal settings would refuse to load this.
    result = _run_export({"AIEL_ENVIRONMENT": "staging", "AIEL_APP_VERSION": "x"})

    assert result.returncode == 0, result.stderr
    assert result.stdout == export_openapi().encode("utf-8")


def test_export_ignores_the_dotenv_file(isolated_settings_env: Path) -> None:
    isolated_settings_env.write_text(
        "AIEL_APP_NAME=Dotenv Name\nAIEL_APP_VERSION=7.7.7\n", encoding="utf-8"
    )
    # The redirected .env is really read by the normal settings ...
    assert Settings().app_name == "Dotenv Name"

    # ... but not by the export.
    assert build_openapi_document()["info"]["title"] == DEFAULTS["app_name"].default


def test_contract_settings_are_the_validated_production_defaults() -> None:
    settings = contract_settings()

    assert isinstance(settings, Settings)
    assert settings.environment == "production"
    assert settings.debug is False
    assert settings.api_docs_enabled is False
    assert settings.database_url is None
    assert settings.migration_database_url is None
    assert settings.auth_issuer is None
    assert settings.auth_audience is None
    assert settings.auth_client_id is None


def test_export_never_creates_the_database(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("the export must not create the database")

    monkeypatch.setattr(main_api, "create_database", refuse)

    assert export_openapi() == render_openapi_document(build_openapi_document())


def test_export_opens_no_network_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("the export must not open a network connection")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)

    assert json.loads(export_openapi())["paths"]


# --- production policy ------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/openapi.json", "/docs", "/redoc"])
async def test_served_documentation_stays_disabled(path: str) -> None:
    application = create_app(contract_settings())
    transport = httpx.ASGITransport(app=application)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as client:
        response = await client.get(path)

    assert response.status_code == 404


# --- command-line interface --------------------------------------------------------


def test_output_file_equals_stdout(tmp_path: Path) -> None:
    target = tmp_path / "openapi.json"

    assert main(["--output", str(target)]) == 0
    assert target.read_bytes() == export_openapi().encode("utf-8")


def test_command_writes_the_output_file(tmp_path: Path) -> None:
    target = tmp_path / "openapi.json"
    result = _run_export({}, "--output", str(target))

    assert result.returncode == 0, result.stderr
    assert result.stdout == b""
    assert target.read_bytes() == export_openapi().encode("utf-8")


def test_missing_output_directory_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / "missing" / "openapi.json"

    with pytest.raises(SystemExit) as raised:
        main(["--output", str(target)])

    assert raised.value.code == 2
    assert "directory does not exist" in capsys.readouterr().err
    assert not target.parent.exists()
