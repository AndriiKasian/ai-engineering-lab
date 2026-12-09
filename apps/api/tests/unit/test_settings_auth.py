"""Authentication settings (ADR-0008): ``AIEL_AUTH_ISSUER``, ``AIEL_AUTH_AUDIENCE``
and ``AIEL_AUTH_CLIENT_ID``.

They are public values, but they decide which tokens the API trusts, so their
shape is strict, and rejected values are hidden like every other setting.
"""

import pytest
from pydantic import ValidationError

from app.config import Settings
from tests.support.identity import (
    AUTH_ENVIRONMENT,
    SYNTHETIC_AUDIENCE,
    SYNTHETIC_CLIENT_ID,
    SYNTHETIC_ISSUER,
)

MARKER = "Synthetic-Marker-4b7e"


def test_authentication_settings_are_optional_until_the_server_starts() -> None:
    settings = Settings()

    assert settings.auth_issuer is None
    assert settings.auth_audience is None
    assert settings.auth_client_id is None


def test_authentication_settings_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name, value in AUTH_ENVIRONMENT.items():
        monkeypatch.setenv(name, value)

    settings = Settings()

    assert settings.auth_issuer == SYNTHETIC_ISSUER
    assert settings.auth_audience == SYNTHETIC_AUDIENCE
    assert settings.auth_client_id == SYNTHETIC_CLIENT_ID


@pytest.mark.parametrize(
    "issuer",
    [
        "https://dev-abc123.eu.auth0.com/",
        "https://tenant.us.auth0.com/",
        "https://login.ai-engineering-lab.example/",
    ],
)
def test_valid_issuers(issuer: str) -> None:
    assert Settings(auth_issuer=issuer).auth_issuer == issuer


@pytest.mark.parametrize(
    "issuer",
    [
        "",
        f"http://{MARKER.lower()}.auth0.com/",
        f"https://{MARKER.lower()}.auth0.com",
        f"https://{MARKER}.auth0.com/",
        f"https://{MARKER.lower()}.auth0.com:443/",
        f"https://user@{MARKER.lower()}.auth0.com/",
        f"https://{MARKER.lower()}.auth0.com/path/",
        f"https://{MARKER.lower()}.auth0.com/?q=1",
        f"https://{MARKER.lower()}.auth0.com/#f",
        f"https://{MARKER.lower()}.auth0.com//",
        "https://localhost/",
        "https://127.0.0.1/",
        f"https://-{MARKER.lower()}.auth0.com/",
        f"https://{MARKER.lower()}..auth0.com/",
        f" https://{MARKER.lower()}.auth0.com/",
        f"https://{MARKER.lower()}.auth0.com/\n",
        f"HTTPS://{MARKER.lower()}.auth0.com/",
    ],
)
def test_invalid_issuers_are_rejected_without_their_value(issuer: str) -> None:
    with pytest.raises(ValidationError) as raised:
        Settings(auth_issuer=issuer)

    errors = raised.value.errors()
    assert [error["loc"] for error in errors] == [("auth_issuer",)]
    assert errors[0]["type"] == "auth_issuer_format"
    assert MARKER not in str(raised.value)
    assert MARKER.lower() not in str(raised.value)


@pytest.mark.parametrize(
    "audience",
    [SYNTHETIC_AUDIENCE, "https://i.ai-engineering-lab.example", "urn:aiel:api"],
)
def test_valid_audiences(audience: str) -> None:
    assert Settings(auth_audience=audience).auth_audience == audience


@pytest.mark.parametrize(
    "audience",
    ["", f"https://{MARKER} api", f"{MARKER}\t", f"{MARKER}\x00", "a" * 256],
)
def test_invalid_audiences_are_rejected_without_their_value(audience: str) -> None:
    with pytest.raises(ValidationError) as raised:
        Settings(auth_audience=audience)

    assert raised.value.errors()[0]["type"] == "auth_audience_format"
    assert MARKER not in str(raised.value)


@pytest.mark.parametrize(
    "client_id",
    ["", f"{MARKER} x", f"{MARKER}/x", f"{MARKER}:x", "c" * 129, f"{MARKER}é"],
)
def test_invalid_client_ids_are_rejected_without_their_value(client_id: str) -> None:
    with pytest.raises(ValidationError) as raised:
        Settings(auth_client_id=client_id)

    assert raised.value.errors()[0]["type"] == "auth_client_id_format"
    assert MARKER not in str(raised.value)


def test_valid_client_id() -> None:
    assert Settings(auth_client_id=SYNTHETIC_CLIENT_ID).auth_client_id == (
        SYNTHETIC_CLIENT_ID
    )
