"""Deterministic export of the API's OpenAPI document (Block 1.5, ADR-0004).

The document is generated from the real application, the result of
``create_app``, with its actual routes and Pydantic models; there is no
separately maintained schema. Generating it starts no server and does not run
the application's lifespan, so no database engine is created and no connection
or other external service is used.

The application is built from the validated production defaults of ``Settings``
only, never from the environment or ``apps/api/.env``, so the document's title
and version are the defaults. The production policy is unchanged: the served
documentation and ``/openapi.json`` endpoints stay disabled; the document is
produced in-process.

Determinism: for the same source code, the same locked dependencies (``uv.lock``)
and the same Python version, the output does not depend on the environment, the
``.env`` file, the hash seed or repeated runs. This was verified on macOS
(ARM64) with Python 3.13.18, FastAPI 0.165.0 and Pydantic 2.14.4. Other operating
systems and Python versions are not verified, and a dependency upgrade (FastAPI,
Pydantic) may change the generated document.

Rendering: JSON with object keys sorted, two-space indentation, UTF-8 and a
single trailing newline. Sorting applies to object keys only; arrays keep the
order in which FastAPI and Pydantic produce them and are not normalized.

Usage, from ``apps/api``:

    uv run --locked python -m app.openapi_export                  # to stdout
    uv run --locked python -m app.openapi_export --output <path>  # to a file

The parent directory of ``--output`` must exist; it is never created.
"""

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pydantic_settings import BaseSettings, PydanticBaseSettingsSource

from app.config import Settings
from app.main_api import create_app


class _ContractSettings(Settings):
    """``Settings`` that read only explicit values: the defaults, fully validated."""

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """No environment, no ``.env`` file, no secrets directory."""
        return (init_settings,)


def contract_settings() -> Settings:
    """Return the settings the contract is generated with (production defaults)."""
    return _ContractSettings()


def build_openapi_document() -> dict[str, Any]:
    """Generate the OpenAPI document of a new application instance."""
    return create_app(contract_settings()).openapi()


def render_openapi_document(document: dict[str, Any]) -> str:
    """Render the document as canonical JSON text.

    Object keys are sorted; array order is kept as generated, not normalized.
    """
    return json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def export_openapi() -> str:
    """Return the rendered OpenAPI document of the current code."""
    return render_openapi_document(build_openapi_document())


def main(argv: Sequence[str] | None = None) -> int:
    """Write the OpenAPI document to stdout or to ``--output``."""
    parser = argparse.ArgumentParser(
        prog="python -m app.openapi_export",
        description="Export the API's OpenAPI document as canonical JSON.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="file to write (its parent directory must exist); default: stdout",
    )
    arguments = parser.parse_args(argv)
    output: Path | None = arguments.output
    if output is not None and not output.parent.is_dir():
        parser.error(f"directory does not exist: {output.parent}")

    data = export_openapi().encode("utf-8")
    if output is None:
        sys.stdout.buffer.write(data)
        sys.stdout.buffer.flush()
    else:
        output.write_bytes(data)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
