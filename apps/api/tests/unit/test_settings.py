"""Unit tests for the typed application configuration."""

import os
from pathlib import Path

import pytest
from pydantic import ValidationError

import app
from app.config import ENV_FILE_PATH, Settings

LLM_DEFAULTS = {
    "llm_private_max_output_tokens": 4_096,
    "llm_demo_max_output_tokens": 512,
    "llm_private_max_input_bytes": 65_536,
    "llm_demo_max_input_bytes": 8_192,
    "llm_connect_timeout_seconds": 5,
    "llm_idle_timeout_seconds": 30,
    "llm_private_first_delta_seconds": 60,
    "llm_demo_first_delta_seconds": 30,
    "llm_private_run_deadline_seconds": 120,
    "llm_demo_run_deadline_seconds": 60,
    "llm_budget_project_global_micro_usd": 3_000_000,
    "llm_budget_private_user_micro_usd": 2_000_000,
    "llm_budget_demo_global_micro_usd": 500_000,
    "llm_budget_demo_session_micro_usd": 100_000,
    "llm_private_runs_per_hour": 30,
    "llm_private_runs_per_day": 200,
    "llm_demo_runs_per_10_minutes": 5,
    "llm_demo_runs_per_session": 10,
    "llm_demo_runs_per_day": 100,
    "chat_private_conversations_per_hour": 30,
    "chat_private_conversations_per_day": 200,
    "chat_demo_conversations_per_10_minutes": 3,
    "chat_demo_conversations_per_session": 5,
    "chat_demo_conversations_per_day": 200,
    "chat_private_message_max_bytes": 16_384,
    "chat_demo_message_max_bytes": 2_048,
    "chat_max_request_bytes": 131_072,
    "chat_private_active_runs_per_user": 2,
    "chat_demo_active_runs_per_session": 1,
}
DEFAULTS = {
    "app_name": "AI Engineering Lab API",
    "app_version": "0.1.0",
    "environment": "production",
    "debug": False,
    "api_docs_enabled": False,
    "database_url": None,
    "migration_database_url": None,
    "worker_database_url": None,
    "worker_concurrency": 1,
    "worker_poll_interval_seconds": 1,
    "worker_recovery_interval_seconds": 5,
    "worker_shutdown_timeout_seconds": 30,
    "openai_api_key": None,
    "anthropic_api_key": None,
    "auth_issuer": None,
    "auth_audience": None,
    "auth_client_id": None,
    "demo_issuance_limit_per_hour": 30,
    "demo_issuance_limit_per_day": 200,
    **LLM_DEFAULTS,
}


def _error_locations(error: ValidationError) -> set[str]:
    return {str(part) for detail in error.errors() for part in detail["loc"]}


# --- defaults -----------------------------------------------------------------


def test_defaults_without_any_configuration() -> None:
    settings = Settings()

    assert settings.model_dump() == DEFAULTS


# --- environment variables ----------------------------------------------------


def test_environment_variables_are_loaded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AIEL_APP_NAME", "Env API")
    monkeypatch.setenv("AIEL_APP_VERSION", "2.3.4")
    monkeypatch.setenv("AIEL_ENVIRONMENT", "development")
    monkeypatch.setenv("AIEL_DEBUG", "true")
    monkeypatch.setenv("AIEL_API_DOCS_ENABLED", "1")

    settings = Settings()

    assert settings.model_dump() == {
        "app_name": "Env API",
        "app_version": "2.3.4",
        "environment": "development",
        "debug": True,
        "api_docs_enabled": True,
        "database_url": None,
        "migration_database_url": None,
        "worker_database_url": None,
        "worker_concurrency": 1,
        "worker_poll_interval_seconds": 1,
        "worker_recovery_interval_seconds": 5,
        "worker_shutdown_timeout_seconds": 30,
        "openai_api_key": None,
        "anthropic_api_key": None,
        "auth_issuer": None,
        "auth_audience": None,
        "auth_client_id": None,
        "demo_issuance_limit_per_hour": 30,
        "demo_issuance_limit_per_day": 200,
        **LLM_DEFAULTS,
    }


