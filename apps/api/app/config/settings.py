"""Application settings loaded and validated with pydantic-settings.

Sources, highest precedence first:

1. values passed explicitly in code (``Settings(debug=True)``);
2. environment variables (``AIEL_*``, exact names);
3. the ``apps/api/.env`` file, located relative to this package rather than the
   current working directory (a missing file is not an error);
4. the defaults below.

Invalid configuration raises ``pydantic.ValidationError`` on construction, so the
composition root fails fast before an application is built.

Secrets (``AIEL_DATABASE_URL``, ``AIEL_MIGRATION_DATABASE_URL``,
``AIEL_OPENAI_API_KEY`` and ``AIEL_ANTHROPIC_API_KEY``) are
``SecretStr`` values, masked in ``repr`` and serialization. ``SecretStr`` does not
protect diagnostics, so:

- validation errors are rebuilt from scratch (``_safe_error_details``): every input
  is replaced by a placeholder, no validation context or exception object is kept,
  and messages come only from fixed tables in this module (unknown error types get a
  generic message); the rebuilt error is raised outside the ``except`` block, so it
  carries neither a cause nor a context;
- failures while reading the settings sources, before validation (for example an
  undecodable ``.env`` file, whose exception holds the file content), are reported
  by ``load_settings`` with the exception type only;
- the opt-in ``PYDANTIC_SETTINGS_DEBUG`` source dump logs variable names only.

Rejected values of every setting are hidden, not only secrets. This does not protect
against inspection of traceback locals or process memory.
"""

import logging
import re
from pathlib import Path
from typing import Any, Literal, Self
from urllib.parse import urlsplit

from pydantic import (
    Field,
    ModelWrapValidatorHandler,
    SecretStr,
    ValidationError,
    ValidationInfo,
    field_validator,
    model_validator,
)
from pydantic_core import InitErrorDetails, PydanticCustomError
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    SettingsError,
)

Environment = Literal["development", "test", "production"]

# apps/api/app/config/settings.py -> apps/api/.env
ENV_FILE_PATH = Path(__file__).resolve().parents[2] / ".env"

_VERSION_PATTERN = re.compile(
    r"[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?",
    re.ASCII,
)

# SQLAlchemy dialect and driver for psycopg 3 (sync and asyncio); see ADR-0005.
DATABASE_URL_SCHEME = "postgresql+psycopg"

_HIDDEN_INPUT = "[hidden]"

_DATABASE_URL_SHAPE = (
    f"must be a {DATABASE_URL_SCHEME}://"
    "[user[:password]@]host[:port]/database URL without whitespace, "
    "control characters or a fragment"
)

