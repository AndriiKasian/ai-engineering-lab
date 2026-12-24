"""Secret handling in the application settings (``AIEL_DATABASE_URL``).

Negative security tests: a secret must not appear in any rendering of a settings
validation error (``str``, ``repr``, ``errors()``, ``json()``, exception chain), in
settings-source failures, in logs or captured output, in the settings
representation or in the OpenAPI document. All values are synthetic. These tests do
not cover inspection of traceback locals or process memory.
"""

import json
import logging
from pathlib import Path
from typing import Any, get_args

import httpx
import pytest
from pydantic import SecretStr, ValidationError, field_validator
from pydantic_core import PydanticCustomError
from pydantic_settings import SettingsError
from pydantic_settings.sources.providers import dotenv as dotenv_provider

from app.config import Settings, load_settings
from app.config.settings import _BUILTIN_MESSAGES, Environment, _safe_error_details
from app.main_api import create_app

# A synthetic marker that must never be rendered; it is the password in every URL.
MARKER = "Synthetic-Secret-7f3a9c"
VALID_URL = f"postgresql+psycopg://aiel_app:{MARKER}@localhost:5432/aiel"

# Every API path (Tasks 1.2.3, 2.3.3, Block 2.5 and Task 3.8.1).
API_PATHS = {
    "/health",
    "/api/v1/me",
    "/api/v1/auth/demo-sessions",
    "/api/v1/auth/demo-sessions/current",
    "/api/v1/collections",
    "/api/v1/collections/{collection_id}",
    "/api/v1/conversations",
    "/api/v1/conversations/{conversation_id}",
    "/api/v1/conversations/{conversation_id}/runs",
    "/api/v1/chat/runs/{run_id}",
    "/api/v1/chat/runs/{run_id}/cancel",
    "/api/v1/models",
}


def _assert_no_exception_chain(error: BaseException) -> None:
    # Neither an explicit cause nor an implicit context may retain the original.
    assert error.__cause__ is None
    assert error.__context__ is None


def _assert_secret_not_rendered(error: ValidationError) -> None:
    renderings = [
        str(error),
        repr(error),
        str(error.errors()),
        error.json(),
        json.dumps(error.errors(include_url=False), default=str),
    ]
    for rendering in renderings:
        assert MARKER not in rendering
    _assert_no_exception_chain(error)
    for detail in error.errors():
        assert detail["input"] == "[hidden]"
        assert "ctx" not in detail  # no validation context, no exception objects


def _locations(error: ValidationError) -> set[str]:
    return {str(part) for detail in error.errors() for part in detail["loc"]}


# --- valid values -------------------------------------------------------------


def test_database_url_is_optional() -> None:
    assert Settings().database_url is None


@pytest.mark.parametrize(
    "url",
    [
        VALID_URL,
        "postgresql+psycopg://localhost/aiel",
        "postgresql+psycopg://aiel_app@db.internal:6543/aiel",
        f"postgresql+psycopg://aiel_app:{MARKER}%40%2F@127.0.0.1/aiel",
        f"postgresql+psycopg://aiel_app:{MARKER}@[::1]:5432/aiel",
        f"postgresql+psycopg://aiel_app:{MARKER}@db.example/aiel?sslmode=require",
        f"postgresql+psycopg://aiel_app:{MARKER}%20%23%3F@localhost/aiel",
        f"postgresql+psycopg://[2001:db8::1]:5432/aiel?application_name={MARKER}",
    ],
)
def test_valid_database_urls_are_accepted(
    monkeypatch: pytest.MonkeyPatch, url: str
) -> None:
    monkeypatch.setenv("AIEL_DATABASE_URL", url)

    database_url = Settings().database_url

    assert database_url is not None
    assert database_url.get_secret_value() == url