def test_unknown_variables_are_ignored(
    monkeypatch: pytest.MonkeyPatch, isolated_settings_env: Path
) -> None:
    monkeypatch.setenv("AIEL_UNKNOWN_SETTING", "x")
    monkeypatch.setenv("APP_NAME", "Unprefixed")
    monkeypatch.setenv("DEBUG", "true")
    monkeypatch.setenv("ENVIRONMENT", "staging")
    isolated_settings_env.write_text(
        "AIEL_UNKNOWN_SETTING=x\nAPP_NAME=Unprefixed\nENVIRONMENT=staging\n",
        encoding="utf-8",
    )

    assert Settings().model_dump() == DEFAULTS


def test_variable_names_are_case_sensitive(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("aiel_environment", "staging")
    monkeypatch.setenv("Aiel_Debug", "true")

    assert Settings().model_dump() == DEFAULTS


# --- .env file ----------------------------------------------------------------


def test_env_file_is_loaded(isolated_settings_env: Path) -> None:
    isolated_settings_env.write_text(
        "# comment\n"
        "AIEL_APP_NAME=Dotenv API\n"
        "AIEL_APP_VERSION=1.0.0-rc.1+build.7\n"
        "AIEL_ENVIRONMENT=test\n"
        "AIEL_DEBUG=yes\n"
        "AIEL_API_DOCS_ENABLED=on\n",
        encoding="utf-8",
    )

    settings = Settings()

    assert settings.app_name == "Dotenv API"
    assert settings.app_version == "1.0.0-rc.1+build.7"
    assert settings.environment == "test"
    assert settings.debug is True
    assert settings.api_docs_enabled is True


def test_missing_env_file_is_not_an_error(isolated_settings_env: Path) -> None:
    assert not isolated_settings_env.exists()

    assert Settings().model_dump() == DEFAULTS


def test_env_file_path_is_independent_of_working_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    api_root = Path(app.__file__).resolve().parent.parent
    assert api_root / ".env" == ENV_FILE_PATH
    assert ENV_FILE_PATH.is_absolute()

    # A .env file in the current working directory is not picked up.
    cwd = tmp_path / "elsewhere"
    cwd.mkdir()
    (cwd / ".env").write_text("AIEL_ENVIRONMENT=staging\n", encoding="utf-8")
    monkeypatch.chdir(cwd)

    assert Settings().model_dump() == DEFAULTS


# --- precedence ---------------------------------------------------------------


def test_precedence_explicit_over_environment_over_env_file_over_defaults(
    monkeypatch: pytest.MonkeyPatch, isolated_settings_env: Path
) -> None:
    isolated_settings_env.write_text(
        "AIEL_APP_NAME=From dotenv\nAIEL_APP_VERSION=3.0.0\nAIEL_ENVIRONMENT=test\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("AIEL_APP_NAME", "From environment")
    monkeypatch.setenv("AIEL_ENVIRONMENT", "development")

    settings = Settings(environment="test")

    assert settings.environment == "test"  # explicit beats environment
    assert settings.app_name == "From environment"  # environment beats .env
    assert settings.app_version == "3.0.0"  # .env beats default
    assert settings.debug is False  # default


def test_explicit_values_override_invalid_lower_sources(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AIEL_DEBUG", "true")

    assert Settings(environment="development").debug is True
    assert Settings(debug=False).debug is False


# --- invalid values -----------------------------------------------------------


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("AIEL_APP_NAME", ""),
        ("AIEL_APP_NAME", "   "),
        ("AIEL_APP_NAME", "\t\n"),
        ("AIEL_APP_VERSION", ""),
        ("AIEL_APP_VERSION", "1.2"),
        ("AIEL_APP_VERSION", "v1.2.3"),
        ("AIEL_APP_VERSION", "1.2.3.4"),
        ("AIEL_APP_VERSION", "1.2.-3"),
        ("AIEL_APP_VERSION", "1.2.3-"),
        ("AIEL_APP_VERSION", "1.2.3+"),
        ("AIEL_APP_VERSION", "1.2.3-rc_1"),
        ("AIEL_APP_VERSION", "1.2.3 "),
        ("AIEL_APP_VERSION", "1.2.3\n"),
        # A non-ASCII digit must not count as a version number.
        ("AIEL_APP_VERSION", "\N{ARABIC-INDIC DIGIT ONE}.2.3"),
        ("AIEL_ENVIRONMENT", ""),
        ("AIEL_ENVIRONMENT", "staging"),
        ("AIEL_ENVIRONMENT", "Production"),
        ("AIEL_ENVIRONMENT", "prod"),
        ("AIEL_ENVIRONMENT", "TEST"),
        ("AIEL_DEBUG", ""),
        ("AIEL_DEBUG", "maybe"),
        ("AIEL_DEBUG", "2"),
        ("AIEL_API_DOCS_ENABLED", ""),
        ("AIEL_API_DOCS_ENABLED", "enabled"),
    ],
)
def test_invalid_environment_value_is_rejected_and_identified(
    monkeypatch: pytest.MonkeyPatch, variable: str, value: str
) -> None:
    monkeypatch.setenv("AIEL_ENVIRONMENT", "development")  # isolate production rules
    monkeypatch.setenv(variable, value)

    with pytest.raises(ValidationError) as exc_info:
        Settings()

    assert _error_locations(exc_info.value) == {variable}


def test_invalid_env_file_value_is_rejected_and_identified(
    isolated_settings_env: Path,
) -> None:
    isolated_settings_env.write_text("AIEL_ENVIRONMENT=staging\n", encoding="utf-8")

    with pytest.raises(ValidationError) as exc_info:
        Settings()

    assert _error_locations(exc_info.value) == {"AIEL_ENVIRONMENT"}


def test_empty_env_file_value_is_invalid_not_unset(isolated_settings_env: Path) -> None:
    isolated_settings_env.write_text("AIEL_APP_NAME=\n", encoding="utf-8")

    with pytest.raises(ValidationError) as exc_info:
        Settings()

    assert _error_locations(exc_info.value) == {"AIEL_APP_NAME"}


@pytest.mark.parametrize(
    "version",
    [
        "0.0.0",
        "1.2.3",
        "10.20.30",
        "1.0.0-alpha",
        "1.0.0-rc.1",
        "1.0.0+build.5",
        "1.0.0-beta.2+exp.sha.5114f85",
        "1.0.0-x-y",
    ],
)
def test_valid_versions_are_accepted(version: str) -> None:
    assert Settings(app_version=version).app_version == version


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("true", True),
        ("1", True),
        ("yes", True),
        ("false", False),
        ("0", False),
        ("off", False),
    ],
)
def test_boolean_parsing(
    monkeypatch: pytest.MonkeyPatch, value: str, expected: bool
) -> None:
    monkeypatch.setenv("AIEL_ENVIRONMENT", "development")
    monkeypatch.setenv("AIEL_DEBUG", value)
    monkeypatch.setenv("AIEL_API_DOCS_ENABLED", value)

    settings = Settings()

    assert settings.debug is expected
    assert settings.api_docs_enabled is expected


