"""Guard: only provision a container that is marked disposable test infrastructure.

The repeated-provisioning integration tests run the real provisioning script in a
PostgreSQL container. Before that, the target must prove that it is the disposable
test database the suite is configured for:

- the test-only label ``org.aiel.test-infrastructure=disposable``, set only by
  ``infra/compose.test.yaml`` (never by the development stack);
- Compose project ``AIEL_TEST_COMPOSE_PROJECT`` and service ``postgres``;
- running, with container port 5432 published on a loopback address at the port of
  ``AIEL_TEST_DATABASE_URL``, whose host must be a loopback address too;
- ``POSTGRES_DB`` equal to the database of ``AIEL_TEST_DATABASE_URL``.

Inspection reads only labels, state, port bindings and the single ``POSTGRES_DB``
entry of the container environment, so no password is read. Messages name the
failed check, never a URL or credential. Every failure stops the test before
anything runs in the container (fail closed).
"""

import json
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from ipaddress import ip_address
from typing import Final

from pydantic import SecretStr
from sqlalchemy.engine import make_url

TEST_LABEL: Final = "org.aiel.test-infrastructure"
TEST_LABEL_VALUE: Final = "disposable"
PROJECT_LABEL: Final = "com.docker.compose.project"
SERVICE_LABEL: Final = "com.docker.compose.service"
SERVICE: Final = "postgres"
CONTAINER_PORT: Final = "5432/tcp"

# Labels, running state, port bindings and only the POSTGRES_DB environment entry.
_INSPECT_FORMAT: Final = (
    '{"labels": {{json .Config.Labels}}, "running": {{json .State.Running}}, '
    '"ports": {{json .NetworkSettings.Ports}}, "database": '
    '"{{range .Config.Env}}{{if eq (index (split . "=") 0) "POSTGRES_DB"}}'
    '{{index (split . "=") 1}}{{end}}{{end}}"}'
)


class UnsafeTestTargetError(Exception):
    """The container is not the configured disposable test infrastructure."""


@dataclass(frozen=True, slots=True)
class ContainerFacts:
    labels: Mapping[str, str]
    running: bool
    ports: Mapping[str, object]
    database: str


def inspect_container(docker: str, container: str) -> ContainerFacts:
    """Read the facts the guard needs; never the container's credentials."""
    # Fixed argv without a shell; the container name is validated by the caller.
    result = subprocess.run(  # noqa: S603
        [
            docker,
            "inspect",
            "--type",
            "container",
            "--format",
            _INSPECT_FORMAT,
            container,
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        timeout=30,
        check=False,
    )
    if result.returncode != 0:
        raise UnsafeTestTargetError("the test container could not be inspected")
    try:
        data = json.loads(result.stdout)
    except ValueError:
        raise UnsafeTestTargetError(
            "the test container inspection was not understood"
        ) from None
    return ContainerFacts(
        labels=data.get("labels") or {},
        running=data.get("running") is True,
        ports=data.get("ports") or {},
        database=str(data.get("database") or ""),
    )


def _is_loopback(host: str | None) -> bool:
    if host == "localhost":
        return True
    try:
        return host is not None and ip_address(host).is_loopback
    except ValueError:
        return False


def problems(
    facts: ContainerFacts, expected_project: str, database_url: SecretStr
) -> list[str]:
    """Return the failed checks; an empty list means the target is safe."""
    found: list[str] = []
    if facts.labels.get(TEST_LABEL) != TEST_LABEL_VALUE:
        found.append(f"label {TEST_LABEL}={TEST_LABEL_VALUE} is missing")
    if facts.labels.get(PROJECT_LABEL) != expected_project:
        found.append("Compose project does not match AIEL_TEST_COMPOSE_PROJECT")
    if facts.labels.get(SERVICE_LABEL) != SERVICE:
        found.append(f"Compose service is not {SERVICE}")
    if not facts.running:
        found.append("container is not running")

    url = make_url(database_url.get_secret_value())
    if not _is_loopback(url.host):
        found.append("AIEL_TEST_DATABASE_URL does not use a loopback host")
    bindings = facts.ports.get(CONTAINER_PORT)
    published = {
        str(binding.get("HostPort"))
        for binding in (bindings if isinstance(bindings, list) else [])
        if isinstance(binding, dict) and _is_loopback(binding.get("HostIp"))
    }
    if url.port is None or str(url.port) not in published:
        found.append(
            "the port of AIEL_TEST_DATABASE_URL is not this container's "
            "loopback-published PostgreSQL port"
        )
    if not facts.database or facts.database != url.database:
        found.append(
            "POSTGRES_DB does not match the database of AIEL_TEST_DATABASE_URL"
        )
    return found


def require_disposable(
    docker: str, container: str, expected_project: str, database_url: SecretStr
) -> None:
    """Raise ``UnsafeTestTargetError`` unless every check passes."""
    found = problems(
        inspect_container(docker, container), expected_project, database_url
    )
    if found:
        raise UnsafeTestTargetError("refusing to provision: " + "; ".join(found))
