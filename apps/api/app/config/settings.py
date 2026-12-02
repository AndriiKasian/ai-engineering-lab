"""Application settings loaded and validated with pydantic-settings.

Sources, highest precedence first:

1. values passed explicitly in code (``Settings(debug=True)``);
2. environment variables (``AIEL_*``, exact names);
3. the ``apps/api/.env`` file, located relative to this package rather than the
   current working directory (a missing file is not an error);
4. the defaults below.

Invalid configuration raises ``pydantic.ValidationError`` on construction, so the
composition root fails fast before an application is built.
"""

import re
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, field_validator, model_validator
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

Environment = Literal["development", "test", "production"]

# apps/api/app/config/settings.py -> apps/api/.env
ENV_FILE_PATH = Path(__file__).resolve().parents[2] / ".env"

_VERSION_PATTERN = re.compile(
    r"[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?",
    re.ASCII,
)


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

    @field_validator("app_name")
    @classmethod
    def _app_name_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("AIEL_APP_NAME must not be empty or whitespace-only")
        return value

    @field_validator("app_version")
    @classmethod
    def _app_version_format(cls, value: str) -> str:
        if _VERSION_PATTERN.fullmatch(value) is None:
            raise ValueError(
                "AIEL_APP_VERSION must be MAJOR.MINOR.PATCH with an optional "
                "'-' pre-release or '+' build suffix of [0-9A-Za-z.-] characters"
            )
        return value

    @model_validator(mode="after")
    def _production_rules(self) -> Self:
        if self.environment == "production":
            if self.debug:
                raise ValueError(
                    "AIEL_DEBUG must be false when AIEL_ENVIRONMENT is production"
                )
            if self.api_docs_enabled:
                raise ValueError(
                    "AIEL_API_DOCS_ENABLED must be false when AIEL_ENVIRONMENT "
                    "is production"
                )
        return self
