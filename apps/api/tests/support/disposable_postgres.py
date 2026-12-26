"""Guard: the integration suite runs only against disposable test infrastructure.

Two layers, both fail closed:

1. ``require_disposable_targets`` (Task 1.6.2) runs once per session, before the
   integration suite opens any database connection (``tests/integration/conftest.py``).
   It requires the complete configuration (``REQUIRED_VARIABLES``) and checks every
   configured URL: driver, the expected role per URL, a loopback host, and the same
   host, port and database for all three. Then it applies the container checks below
   to each URL.
2. ``require_disposable`` runs again before every re-run of the provisioning script.

The container checks prove that the target is the disposable test database the
suite is configured for:

- the test-only label ``org.aiel.test-infrastructure=disposable``, set only by
  ``infra/compose.test.yaml`` (never by the development stack);
- Compose project ``AIEL_TEST_COMPOSE_PROJECT`` and service ``postgres``;
- running, with container port 5432 published on a loopback address at the port of
  the test URL, whose host must be a loopback address too;
- ``POSTGRES_DB`` equal to the database of the test URL.

Inspection reads only labels, state, port bindings and the single ``POSTGRES_DB``
entry of the container environment, so no password is read. Messages name the
failed check, never a URL or credential. Every failure stops the test before
anything runs in the container (fail closed).
"""

import json
import re
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from ipaddress import ip_address
from typing import Final

from pydantic import SecretStr
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError

TEST_LABEL: Final = "org.aiel.test-infrastructure"
TEST_LABEL_VALUE: Final = "disposable"
PROJECT_LABEL: Final = "com.docker.compose.project"
SERVICE_LABEL: Final = "com.docker.compose.service"
SERVICE: Final = "postgres"
CONTAINER_PORT: Final = "5432/tcp"

# The three database roles the suite connects as. aiel_test_admin exists only in
# disposable test projects (infra/postgres/test-initdb); no superuser URL is used.
ADMIN_ROLE: Final = "aiel_test_admin"
APP_ROLE: Final = "aiel_app"
MIGRATOR_ROLE: Final = "aiel_migrator"
WORKER_ROLE: Final = "aiel_worker"
DRIVER: Final = "postgresql+psycopg"

ADMIN_URL_VARIABLE: Final = "AIEL_TEST_ADMIN_DATABASE_URL"
APP_URL_VARIABLE: Final = "AIEL_TEST_APP_DATABASE_URL"
MIGRATION_URL_VARIABLE: Final = "AIEL_TEST_MIGRATION_DATABASE_URL"
# Block 4.3: the background-worker role. Optional for the guard (the suites that
# need it say so); when it is set, it is checked like the other URLs.
WORKER_URL_VARIABLE: Final = "AIEL_TEST_WORKER_DATABASE_URL"
CONTAINER_VARIABLE: Final = "AIEL_TEST_POSTGRES_CONTAINER"
PROJECT_VARIABLE: Final = "AIEL_TEST_COMPOSE_PROJECT"
REQUIRED_VARIABLES: Final = (
    ADMIN_URL_VARIABLE,
    APP_URL_VARIABLE,
    MIGRATION_URL_VARIABLE,
    CONTAINER_VARIABLE,
    PROJECT_VARIABLE,
)
# Compose container names of the form <project>-postgres-<n>.
CONTAINER_NAME: Final = re.compile(r"[a-z0-9][a-z0-9_-]*-postgres-[0-9]+")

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
        found.append("the test URL does not use a loopback host")
    bindings = facts.ports.get(CONTAINER_PORT)
    published = {
        str(binding.get("HostPort"))
        for binding in (bindings if isinstance(bindings, list) else [])
        if isinstance(binding, dict) and _is_loopback(binding.get("HostIp"))
    }
    if url.port is None or str(url.port) not in published:
        found.append(
            "the port of the test URL is not this container's "
            "loopback-published PostgreSQL port"
        )
    if not facts.database or facts.database != url.database:
        found.append("POSTGRES_DB does not match the database of the test URL")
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


