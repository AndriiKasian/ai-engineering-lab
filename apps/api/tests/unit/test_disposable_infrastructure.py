"""The test-only database role stays in disposable test infrastructure (Task 1.6.2).

Static checks of the repository's Compose and initialization files; no Docker.
The development stack (``infra/compose.yaml``) mounts ``infra/postgres/initdb``,
which must never create ``aiel_test_admin``. Disposable test projects add
``infra/compose.test.yaml``, which mounts ``infra/postgres/test-initdb`` instead:
links to every regular script plus the test-only role.
"""

from pathlib import Path

INFRA = Path(__file__).resolve().parents[4] / "infra"
INITDB = INFRA / "postgres" / "initdb"
TEST_INITDB = INFRA / "postgres" / "test-initdb"
TEST_ROLE_SCRIPT = "90-provision-test-admin.sql"
TEST_ROLE = "aiel_test_admin"


def test_development_stack_never_creates_the_test_role() -> None:
    compose = (INFRA / "compose.yaml").read_text(encoding="utf-8")

    assert "test-initdb" not in compose
    assert TEST_ROLE not in compose
    for script in INITDB.iterdir():
        assert TEST_ROLE not in script.read_text(encoding="utf-8"), script.name


def test_test_override_replaces_the_initialization_directory() -> None:
    override = (INFRA / "compose.test.yaml").read_text(encoding="utf-8")

    assert "./postgres/test-initdb:/docker-entrypoint-initdb.d:ro" in override
    assert "./postgres/initdb:/initdb:ro" in override
    assert "org.aiel.test-infrastructure: disposable" in override


def test_test_initdb_links_every_regular_script_and_adds_only_the_test_role() -> None:
    regular = sorted(path.name for path in INITDB.iterdir())
    entries = sorted(path.name for path in TEST_INITDB.iterdir())

    assert entries == sorted([*regular, TEST_ROLE_SCRIPT])
    for name in regular:
        link = TEST_INITDB / name
        assert link.is_symlink(), name
        # Relative, so that it resolves both here and in the container, where
        # infra/postgres/initdb is mounted at /initdb.
        assert str(link.readlink()) == f"../initdb/{name}"
        assert link.resolve() == (INITDB / name).resolve()
    assert not (TEST_INITDB / TEST_ROLE_SCRIPT).is_symlink()


def test_test_role_script_grants_no_administrative_attribute() -> None:
    script = (TEST_INITDB / TEST_ROLE_SCRIPT).read_text(encoding="utf-8")
    statements = "\n".join(
        line for line in script.splitlines() if not line.lstrip().startswith("--")
    )

    assert "NOSUPERUSER CREATEDB NOCREATEROLE" in statements
    assert "NOREPLICATION NOBYPASSRLS" in statements
    assert "GRANT CONNECT, CREATE ON DATABASE" in statements
    assert "pg_signal_backend" not in statements
    assert " SUPERUSER" not in statements.replace("NOSUPERUSER", "")