def test_database_url_from_env_file_and_precedence(
    monkeypatch: pytest.MonkeyPatch, isolated_settings_env: Path
) -> None:
    isolated_settings_env.write_text(
        "AIEL_DATABASE_URL=postgresql+psycopg://dotenv@localhost/aiel\n",
        encoding="utf-8",
    )
    from_dotenv = Settings().database_url
    assert from_dotenv is not None
    assert from_dotenv.get_secret_value().startswith("postgresql+psycopg://dotenv@")

    monkeypatch.setenv("AIEL_DATABASE_URL", VALID_URL)
    from_environment = Settings().database_url
    assert from_environment is not None
    assert from_environment.get_secret_value() == VALID_URL

    explicit = Settings(database_url=SecretStr("postgresql+psycopg://code@h/aiel"))
    assert explicit.database_url is not None
    assert explicit.database_url.get_secret_value().startswith(
        "postgresql+psycopg://code@"
    )


def test_secret_is_masked_in_settings_representations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AIEL_DATABASE_URL", VALID_URL)

    settings = Settings()

    for rendering in (
        repr(settings),
        str(settings),
        settings.model_dump_json(),
        str(settings.model_dump()),
    ):
        assert MARKER not in rendering


# --- invalid values: rejected, identified, never rendered ---------------------


@pytest.mark.parametrize(
    "url",
    [
        "",
        "   ",
        MARKER,
        f"postgres://aiel_app:{MARKER}@localhost/aiel",
        f"postgresql://aiel_app:{MARKER}@localhost/aiel",
        f"postgresql+asyncpg://aiel_app:{MARKER}@localhost/aiel",
        f"POSTGRESQL+PSYCOPG://aiel_app:{MARKER}@localhost/aiel",
        f"postgresql+psycopg://aiel_app:{MARKER}@/aiel",
        f"postgresql+psycopg://aiel_app:{MARKER}@localhost",
        f"postgresql+psycopg://aiel_app:{MARKER}@localhost/",
        f"postgresql+psycopg://aiel_app:{MARKER}@localhost/aiel/extra",
        f"postgresql+psycopg://aiel_app:{MARKER}@localhost/aiel#{MARKER}",
        f"postgresql+psycopg://aiel_app:{MARKER}@localhost:0/aiel",
        f"postgresql+psycopg://aiel_app:{MARKER}@localhost:65536/aiel",
        f"postgresql+psycopg://aiel_app:{MARKER}@localhost:{MARKER}/aiel",
        f"postgresql+psycopg://aiel_app:{MARKER}@[::1/aiel",
        # Fragment delimiter, also empty and inside the password.
        f"postgresql+psycopg://aiel_app:{MARKER}@localhost/aiel#",
        f"postgresql+psycopg://aiel_app:{MARKER}#x@localhost/aiel",
        # Raw whitespace and control characters (urlsplit would drop some).
        f"postgresql+psycopg://aiel_app:{MARKER}@localhost/ai el",
        f"postgresql+psycopg://aiel_app:{MARKER}\t@localhost/aiel",
        f"postgresql+psycopg://aiel_app:{MARKER}@local\nhost/aiel",
        f"postgresql+psycopg://aiel_app:{MARKER}@localhost/aiel\r",
        f"postgresql+psycopg://aiel_app:{MARKER}\x7f@localhost/aiel",
        f"postgresql+psycopg://aiel_app:{MARKER}\u00a0@localhost/aiel",
        f"postgresql+psycopg://aiel_app:{MARKER}\u200b@localhost/aiel",
        f" postgresql+psycopg://aiel_app:{MARKER}@localhost/aiel",
    ],
)
def test_invalid_database_url_is_rejected_without_disclosure(
    monkeypatch: pytest.MonkeyPatch, url: str
) -> None:
    monkeypatch.setenv("AIEL_DATABASE_URL", url)

    with pytest.raises(ValidationError) as exc_info:
        Settings()

    assert _locations(exc_info.value) == {"AIEL_DATABASE_URL"}
    (detail,) = exc_info.value.errors()
    assert detail["type"] == "database_url_format"
    assert detail["msg"].startswith("AIEL_DATABASE_URL must be a postgresql+psycopg://")
    _assert_secret_not_rendered(exc_info.value)