@dataclass(frozen=True, slots=True)
class IntegrationTargets:
    """The configured integration targets; URLs stay secret."""

    admin_url: SecretStr
    app_url: SecretStr
    migrator_url: SecretStr
    container: str
    project: str
    worker_url: SecretStr | None = None

    def urls(self) -> dict[str, SecretStr]:
        """Each configured URL by its variable name."""
        urls = {
            ADMIN_URL_VARIABLE: self.admin_url,
            APP_URL_VARIABLE: self.app_url,
            MIGRATION_URL_VARIABLE: self.migrator_url,
        }
        if self.worker_url is not None:
            urls[WORKER_URL_VARIABLE] = self.worker_url
        return urls


def targets_from_environment(
    environment: Mapping[str, str | None],
) -> IntegrationTargets:
    """Read the complete configuration; names (never values) of missing entries."""
    missing = [name for name in REQUIRED_VARIABLES if not environment.get(name)]
    if missing:
        raise UnsafeTestTargetError(
            "the integration suite needs a disposable test PostgreSQL; not set: "
            + ", ".join(missing)
            + " (use scripts/api-integration-tests.sh)"
        )
    return IntegrationTargets(
        admin_url=SecretStr(str(environment[ADMIN_URL_VARIABLE])),
        app_url=SecretStr(str(environment[APP_URL_VARIABLE])),
        migrator_url=SecretStr(str(environment[MIGRATION_URL_VARIABLE])),
        container=str(environment[CONTAINER_VARIABLE]),
        project=str(environment[PROJECT_VARIABLE]),
        worker_url=(
            SecretStr(str(environment[WORKER_URL_VARIABLE]))
            if environment.get(WORKER_URL_VARIABLE)
            else None
        ),
    )


_EXPECTED_ROLE: Final = {
    ADMIN_URL_VARIABLE: ADMIN_ROLE,
    APP_URL_VARIABLE: APP_ROLE,
    MIGRATION_URL_VARIABLE: MIGRATOR_ROLE,
    WORKER_URL_VARIABLE: WORKER_ROLE,
}


def configuration_problems(targets: IntegrationTargets) -> list[str]:
    """Checks that need neither Docker nor a database; empty means consistent."""
    found: list[str] = []
    if not CONTAINER_NAME.fullmatch(targets.container) or not (
        targets.container.startswith(f"{targets.project}-postgres-")
    ):
        found.append(f"{CONTAINER_VARIABLE} is not <{PROJECT_VARIABLE}>-postgres-<n>")
    parsed: dict[str, URL] = {}
    for name, secret in targets.urls().items():
        try:
            url = make_url(secret.get_secret_value())
        except ArgumentError:
            found.append(f"{name} is not a database URL")
            continue
        parsed[name] = url
        if url.drivername != DRIVER:
            found.append(f"{name} does not use {DRIVER}")
        if url.username != _EXPECTED_ROLE[name]:
            found.append(f"{name} does not connect as {_EXPECTED_ROLE[name]}")
        if not _is_loopback(url.host):
            found.append(f"{name} does not use a loopback host")
        if url.port is None or not url.database:
            found.append(f"{name} must name the port and the database")
    if len(parsed) == len(targets.urls()):
        endpoints = {(url.host, url.port, url.database) for url in parsed.values()}
        if len(endpoints) != 1:
            found.append("the test URLs must name the same host, port and database")
    return found


def require_disposable_targets(docker: str, targets: IntegrationTargets) -> None:
    """Raise ``UnsafeTestTargetError`` unless the whole configuration is safe.

    Runs before any database connection: configuration checks first, then the
    container checks for every configured URL against one inspection.
    """
    found = configuration_problems(targets)
    if not found:
        facts = inspect_container(docker, targets.container)
        for name, url in targets.urls().items():
            found.extend(
                f"{name}: {problem}"
                for problem in problems(facts, targets.project, url)
            )
    if found:
        raise UnsafeTestTargetError(
            "refusing to run the integration suite: " + "; ".join(found)
        )