# --- production rules ---------------------------------------------------------


@pytest.mark.parametrize(
    ("debug", "docs", "variable"),
    [(True, False, "AIEL_DEBUG"), (False, True, "AIEL_API_DOCS_ENABLED")],
)
def test_production_rejects_debug_or_docs(
    debug: bool, docs: bool, variable: str
) -> None:
    with pytest.raises(ValidationError, match=variable):
        Settings(environment="production", debug=debug, api_docs_enabled=docs)


def test_production_rule_applies_to_environment_variables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AIEL_API_DOCS_ENABLED", "true")  # environment defaults to prod

    with pytest.raises(ValidationError, match="AIEL_API_DOCS_ENABLED"):
        Settings()


@pytest.mark.parametrize("environment", ["development", "test"])
@pytest.mark.parametrize("debug", [True, False])
@pytest.mark.parametrize("docs", [True, False])
def test_non_production_accepts_any_combination(
    environment: str, debug: bool, docs: bool
) -> None:
    settings = Settings.model_validate(
        {"environment": environment, "debug": debug, "api_docs_enabled": docs}
    )

    assert (settings.debug, settings.api_docs_enabled) == (debug, docs)


# --- test isolation -----------------------------------------------------------


def test_fixture_isolates_shell_environment_and_real_env_file(
    isolated_settings_env: Path,
) -> None:
    assert not [name for name in os.environ if name.upper().startswith("AIEL_")]
    assert Settings.model_config["env_file"] == isolated_settings_env
    assert isolated_settings_env != ENV_FILE_PATH