# Error types raised by this module, with their only permitted messages.
_RULE_MESSAGES: dict[str, str] = {
    "app_name_blank": "AIEL_APP_NAME must not be empty or whitespace-only",
    "app_version_format": (
        "AIEL_APP_VERSION must be MAJOR.MINOR.PATCH with an optional "
        "'-' pre-release or '+' build suffix of [0-9A-Za-z.-] characters"
    ),
    "database_url_format": f"AIEL_DATABASE_URL {_DATABASE_URL_SHAPE}",
    "migration_database_url_format": (
        f"AIEL_MIGRATION_DATABASE_URL {_DATABASE_URL_SHAPE}"
    ),
    "worker_database_url_format": (f"AIEL_WORKER_DATABASE_URL {_DATABASE_URL_SHAPE}"),
    "worker_setting_range": (
        "AIEL_WORKER_CONCURRENCY must be an integer from 1 to 16 and "
        "AIEL_WORKER_POLL_INTERVAL_SECONDS, AIEL_WORKER_RECOVERY_INTERVAL_SECONDS "
        "and AIEL_WORKER_SHUTDOWN_TIMEOUT_SECONDS integers from 1 to 3600"
    ),
    "auth_issuer_format": (
        "AIEL_AUTH_ISSUER must be an https://host/ URL with a lowercase host, "
        "no port, user information, path, query or fragment, and a trailing slash"
    ),
    "auth_audience_format": (
        "AIEL_AUTH_AUDIENCE must be 1 to 255 printable characters without whitespace"
    ),
    "openai_api_key_format": (
        "AIEL_OPENAI_API_KEY must be 20 to 512 printable ASCII characters "
        "without whitespace"
    ),
    "anthropic_api_key_format": (
        "AIEL_ANTHROPIC_API_KEY must be 20 to 512 printable ASCII characters "
        "without whitespace"
    ),
    "auth_client_id_format": (
        "AIEL_AUTH_CLIENT_ID must be 1 to 128 characters from [A-Za-z0-9._-]"
    ),
    "demo_issuance_limit_range": (
        "AIEL_DEMO_ISSUANCE_LIMIT_PER_HOUR and AIEL_DEMO_ISSUANCE_LIMIT_PER_DAY "
        "must be integers from 1 to 100000"
    ),
    "llm_output_cap_range": (
        "AIEL_LLM_PRIVATE_MAX_OUTPUT_TOKENS and AIEL_LLM_DEMO_MAX_OUTPUT_TOKENS "
        "must be integers from 1 to 32768"
    ),
    "llm_input_cap_range": (
        "AIEL_LLM_PRIVATE_MAX_INPUT_BYTES and AIEL_LLM_DEMO_MAX_INPUT_BYTES "
        "must be integers from 1 to 1048576"
    ),
    "llm_timeout_range": (
        "AIEL_LLM_* timeouts and run deadlines must be integers from 1 to 600 seconds"
    ),
    "llm_budget_range": (
        "AIEL_LLM_BUDGET_* limits must be integers from 1 to 1000000000 micro-USD"
    ),
    "llm_run_quota_range": (
        "AIEL_LLM_*_RUNS_* quotas must be integers from 1 to 100000"
    ),
    "chat_conversation_quota_range": (
        "AIEL_CHAT_*_CONVERSATIONS_* quotas must be integers from 1 to 100000"
    ),
    "chat_message_limit_range": (
        "AIEL_CHAT_*_MESSAGE_MAX_BYTES must be integers from 1 to 65536"
    ),
    "chat_request_limit_range": (
        "AIEL_CHAT_MAX_REQUEST_BYTES must be an integer from 1024 to 1048576"
    ),
    "chat_active_runs_range": (
        "AIEL_CHAT_*_ACTIVE_RUNS_* limits must be integers from 1 to 10"
    ),
    "llm_timeout_order": (
        "LLM first-delta and idle timeouts must not exceed the run deadline of the "
        "same principal kind, and the connect timeout must be below both"
    ),
    "production_debug": (
        "AIEL_DEBUG must be false when AIEL_ENVIRONMENT is production"
    ),
    "production_api_docs": (
        "AIEL_API_DOCS_ENABLED must be false when AIEL_ENVIRONMENT is production"
    ),
}

# Fixed messages for the built-in Pydantic error types these settings can produce.
# The original message is never copied: a validator may raise a custom error that
# reuses a built-in type name with an arbitrary message. ``Environment`` is the only
# ``Literal`` setting, so ``literal_error`` lists its allowed values (kept in sync
# with ``Environment`` by a test).
_BUILTIN_MESSAGES: dict[str, str] = {
    "literal_error": "Input should be 'development', 'test' or 'production'",
    "bool_parsing": "Input should be a valid boolean, unable to interpret input",
    "bool_type": "Input should be a valid boolean",
    "string_type": "Input should be a valid string",
    "int_type": "Input should be a valid integer",
    "int_parsing": "Input should be a valid integer, unable to parse input",
    "int_from_float": "Input should be a valid integer",
    "missing": "Field required",
}