@pytest.mark.parametrize("character", ["\x00", "\x1b", "\u2028", "\ufeff"])
def test_explicit_url_with_control_character_is_rejected(character: str) -> None:
    # Environment variables cannot carry NUL; explicit values can.
    url = f"postgresql+psycopg://aiel_app:{MARKER}{character}@localhost/aiel"

    with pytest.raises(ValidationError) as exc_info:
        Settings(database_url=SecretStr(url))

    assert exc_info.value.errors()[0]["type"] == "database_url_format"
    _assert_secret_not_rendered(exc_info.value)


def test_invalid_database_url_from_env_file_is_not_disclosed(
    isolated_settings_env: Path,
) -> None:
    isolated_settings_env.write_text(
        f"AIEL_DATABASE_URL=postgresql://aiel_app:{MARKER}@localhost/aiel\n",
        encoding="utf-8",
    )

    with pytest.raises(ValidationError) as exc_info:
        Settings()

    assert _locations(exc_info.value) == {"AIEL_DATABASE_URL"}
    _assert_secret_not_rendered(exc_info.value)


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("AIEL_DEBUG", "true"),  # model-level production rule: all inputs in scope
        ("AIEL_API_DOCS_ENABLED", "true"),
        ("AIEL_ENVIRONMENT", "staging"),  # field error next to a valid secret
        ("AIEL_APP_VERSION", "1.2"),
    ],
)
def test_other_errors_do_not_disclose_a_valid_secret(
    monkeypatch: pytest.MonkeyPatch, variable: str, value: str
) -> None:
    monkeypatch.setenv("AIEL_DATABASE_URL", VALID_URL)
    monkeypatch.setenv(variable, value)

    with pytest.raises(ValidationError, match=variable) as exc_info:
        Settings()

    _assert_secret_not_rendered(exc_info.value)


def test_explicit_secret_value_is_not_disclosed() -> None:
    with pytest.raises(ValidationError) as exc_info:
        Settings(database_url=SecretStr(f"mysql://aiel_app:{MARKER}@localhost/aiel"))

    _assert_secret_not_rendered(exc_info.value)


def test_non_secret_errors_keep_type_location_and_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AIEL_ENVIRONMENT", "staging")

    with pytest.raises(ValidationError) as exc_info:
        Settings()

    (detail,) = exc_info.value.errors()
    assert detail["type"] == "literal_error"
    assert detail["loc"] == ("AIEL_ENVIRONMENT",)
    assert detail["msg"] == "Input should be 'development', 'test' or 'production'"
    assert "staging" not in str(exc_info.value)  # inputs are hidden uniformly


@pytest.mark.parametrize(
    ("variable", "value", "error_type"),
    [
        ("AIEL_APP_NAME", " ", "app_name_blank"),
        ("AIEL_APP_VERSION", "1.2", "app_version_format"),
        ("AIEL_DEBUG", "maybe", "bool_parsing"),
    ],
)
def test_rule_errors_keep_their_type_and_fixed_message(
    monkeypatch: pytest.MonkeyPatch, variable: str, value: str, error_type: str
) -> None:
    monkeypatch.setenv("AIEL_ENVIRONMENT", "development")
    monkeypatch.setenv(variable, value)

    with pytest.raises(ValidationError) as exc_info:
        Settings()

    (detail,) = exc_info.value.errors()
    assert detail["type"] == error_type
    assert detail["loc"] == (variable,)
    _assert_secret_not_rendered(exc_info.value)


# --- sanitization of untrusted validator output -------------------------------


class _LeakyValueError(Settings):
    """A validator whose exception message quotes the secret."""

    @field_validator("database_url")
    @classmethod
    def _leak(cls, value: SecretStr | None) -> SecretStr | None:
        raise ValueError(f"rejected {value.get_secret_value() if value else ''}")


