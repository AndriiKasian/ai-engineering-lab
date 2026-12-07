"""Unit tests for the disposable-test-infrastructure guard (Task 1.3.5).

No Docker daemon is needed: the checks are pure, and inspection is exercised
with fake ``docker`` executables. All credentials are synthetic.
"""

import stat
from pathlib import Path

import pytest
from pydantic import SecretStr

from tests.support.disposable_postgres import (
    PROJECT_LABEL,
    SERVICE_LABEL,
    TEST_LABEL,
    ContainerFacts,
    UnsafeTestTargetError,
    inspect_container,
    problems,
    require_disposable,
)

MARKER = "Synthetic-Secret-7f3a9c"
PROJECT = "aiel-it-disposable"
# Inspection data of a port published on all interfaces; nothing binds here.
ALL_INTERFACES = "0.0.0.0"  # noqa: S104
URL = SecretStr(f"postgresql+psycopg://aiel:{MARKER}@127.0.0.1:50123/aiel")


def _facts(**changes: object) -> ContainerFacts:
    values: dict[str, object] = {
        "labels": {
            TEST_LABEL: "disposable",
            PROJECT_LABEL: PROJECT,
            SERVICE_LABEL: "postgres",
        },
        "running": True,
        "ports": {"5432/tcp": [{"HostIp": "127.0.0.1", "HostPort": "50123"}]},
        "database": "aiel",
    }
    values.update(changes)
    return ContainerFacts(**values)  # type: ignore[arg-type]


def _labels(**changes: str | None) -> dict[str, str]:
    labels = {
        TEST_LABEL: "disposable",
        PROJECT_LABEL: PROJECT,
        SERVICE_LABEL: "postgres",
    }
    for key, value in changes.items():
        name = {"test": TEST_LABEL, "project": PROJECT_LABEL, "service": SERVICE_LABEL}[
            key
        ]
        if value is None:
            labels.pop(name)
        else:
            labels[name] = value
    return labels


def test_matching_disposable_container_passes() -> None:
    assert problems(_facts(), PROJECT, URL) == []


@pytest.mark.parametrize(
    ("facts", "url", "expected"),
    [
        pytest.param(
            _facts(labels=_labels(test=None)), URL, "label", id="missing-test-label"
        ),
        pytest.param(
            _facts(labels=_labels(test="development")),
            URL,
            "label",
            id="wrong-test-label",
        ),
        pytest.param(
            _facts(labels=_labels(project="aiel-main")),
            URL,
            "Compose project",
            id="other-project",
        ),
        pytest.param(
            _facts(labels=_labels(project=None)),
            URL,
            "Compose project",
            id="no-project",
        ),
        pytest.param(
            _facts(labels=_labels(service="worker")),
            URL,
            "Compose service",
            id="other-service",
        ),
        pytest.param(_facts(running=False), URL, "not running", id="stopped"),
        pytest.param(
            _facts(ports={"5432/tcp": [{"HostIp": "127.0.0.1", "HostPort": "55432"}]}),
            URL,
            "port",
            id="other-port",
        ),
        pytest.param(
            _facts(
                ports={"5432/tcp": [{"HostIp": ALL_INTERFACES, "HostPort": "50123"}]}
            ),
            URL,
            "port",
            id="not-loopback-binding",
        ),
        pytest.param(_facts(ports={}), URL, "port", id="unpublished"),
        pytest.param(
            _facts(),
            SecretStr(f"postgresql+psycopg://aiel:{MARKER}@db.example:50123/aiel"),
            "loopback host",
            id="remote-url-host",
        ),
        pytest.param(_facts(database="other"), URL, "POSTGRES_DB", id="other-database"),
        pytest.param(_facts(database=""), URL, "POSTGRES_DB", id="unknown-database"),
    ],
)
def test_mismatched_targets_are_refused(
    facts: ContainerFacts, url: SecretStr, expected: str
) -> None:
    found = problems(facts, PROJECT, url)

    assert len(found) == 1
    assert expected in found[0]
    assert MARKER not in found[0]
    assert url.get_secret_value() not in found[0]


def _fake_docker(tmp_path: Path, script: str) -> str:
    path = tmp_path / "docker"
    path.write_text("#!/bin/sh\n" + script, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


def test_failed_inspection_is_refused(tmp_path: Path) -> None:
    docker = _fake_docker(tmp_path, f"echo 'Error: {MARKER}' >&2\nexit 1\n")

    with pytest.raises(UnsafeTestTargetError) as caught:
        inspect_container(docker, "aiel-it-disposable-postgres-1")

    assert str(caught.value) == "the test container could not be inspected"


def test_unreadable_inspection_is_refused(tmp_path: Path) -> None:
    docker = _fake_docker(tmp_path, f"echo '{MARKER}'\n")

    with pytest.raises(UnsafeTestTargetError) as caught:
        inspect_container(docker, "aiel-it-disposable-postgres-1")

    assert MARKER not in str(caught.value)
    assert caught.value.__cause__ is None


def test_inspection_requests_no_environment_except_the_database(
    tmp_path: Path,
) -> None:
    arguments = tmp_path / "arguments"
    docker = _fake_docker(
        tmp_path,
        f'printf "%s\\n" "$@" > "{arguments}"\n'
        'echo \'{"labels": {}, "running": true, "ports": {}, "database": "aiel"}\'\n',
    )

    facts = inspect_container(docker, "aiel-it-disposable-postgres-1")

    template = arguments.read_text(encoding="utf-8")
    assert facts.database == "aiel"
    assert "{{json .Config.Env}}" not in template
    assert '"POSTGRES_DB"' in template


def test_unlabelled_container_is_refused_before_anything_runs(tmp_path: Path) -> None:
    docker = _fake_docker(
        tmp_path,
        'echo \'{"labels": {"com.docker.compose.project": "aiel-it-disposable", '
        '"com.docker.compose.service": "postgres"}, "running": true, '
        '"ports": {"5432/tcp": [{"HostIp": "127.0.0.1", "HostPort": "50123"}]}, '
        '"database": "aiel"}\'\n',
    )

    with pytest.raises(UnsafeTestTargetError) as caught:
        require_disposable(docker, "aiel-it-disposable-postgres-1", PROJECT, URL)

    assert str(caught.value) == (
        "refusing to provision: label org.aiel.test-infrastructure=disposable "
        "is missing"
    )