# Access-token configuration (ADR-0008): public values, but validated strictly
# because they decide which tokens the API trusts.
_AUTH_HOST_PATTERN = re.compile(
    r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+",
    re.ASCII,
)
_API_KEY_PATTERN = re.compile(r"[\x21-\x7e]{20,512}", re.ASCII)
_AUTH_CLIENT_ID_PATTERN = re.compile(r"[A-Za-z0-9._-]{1,128}", re.ASCII)
_AUTH_AUDIENCE_MAX_LENGTH = 255
_DEMO_ISSUANCE_LIMIT_MAX = 100_000
_LLM_OUTPUT_CAP_MAX = 32_768
_LLM_INPUT_CAP_MAX = 1_048_576
_LLM_TIMEOUT_MAX = 600
_LLM_BUDGET_MAX = 1_000_000_000
_LLM_RUN_QUOTA_MAX = 100_000

_UNKNOWN_ERROR_TYPE = "invalid_setting"
_UNKNOWN_ERROR_MESSAGE = "Invalid value"


def _rule_error(error_type: str) -> PydanticCustomError:
    return PydanticCustomError(error_type, _RULE_MESSAGES[error_type])


def _safe_error_details(error: ValidationError) -> list[InitErrorDetails]:
    """Build new error details that keep only type, location and a safe message."""
    details: list[InitErrorDetails] = []
    for detail in error.errors(include_url=False, include_context=False):
        error_type = detail["type"]
        if error_type in _RULE_MESSAGES:
            safe_type = _rule_error(error_type)
        elif error_type in _BUILTIN_MESSAGES:
            safe_type = PydanticCustomError(error_type, _BUILTIN_MESSAGES[error_type])
        else:
            # Includes ``value_error`` and ``assertion_error``: their messages come
            # from arbitrary exceptions and may quote the value.
            safe_type = PydanticCustomError(_UNKNOWN_ERROR_TYPE, _UNKNOWN_ERROR_MESSAGE)
        details.append(
            InitErrorDetails(type=safe_type, loc=detail["loc"], input=_HIDDEN_INPUT)
        )
    return details


def _sanitized_validation_error(
    title: str, details: list[InitErrorDetails]
) -> ValidationError:
    return ValidationError.from_exception_data(title, details, hide_input=True)