class _LeakyCustomError(Settings):
    """A validator whose error context carries the secret."""

    @field_validator("database_url")
    @classmethod
    def _leak(cls, value: SecretStr | None) -> SecretStr | None:
        secret = value.get_secret_value() if value else ""
        raise PydanticCustomError("leaky", "rejected {secret}", {"secret": secret})


class _LeakyAssertion(Settings):
    """A validator failing an assertion whose message quotes the secret."""

    @field_validator("database_url")
    @classmethod
    def _leak(cls, value: SecretStr | None) -> SecretStr | None:
        secret = value.get_secret_value() if value else ""
        assert secret == "", f"rejected {secret}"
        return value


@pytest.mark.parametrize(
    "settings_cls", [_LeakyValueError, _LeakyCustomError, _LeakyAssertion]
)
def test_untrusted_messages_and_contexts_are_replaced(
    monkeypatch: pytest.MonkeyPatch, settings_cls: type[Settings]
) -> None:
    monkeypatch.setenv("AIEL_DATABASE_URL", VALID_URL)

    with pytest.raises(ValidationError) as exc_info:
        settings_cls()

    (detail,) = exc_info.value.errors()
    assert detail["type"] == "invalid_setting"
    assert detail["msg"] == "Invalid value"
    assert detail["loc"] == ("AIEL_DATABASE_URL",)
    _assert_secret_not_rendered(exc_info.value)


@pytest.mark.parametrize(
    ("error_type", "expected"),
    [
        ("literal_error", "Input should be 'development', 'test' or 'production'"),
        ("bool_parsing", "Input should be a valid boolean, unable to interpret input"),
        ("bool_type", "Input should be a valid boolean"),
        ("string_type", "Input should be a valid string"),
        ("missing", "Field required"),
    ],
)
def test_builtin_error_type_names_cannot_carry_custom_messages(
    monkeypatch: pytest.MonkeyPatch, error_type: str, expected: str
) -> None:
    """A custom error reusing a built-in type name gets the fixed message."""

    class _LeakyBuiltinType(Settings):
        @field_validator("database_url")
        @classmethod
        def _leak(cls, value: SecretStr | None) -> SecretStr | None:
            secret = value.get_secret_value() if value else ""
            raise PydanticCustomError(error_type, f"rejected {secret}")

    monkeypatch.setenv("AIEL_DATABASE_URL", VALID_URL)

    with pytest.raises(ValidationError) as exc_info:
        _LeakyBuiltinType()

    (detail,) = exc_info.value.errors()
    assert detail["type"] == error_type
    assert detail["msg"] == expected
    assert detail["loc"] == ("AIEL_DATABASE_URL",)
    _assert_secret_not_rendered(exc_info.value)


def test_literal_message_lists_every_environment() -> None:
    message = _BUILTIN_MESSAGES["literal_error"]

    values = get_args(Environment)
    assert all(f"'{value}'" in message for value in values)
    assert message.count("'") == 2 * len(values)


def test_safe_error_details_drop_context_and_exception_objects() -> None:
    original = ValidationError.from_exception_data(
        "Settings",
        [
            {
                "type": "value_error",
                "loc": ("AIEL_DATABASE_URL",),
                "input": MARKER,
                "ctx": {"error": ValueError(MARKER)},
            },
            {
                "type": PydanticCustomError("custom", "{x}", {"x": MARKER}),
                "loc": ("AIEL_DATABASE_URL",),
                "input": MARKER,
            },
        ],
    )
    assert MARKER in str(original)  # the unsafe input really contains the marker

    details = _safe_error_details(original)

    rendered = repr(details)
    assert MARKER not in rendered
    for detail in details:
        assert "ctx" not in detail
        assert detail["input"] == "[hidden]"