class Settings(BaseSettings):
    """Backend application settings (configuration contract of Block 1.2)."""

    model_config = SettingsConfigDict(
        env_file=ENV_FILE_PATH,
        env_file_encoding="utf-8",
        # Exact variable names only; anything outside the contract is ignored.
        case_sensitive=True,
        extra="ignore",
        # Allow explicit in-code values by field name (``Settings(debug=True)``).
        validate_by_name=True,
        validate_by_alias=True,
        frozen=True,
        # Defense in depth: also omit inputs from the standard error rendering.
        hide_input_in_errors=True,
    )

    app_name: str = Field(
        default="AI Engineering Lab API", validation_alias="AIEL_APP_NAME"
    )
    app_version: str = Field(default="0.1.0", validation_alias="AIEL_APP_VERSION")
    environment: Environment = Field(
        default="production", validation_alias="AIEL_ENVIRONMENT"
    )
    debug: bool = Field(default=False, validation_alias="AIEL_DEBUG")
    api_docs_enabled: bool = Field(
        default=False, validation_alias="AIEL_API_DOCS_ENABLED"
    )
    # Secret: may contain credentials. Optional here; a process that needs the
    # database requires it at its own composition root (ADR-0005).
    database_url: SecretStr | None = Field(
        default=None, validation_alias="AIEL_DATABASE_URL"
    )
    # Secret: credentials of the migration role. Optional here and never used by
    # the API; migration commands that connect to the database require it, without
    # falling back to ``database_url`` (ADR-0005).
    migration_database_url: SecretStr | None = Field(
        default=None, validation_alias="AIEL_MIGRATION_DATABASE_URL"
    )

    # Secret: credentials of the background-worker role (ADR-0010 D3). Optional
    # here and never used by the API; the worker process requires it at its own
    # composition root, without falling back to ``database_url``.
    worker_database_url: SecretStr | None = Field(
        default=None, validation_alias="AIEL_WORKER_DATABASE_URL"
    )
    # Worker runtime (Block 4.3). Positive integers; the initial values are one
    # job at a time, a 1 s queue poll, a 5 s recovery sweep and a 30 s bounded
    # wait for in-flight jobs at shutdown (unfinished jobs are recovered by lease
    # expiry). The 60 s lease and 10 s heartbeat are fixed by the ADR.
    worker_concurrency: int = Field(
        default=1, validation_alias="AIEL_WORKER_CONCURRENCY"
    )
    worker_poll_interval_seconds: int = Field(
        default=1, validation_alias="AIEL_WORKER_POLL_INTERVAL_SECONDS"
    )
    worker_recovery_interval_seconds: int = Field(
        default=5, validation_alias="AIEL_WORKER_RECOVERY_INTERVAL_SECONDS"
    )
    worker_shutdown_timeout_seconds: int = Field(
        default=30, validation_alias="AIEL_WORKER_SHUTDOWN_TIMEOUT_SECONDS"
    )

    # Access-token validation (ADR-0008). Public, non-secret values of the Auth0
    # development tenant, the API and the SPA. Optional here; the API server
    # requires all three at startup (``app.main_api``).
    auth_issuer: str | None = Field(default=None, validation_alias="AIEL_AUTH_ISSUER")
    auth_audience: str | None = Field(
        default=None, validation_alias="AIEL_AUTH_AUDIENCE"
    )
    auth_client_id: str | None = Field(
        default=None, validation_alias="AIEL_AUTH_CLIENT_ID"
    )

    # Secret: the OpenAI project service-account key (ADR-0009, Block 3.3).
    # Optional here; the composition root that builds the OpenAI adapter
    # requires it (Block 3.8). The SDK's own OPENAI_API_KEY is never read.
    openai_api_key: SecretStr | None = Field(
        default=None, validation_alias="AIEL_OPENAI_API_KEY"
    )
    # Secret: the Anthropic workspace API key (ADR-0009, Block 3.4). Optional
    # here, like the OpenAI key. ANTHROPIC_API_KEY and ANTHROPIC_AUTH_TOKEN are
    # never read.
    anthropic_api_key: SecretStr | None = Field(
        default=None, validation_alias="AIEL_ANTHROPIC_API_KEY"
    )

    # Shared limits on anonymous demo session issuance (Block 2.6). Global for
    # all callers: no client IP address or other caller value is involved.
    demo_issuance_limit_per_hour: int = Field(
        default=30, validation_alias="AIEL_DEMO_ISSUANCE_LIMIT_PER_HOUR"
    )
    demo_issuance_limit_per_day: int = Field(
        default=200, validation_alias="AIEL_DEMO_ISSUANCE_LIMIT_PER_DAY"
    )

    # LLM execution (Block 3.6; ADR-0009 D6, D8, D11). Development values from
    # ADR-0009; configurable, not production defaults. The registry's per-model
    # output caps and the provider maxima still apply; the smallest one wins.
    llm_private_max_output_tokens: int = Field(
        default=4_096, validation_alias="AIEL_LLM_PRIVATE_MAX_OUTPUT_TOKENS"
    )
    llm_demo_max_output_tokens: int = Field(
        default=512, validation_alias="AIEL_LLM_DEMO_MAX_OUTPUT_TOKENS"
    )
    llm_private_max_input_bytes: int = Field(
        default=65_536, validation_alias="AIEL_LLM_PRIVATE_MAX_INPUT_BYTES"
    )
    llm_demo_max_input_bytes: int = Field(
        default=8_192, validation_alias="AIEL_LLM_DEMO_MAX_INPUT_BYTES"
    )
    llm_connect_timeout_seconds: int = Field(
        default=5, validation_alias="AIEL_LLM_CONNECT_TIMEOUT_SECONDS"
    )
    llm_idle_timeout_seconds: int = Field(
        default=30, validation_alias="AIEL_LLM_IDLE_TIMEOUT_SECONDS"
    )
    llm_private_first_delta_seconds: int = Field(
        default=60, validation_alias="AIEL_LLM_PRIVATE_FIRST_DELTA_SECONDS"
    )
    llm_demo_first_delta_seconds: int = Field(
        default=30, validation_alias="AIEL_LLM_DEMO_FIRST_DELTA_SECONDS"
    )
    llm_private_run_deadline_seconds: int = Field(
        default=120, validation_alias="AIEL_LLM_PRIVATE_RUN_DEADLINE_SECONDS"
    )
    llm_demo_run_deadline_seconds: int = Field(
        default=60, validation_alias="AIEL_LLM_DEMO_RUN_DEADLINE_SECONDS"
    )
    llm_budget_project_global_micro_usd: int = Field(
        default=3_000_000, validation_alias="AIEL_LLM_BUDGET_PROJECT_GLOBAL_MICRO_USD"
    )
    llm_budget_private_user_micro_usd: int = Field(
        default=2_000_000, validation_alias="AIEL_LLM_BUDGET_PRIVATE_USER_MICRO_USD"
    )
    llm_budget_demo_global_micro_usd: int = Field(
        default=500_000, validation_alias="AIEL_LLM_BUDGET_DEMO_GLOBAL_MICRO_USD"
    )
    llm_budget_demo_session_micro_usd: int = Field(
        default=100_000, validation_alias="AIEL_LLM_BUDGET_DEMO_SESSION_MICRO_USD"
    )
    llm_private_runs_per_hour: int = Field(
        default=30, validation_alias="AIEL_LLM_PRIVATE_RUNS_PER_HOUR"
    )
    llm_private_runs_per_day: int = Field(
        default=200, validation_alias="AIEL_LLM_PRIVATE_RUNS_PER_DAY"
    )
    llm_demo_runs_per_10_minutes: int = Field(
        default=5, validation_alias="AIEL_LLM_DEMO_RUNS_PER_10_MINUTES"
    )
    llm_demo_runs_per_session: int = Field(
        default=10, validation_alias="AIEL_LLM_DEMO_RUNS_PER_SESSION"
    )
    llm_demo_runs_per_day: int = Field(
        default=100, validation_alias="AIEL_LLM_DEMO_RUNS_PER_DAY"
    )
    # Conversation creation limits (Block 3.8): creating a conversation costs no
    # provider call, but each one is a stored row, so creation is rate-limited
    # with the same Identity quota counters as runs.
    chat_private_conversations_per_hour: int = Field(
        default=30, validation_alias="AIEL_CHAT_PRIVATE_CONVERSATIONS_PER_HOUR"
    )
    chat_private_conversations_per_day: int = Field(
        default=200, validation_alias="AIEL_CHAT_PRIVATE_CONVERSATIONS_PER_DAY"
    )
    chat_demo_conversations_per_10_minutes: int = Field(
        default=3, validation_alias="AIEL_CHAT_DEMO_CONVERSATIONS_PER_10_MINUTES"
    )
    chat_demo_conversations_per_session: int = Field(
        default=5, validation_alias="AIEL_CHAT_DEMO_CONVERSATIONS_PER_SESSION"
    )
    chat_demo_conversations_per_day: int = Field(
        default=200, validation_alias="AIEL_CHAT_DEMO_CONVERSATIONS_PER_DAY"
    )
    # Run submission (Block 3.8, ADR-0009 D11): the user message in UTF-8 bytes,
    # the whole HTTP request body (bounded before JSON parsing) and the number of
    # active runs per owner.
    chat_private_message_max_bytes: int = Field(
        default=16_384, validation_alias="AIEL_CHAT_PRIVATE_MESSAGE_MAX_BYTES"
    )
    chat_demo_message_max_bytes: int = Field(
        default=2_048, validation_alias="AIEL_CHAT_DEMO_MESSAGE_MAX_BYTES"
    )
    chat_max_request_bytes: int = Field(
        default=131_072, validation_alias="AIEL_CHAT_MAX_REQUEST_BYTES"
    )
    chat_private_active_runs_per_user: int = Field(
        default=2, validation_alias="AIEL_CHAT_PRIVATE_ACTIVE_RUNS_PER_USER"
    )
    chat_demo_active_runs_per_session: int = Field(
        default=1, validation_alias="AIEL_CHAT_DEMO_ACTIVE_RUNS_PER_SESSION"
    )

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Explicit values, then environment, then ``.env``; no secrets directory."""
        return init_settings, env_settings, dotenv_settings

    @classmethod
    def _settings_log_debug(cls, states: dict[str, dict[str, Any]]) -> None:
        """Replace pydantic-settings' opt-in source dump with variable names only.

        ``PYDANTIC_SETTINGS_DEBUG`` would otherwise log every raw source value,
        secrets included. This overrides a private hook; a regression test checks
        that the debug output stays free of values after upgrades.
        """
        lines = [f"Resolving settings for {cls.__name__!r} (names only):"]
        lines.extend(f"  {name}: {sorted(state)}" for name, state in states.items())
        logging.getLogger("pydantic_settings").debug("\n".join(lines))

    @model_validator(mode="wrap")
    @classmethod
    def _validate_without_disclosure(
        cls, data: Any, handler: ModelWrapValidatorHandler[Self]
    ) -> Self:
        """Run all validation here so that every error is rebuilt without inputs.

        Cross-field rules are checked inside this validator rather than in an
        ``after`` model validator: when settings are constructed through
        ``Settings()``, Pydantic runs ``after`` model validators outside this
        wrapper, and their errors would carry every input, secrets included.
        """
        details: list[InitErrorDetails] | None = None
        try:
            settings = handler(data)
        except ValidationError as error:
            details = _safe_error_details(error)
        if details is not None:
            # Raised outside the ``except`` block, so the sanitized error has no
            # ``__context__`` referring to the original error and its inputs.
            raise _sanitized_validation_error(cls.__name__, details)
        violation = (
            settings._production_rule_violation() or settings._llm_rule_violation()
        )
        if violation is not None:
            raise _sanitized_validation_error(
                cls.__name__,
                [
                    InitErrorDetails(
                        type=_rule_error(violation), loc=(), input=_HIDDEN_INPUT
                    )
                ],
            )
        return settings

    @field_validator("app_name")
    @classmethod
    def _app_name_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise _rule_error("app_name_blank")
        return value

    @field_validator("app_version")
    @classmethod
    def _app_version_format(cls, value: str) -> str:
        if _VERSION_PATTERN.fullmatch(value) is None:
            raise _rule_error("app_version_format")
        return value

    @field_validator("database_url", "migration_database_url", "worker_database_url")
    @classmethod
    def _database_url_format(
        cls, value: SecretStr | None, info: ValidationInfo
    ) -> SecretStr | None:
        """Check the URL shape only; dialect compatibility is verified with the engine.

        Both database URLs follow the same rules; each has its own error type.

        Raw whitespace and control characters are rejected before parsing because
        ``urlsplit`` silently removes some of them. Parser exceptions, which may
        quote the value, are replaced by the fixed rule error.
        """
        if value is None:
            return None
        error_type = f"{info.field_name}_format"
        url = value.get_secret_value()
        if (
            not url.startswith(f"{DATABASE_URL_SCHEME}://")  # exact, lowercase
            or "#" in url
            or any(char.isspace() or not char.isprintable() for char in url)
        ):
            raise _rule_error(error_type)
        try:
            parts = urlsplit(url)
            port = parts.port
        except ValueError:
            parsed = False
        else:
            parsed = True
        if not parsed:
            raise _rule_error(error_type)
        database = parts.path.removeprefix("/")
        if not parts.hostname or not database or "/" in database or port == 0:
            raise _rule_error(error_type)
        return value

    @field_validator("worker_concurrency")
    @classmethod
    def _worker_concurrency_range(cls, value: int) -> int:
        if not 1 <= value <= 16:
            raise _rule_error("worker_setting_range")
        return value

    @field_validator(
        "worker_poll_interval_seconds",
        "worker_recovery_interval_seconds",
        "worker_shutdown_timeout_seconds",
    )
    @classmethod
    def _worker_interval_range(cls, value: int) -> int:
        if not 1 <= value <= 3600:
            raise _rule_error("worker_setting_range")
        return value

    @field_validator("auth_issuer")
    @classmethod
    def _auth_issuer_format(cls, value: str | None) -> str | None:
        """Accept only ``https://<host>/``: the exact issuer and key-set origin.

        The trusted key-set URL is derived from this value only, never from a
        token, so the shape is strict: lowercase DNS host name (not an IP
        address), no port, user information, path, query or fragment.
        """
        if value is None:
            return None
        prefix, suffix = "https://", "/"
        host = value.removeprefix(prefix).removesuffix(suffix)
        if (
            not value.startswith(prefix)
            or not value.endswith(suffix)
            or len(host) > 253
            or _AUTH_HOST_PATTERN.fullmatch(host) is None
            or host.rsplit(".", 1)[-1].isdigit()  # an IP address, not a host name
        ):
            raise _rule_error("auth_issuer_format")
        return value

    @field_validator("auth_audience")
    @classmethod
    def _auth_audience_format(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if (
            not value
            or len(value) > _AUTH_AUDIENCE_MAX_LENGTH
            or any(char.isspace() or not char.isprintable() for char in value)
        ):
            raise _rule_error("auth_audience_format")
        return value

    @field_validator("openai_api_key", "anthropic_api_key")
    @classmethod
    def _provider_api_key_format(
        cls, value: SecretStr | None, info: ValidationInfo
    ) -> SecretStr | None:
        """Shape only; each key has its own error type and fixed message."""
        if value is None:
            return None
        if _API_KEY_PATTERN.fullmatch(value.get_secret_value()) is None:
            raise _rule_error(f"{info.field_name}_format")
        return value

    @field_validator("auth_client_id")
    @classmethod
    def _auth_client_id_format(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if _AUTH_CLIENT_ID_PATTERN.fullmatch(value) is None:
            raise _rule_error("auth_client_id_format")
        return value

    @field_validator("demo_issuance_limit_per_hour", "demo_issuance_limit_per_day")
    @classmethod
    def _demo_issuance_limit_range(cls, value: int) -> int:
        if not 1 <= value <= _DEMO_ISSUANCE_LIMIT_MAX:
            raise _rule_error("demo_issuance_limit_range")
        return value

    @field_validator("llm_private_max_output_tokens", "llm_demo_max_output_tokens")
    @classmethod
    def _llm_output_cap_range(cls, value: int) -> int:
        if not 1 <= value <= _LLM_OUTPUT_CAP_MAX:
            raise _rule_error("llm_output_cap_range")
        return value

    @field_validator("llm_private_max_input_bytes", "llm_demo_max_input_bytes")
    @classmethod
    def _llm_input_cap_range(cls, value: int) -> int:
        if not 1 <= value <= _LLM_INPUT_CAP_MAX:
            raise _rule_error("llm_input_cap_range")
        return value

    @field_validator(
        "llm_connect_timeout_seconds",
        "llm_idle_timeout_seconds",
        "llm_private_first_delta_seconds",
        "llm_demo_first_delta_seconds",
        "llm_private_run_deadline_seconds",
        "llm_demo_run_deadline_seconds",
    )
    @classmethod
    def _llm_timeout_range(cls, value: int) -> int:
        if not 1 <= value <= _LLM_TIMEOUT_MAX:
            raise _rule_error("llm_timeout_range")
        return value

    @field_validator(
        "llm_budget_project_global_micro_usd",
        "llm_budget_private_user_micro_usd",
        "llm_budget_demo_global_micro_usd",
        "llm_budget_demo_session_micro_usd",
    )
    @classmethod
    def _llm_budget_range(cls, value: int) -> int:
        if not 1 <= value <= _LLM_BUDGET_MAX:
            raise _rule_error("llm_budget_range")
        return value

    @field_validator(
        "llm_private_runs_per_hour",
        "llm_private_runs_per_day",
        "llm_demo_runs_per_10_minutes",
        "llm_demo_runs_per_session",
        "llm_demo_runs_per_day",
    )
    @classmethod
    def _llm_run_quota_range(cls, value: int) -> int:
        if not 1 <= value <= _LLM_RUN_QUOTA_MAX:
            raise _rule_error("llm_run_quota_range")
        return value

    @field_validator(
        "chat_private_conversations_per_hour",
        "chat_private_conversations_per_day",
        "chat_demo_conversations_per_10_minutes",
        "chat_demo_conversations_per_session",
        "chat_demo_conversations_per_day",
    )
    @classmethod
    def _chat_conversation_quota_range(cls, value: int) -> int:
        if not 1 <= value <= _LLM_RUN_QUOTA_MAX:
            raise _rule_error("chat_conversation_quota_range")
        return value

    @field_validator("chat_private_message_max_bytes", "chat_demo_message_max_bytes")
    @classmethod
    def _chat_message_limit_range(cls, value: int) -> int:
        if not 1 <= value <= 65_536:
            raise _rule_error("chat_message_limit_range")
        return value

    @field_validator("chat_max_request_bytes")
    @classmethod
    def _chat_request_limit_range(cls, value: int) -> int:
        if not 1_024 <= value <= 1_048_576:
            raise _rule_error("chat_request_limit_range")
        return value

    @field_validator(
        "chat_private_active_runs_per_user", "chat_demo_active_runs_per_session"
    )
    @classmethod
    def _chat_active_runs_range(cls, value: int) -> int:
        if not 1 <= value <= 10:
            raise _rule_error("chat_active_runs_range")
        return value

    def _llm_rule_violation(self) -> str | None:
        """Cross-field LLM timeout rules (fixed error type, no values)."""
        for first_delta, deadline in (
            (
                self.llm_private_first_delta_seconds,
                self.llm_private_run_deadline_seconds,
            ),
            (self.llm_demo_first_delta_seconds, self.llm_demo_run_deadline_seconds),
        ):
            if (
                first_delta > deadline
                or self.llm_idle_timeout_seconds > deadline
                or self.llm_connect_timeout_seconds >= min(first_delta, deadline)
            ):
                return "llm_timeout_order"
        return None

    def _production_rule_violation(self) -> str | None:
        """Return the error type of the first violated production rule, if any."""
        if self.environment == "production":
            if self.debug:
                return "production_debug"
            if self.api_docs_enabled:
                return "production_api_docs"
        return None


def load_settings() -> Settings:
    """Load settings for a process composition root, with safe diagnostics.

    Validation errors are already sanitized by ``Settings``. Any other failure
    happens while the sources are read (for example an unreadable or undecodable
    ``.env`` file) and its exception may hold raw configuration content, so it is
    replaced by a ``SettingsError`` naming only the exception type, raised outside
    the ``except`` block without a cause or context.
    """
    failure: str | None = None
    try:
        return Settings()
    except ValidationError:
        raise
    except Exception as error:
        failure = type(error).__name__
    raise SettingsError(
        "Could not read the settings sources (environment and "
        f"{ENV_FILE_PATH.name} file): {failure}"
    )