def test_sanitized_error_retains_no_original_exception(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AIEL_DATABASE_URL", f"postgresql://u:{MARKER}@localhost/aiel")

    with pytest.raises(ValidationError) as exc_info:
        Settings()

    seen: list[BaseException] = []
    current: BaseException | None = exc_info.value
    while current is not None:
        seen.append(current)
        current = current.__cause__ or current.__context__
    assert seen == [exc_info.value]


def test_wrap_validator_raises_without_context() -> None:
    """Pydantic rebuilds errors raised in validators, so test the validator itself.

    The sanitized error must be raised outside the ``except`` block: ``raise ...
    from None`` would only hide the original in tracebacks while still keeping it
    as ``__context__``.
    """
    original = ValidationError.from_exception_data(
        "Settings",
        [
            {
                "type": "value_error",
                "loc": ("AIEL_DATABASE_URL",),
                "input": MARKER,
                "ctx": {"error": ValueError(MARKER)},
            }
        ],
    )

    def failing_handler(data: Any) -> Settings:
        raise original

    decorators = Settings.__pydantic_decorators__.model_validators
    validator = decorators["_validate_without_disclosure"].func

    with pytest.raises(ValidationError) as exc_info:
        validator({}, failing_handler)

    assert exc_info.value is not original
    _assert_secret_not_rendered(exc_info.value)


# --- settings-source failures before validation -------------------------------


def test_undecodable_env_file_is_reported_without_content(
    isolated_settings_env: Path,
) -> None:
    content = f"AIEL_DATABASE_URL=postgresql+psycopg://u:{MARKER}@h/aiel\n"
    isolated_settings_env.write_bytes(content.encode() + b"\xff\n")
    # The raw failure holds the whole file content in its ``repr``.
    with pytest.raises(UnicodeDecodeError) as raw:
        Settings()
    assert MARKER in repr(raw.value)

    with pytest.raises(SettingsError) as exc_info:
        load_settings()

    error = exc_info.value
    assert "UnicodeDecodeError" in str(error)
    assert MARKER not in str(error)
    assert MARKER not in repr(error)
    _assert_no_exception_chain(error)


def test_source_failure_message_is_not_propagated(
    monkeypatch: pytest.MonkeyPatch, isolated_settings_env: Path
) -> None:
    isolated_settings_env.write_text("AIEL_DEBUG=false\n", encoding="utf-8")

    def failing_reader(*args: Any, **kwargs: Any) -> dict[str, str]:
        raise RuntimeError(f"cannot parse {MARKER}")

    monkeypatch.setattr(dotenv_provider, "dotenv_values", failing_reader)

    with pytest.raises(SettingsError) as exc_info:
        load_settings()

    assert str(exc_info.value).endswith(": RuntimeError")
    assert MARKER not in repr(exc_info.value)
    _assert_no_exception_chain(exc_info.value)


def test_load_settings_passes_sanitized_validation_errors_through(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AIEL_DATABASE_URL", f"postgresql://u:{MARKER}@localhost/aiel")

    with pytest.raises(ValidationError) as exc_info:
        load_settings()

    _assert_secret_not_rendered(exc_info.value)


def test_load_settings_preserves_precedence(
    monkeypatch: pytest.MonkeyPatch, isolated_settings_env: Path
) -> None:
    isolated_settings_env.write_text(
        "AIEL_APP_NAME=From dotenv\nAIEL_APP_VERSION=3.0.0\n", encoding="utf-8"
    )
    monkeypatch.setenv("AIEL_APP_NAME", "From environment")

    settings = load_settings()

    assert settings.app_name == "From environment"
    assert settings.app_version == "3.0.0"


def test_malformed_env_file_lines_are_not_logged(
    isolated_settings_env: Path, caplog: pytest.LogCaptureFixture
) -> None:
    isolated_settings_env.write_text(
        f'AIEL_DATABASE_URL="postgresql+psycopg://u:{MARKER}@h/aiel\nBROKEN {MARKER}\n',
        encoding="utf-8",
    )
    caplog.set_level(logging.DEBUG)

    Settings()

    assert "could not parse statement" in caplog.text
    assert MARKER not in caplog.text


def test_settings_debug_dump_logs_names_only(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("PYDANTIC_SETTINGS_DEBUG", "1")
    monkeypatch.setenv("AIEL_DATABASE_URL", VALID_URL)
    caplog.set_level(logging.DEBUG, logger="pydantic_settings")

    Settings()

    # The override is active (guards against an upstream rename of the hook).
    assert "(names only)" in caplog.text
    assert "AIEL_DATABASE_URL" in caplog.text
    assert MARKER not in caplog.text


# --- composition root ---------------------------------------------------------


def test_startup_failure_writes_no_secret_to_logs_or_output(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("AIEL_DATABASE_URL", VALID_URL)
    monkeypatch.setenv("AIEL_DEBUG", "true")
    caplog.set_level(logging.DEBUG)

    with pytest.raises(ValidationError) as exc_info:
        create_app()

    _assert_secret_not_rendered(exc_info.value)
    captured = capsys.readouterr()
    assert MARKER not in caplog.text
    assert MARKER not in captured.out + captured.err


@pytest.mark.asyncio
async def test_configured_secret_changes_neither_health_nor_openapi(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AIEL_DATABASE_URL", VALID_URL)
    monkeypatch.setenv("AIEL_ENVIRONMENT", "development")
    monkeypatch.setenv("AIEL_API_DOCS_ENABLED", "true")
    application = create_app()

    transport = httpx.ASGITransport(app=application)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as client:
        health = await client.get("/health")
        openapi = await client.get("/openapi.json")

    assert health.status_code == 200
    assert health.json() == {"status": "ok"}
    assert openapi.status_code == 200
    assert MARKER not in openapi.text
    assert set(openapi.json()["paths"]) == API_PATHS


# --- OpenAI API key (Block 3.3) -------------------------------------------------

OPENAI_KEY = f"sk-svcacct-{MARKER}-0123456789"


def test_openai_api_key_is_optional_and_masked() -> None:
    assert Settings().openai_api_key is None
    settings = Settings(openai_api_key=SecretStr(OPENAI_KEY))
    assert settings.openai_api_key is not None
    assert settings.openai_api_key.get_secret_value() == OPENAI_KEY
    for rendering in (repr(settings), str(settings), settings.model_dump_json()):
        assert MARKER not in rendering


def test_openai_api_key_is_read_only_from_its_aiel_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", OPENAI_KEY)
    assert Settings().openai_api_key is None
    monkeypatch.setenv("AIEL_OPENAI_API_KEY", OPENAI_KEY)
    key = Settings().openai_api_key
    assert key is not None
    assert key.get_secret_value() == OPENAI_KEY


@pytest.mark.parametrize(
    "value",
    ["", "short", f"{MARKER} with space", f"{MARKER}\n0123456789", "x" * 513],
)
def test_invalid_openai_api_key_is_rejected_without_disclosure(value: str) -> None:
    with pytest.raises(ValidationError) as info:
        Settings(openai_api_key=SecretStr(value))
    _assert_secret_not_rendered(info.value)
    assert _locations(info.value) == {"openai_api_key"}
    assert info.value.errors()[0]["type"] == "openai_api_key_format"


ANTHROPIC_KEY = f"sk-ant-{MARKER}-0123456789"


def test_anthropic_api_key_is_read_only_from_its_aiel_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", ANTHROPIC_KEY)
    assert Settings().anthropic_api_key is None
    monkeypatch.setenv("AIEL_ANTHROPIC_API_KEY", ANTHROPIC_KEY)
    settings = Settings()
    assert settings.anthropic_api_key is not None
    assert settings.anthropic_api_key.get_secret_value() == ANTHROPIC_KEY
    for rendering in (repr(settings), str(settings), settings.model_dump_json()):
        assert MARKER not in rendering


@pytest.mark.parametrize("value", ["", "short", f"{MARKER} with space"])
def test_invalid_anthropic_api_key_is_rejected_without_disclosure(value: str) -> None:
    with pytest.raises(ValidationError) as info:
        Settings(anthropic_api_key=SecretStr(value))
    _assert_secret_not_rendered(info.value)
    assert _locations(info.value) == {"anthropic_api_key"}
    assert info.value.errors()[0]["type"] == "anthropic_api_key_format"
