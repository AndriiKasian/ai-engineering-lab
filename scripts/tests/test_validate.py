"""Tests for scripts/validate.py. Commands are faked; nothing real is executed.

The only subprocess calls run validate.py in modes that execute no check
(--help, --list, --plan, usage errors). Executing tests inject a fake runner,
so the tooling profile never recurses into itself.

    python3 -B scripts/tests/test_validate.py
"""

import importlib.util
import io
import os
import re
import shlex
import subprocess
import sys
import unittest
from pathlib import Path
from types import ModuleType
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "validate.py"
CI = REPO / ".github" / "workflows" / "ci.yml"


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("validate", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["validate"] = module
    spec.loader.exec_module(module)
    return module


V = load()

# Check steps of .github/workflows/ci.yml before validate.py (base c2e3289):
# (job, step name, working directory, command, check ids replacing it).
# Environment preparation (uv sync, pnpm install, Playwright and Gitleaks
# installation, tool versions) is not a check and stays in CI.
ORIGINAL = [
    ("backend", "uv lock --check", "apps/api", "uv lock --check", ["backend.lock"]),
    (
        "backend",
        "Ruff check",
        "apps/api",
        "uv run --locked ruff check",
        ["backend.ruff"],
    ),
    (
        "backend",
        "Ruff format check",
        "apps/api",
        "uv run --locked ruff format --check",
        ["backend.format"],
    ),
    ("backend", "mypy", "apps/api", "uv run --locked mypy", ["backend.mypy"]),
    (
        "backend",
        "pytest (unit; no database)",
        "apps/api",
        "uv run --locked pytest",
        ["backend.pytest"],
    ),
    (
        "backend",
        "Import Linter",
        "apps/api",
        "uv run --locked lint-imports --no-cache",
        ["backend.import-linter"],
    ),
    (
        "frontend",
        "ESLint (including architecture rules)",
        "apps/web",
        "corepack pnpm run lint",
        ["frontend.eslint"],
    ),
    (
        "frontend",
        "Prettier check",
        "apps/web",
        "corepack pnpm run format:check",
        ["frontend.prettier"],
    ),
    (
        "frontend",
        "TypeScript typecheck",
        "apps/web",
        "corepack pnpm run typecheck",
        ["frontend.typecheck"],
    ),
    ("frontend", "Vitest", "apps/web", "corepack pnpm run test", ["frontend.vitest"]),
    (
        "frontend",
        "Production build",
        "apps/web",
        "corepack pnpm run build",
        ["frontend.build"],
    ),
    (
        "frontend",
        "Contract drift check (never regenerates or commits)",
        ".",
        "corepack pnpm run contract:check",
        ["contract.drift"],
    ),
    (
        "frontend",
        "Contract package typecheck",
        ".",
        "corepack pnpm --filter @aiel/api-contract --fail-if-no-match run typecheck",
        ["contract.typecheck"],
    ),
    (
        "integration",
        "Integration suite (scripts/api-integration-tests.sh)",
        ".",
        "scripts/api-integration-tests.sh",
        ["integration.suite"],
    ),
    (
        "integration",
        "Failure-path control (failing run still cleans up)",
        ".",
        "scripts/api-integration-tests.sh -q -k no_such_test_selected",
        ["integration.failure-path", "integration.no-leftovers"],
    ),
    (
        "integration",
        "No disposable test container remains",
        ".",
        "docker ps -aq --filter label=org.aiel.test-infrastructure=disposable",
        ["integration.no-leftovers"],
    ),
    (
        "e2e",
        "Playwright tests (smoke and browser-to-API; test-owned servers)",
        "apps/web",
        "corepack pnpm run test:e2e",
        ["e2e.playwright"],
    ),
    (
        "security",
        "Secret scan (history and current files)",
        ".",
        "scripts/secret-scan.sh",
        ["security.secrets"],
    ),
    (
        "security",
        "Python dependency audit",
        ".",
        "scripts/python-dependency-audit.sh",
        ["security.python-audit"],
    ),
    (
        "security",
        "JavaScript dependency audit",
        ".",
        "scripts/javascript-dependency-audit.sh",
        ["security.javascript-audit"],
    ),
]
# Approved additions (OPT-05): documentation and engineering tool tests.
ADDED = {
    ("backend", "Documentation check (scripts/check-docs.py)"): ["docs.check-docs"],
    ("backend", "Engineering tooling tests"): [
        "tooling.context-state",
        "tooling.check-docs",
        "tooling.check-scope",
        "tooling.session-recovery",
        "tooling.commit-reviewed",
        "tooling.create-task",
        "tooling.run-task",
        "tooling.validate",
    ],
}
PROFILES = {
    "docs": ["docs.check-docs"],
    "tooling": [
        "tooling.context-state",
        "tooling.check-docs",
        "tooling.check-scope",
        "tooling.session-recovery",
        "tooling.commit-reviewed",
        "tooling.create-task",
        "tooling.run-task",
        "tooling.validate",
    ],
    "backend": [
        "backend.lock",
        "backend.ruff",
        "backend.format",
        "backend.mypy",
        "backend.pytest",
        "backend.import-linter",
    ],
    "frontend": [
        "frontend.eslint",
        "frontend.prettier",
        "frontend.typecheck",
        "frontend.vitest",
        "frontend.build",
    ],
    "contract": ["contract.drift", "contract.typecheck"],
    "integration": [
        "integration.suite",
        "integration.failure-path",
        "integration.no-leftovers",
    ],
    "e2e": ["e2e.playwright"],
    "security": [
        "security.secrets",
        "security.python-audit",
        "security.javascript-audit",
    ],
}


def ci_steps() -> dict[tuple[str, str], list[str]]:
    """(job, step name) -> check ids the current ci.yml step runs."""
    steps: dict[tuple[str, str], list[str]] = {}
    job = name = None
    for line in CI.read_text().splitlines():
        if match := re.match(r"^  ([a-z0-9-]+):$", line):
            job, name = match.group(1), None
        elif match := re.match(r"^      - name: (.*)$", line):
            name = match.group(1)
            steps[(job or "", name)] = []
        elif re.match(r"^      - ", line):
            name = None
        elif name and "scripts/validate.py" in line:
            run = line.split("scripts/validate.py", 1)[1]
            ids = re.findall(r"--check (\S+)", run)
            profile = re.search(r"--stream (?!--)(\w+)", run)
            steps[(job or "", name)] += ids or (
                PROFILES[profile.group(1)] if profile else []
            )
    return steps


class Fake:
    """Fake environment: records calls, returns scripted results."""

    def __init__(self, results: dict[str, tuple[int, str]] | None = None) -> None:
        self.results = results or {}
        self.calls: list[str] = []
        self.out = io.StringIO()

    def env(self, which: bool = True, exists: bool = True) -> object:
        return V.Environment(
            which=lambda tool: f"/bin/{tool}" if which else None,
            exists=lambda path: exists,
            run=self.run,
            out=self.out,
        )

    def run(self, check: object, stream: bool) -> tuple[int, str]:
        self.calls.append(check.id)  # type: ignore[attr-defined]
        result = self.results.get(check.id, (0, ""))  # type: ignore[attr-defined]
        if isinstance(result, Exception):
            raise result
        return result


@mock.patch.dict(os.environ, {V.GUARD: ""})
class ValidateTest(unittest.TestCase):
    def main(self, fake: Fake, *argv: str, **env: bool) -> int:
        return int(V.main(list(argv), fake.env(**env)))

    # --- registry ---------------------------------------------------------------

    def test_profile_membership_is_exact(self) -> None:
        for profile, ids in PROFILES.items():
            self.assertEqual([c.id for c in V.select(profile, [])], ids, profile)
        full = [c.id for c in V.select("full", [])]
        self.assertEqual(full, [i for ids in PROFILES.values() for i in ids])
        self.assertEqual(len(full), len(set(full)))

    def test_full_covers_the_original_ci_checks_once(self) -> None:
        for job, name, cwd, command, ids in ORIGINAL:
            first = V.BY_ID[ids[0]]
            self.assertEqual(shlex.join(first.argv), command, name)
            self.assertEqual(first.cwd, cwd, name)
        expected = {i for *_, ids in ORIGINAL for i in ids} | {
            i for ids in ADDED.values() for i in ids
        }
        self.assertEqual(expected, {c.id for c in V.select("full", [])})

    def test_ci_runs_the_same_definitions_in_the_original_jobs(self) -> None:
        steps = ci_steps()
        for job, name, _, _, ids in ORIGINAL:
            self.assertEqual(steps.get((job, name)), ids, (job, name))
        for key, ids in ADDED.items():
            self.assertEqual(steps.get(key), ids, key)
        text = CI.read_text()
        for job in ("backend", "frontend", "integration", "e2e", "security"):
            self.assertIn(f"\n  {job}:\n", text)
        for kept in (
            "uv sync --locked",
            "corepack pnpm install --frozen-lockfile",
            "playwright install --with-deps chromium",
            "sha256sum --check --strict",
            "if: always()",
            "if: ${{ !cancelled() }}",
            "permissions:\n  contents: read",
        ):
            self.assertIn(kept, text)

    def test_python_checks_use_this_interpreter_and_fixed_argv(self) -> None:
        for check in V.CHECKS:
            self.assertIsInstance(check.argv, tuple)
            self.assertTrue(all(isinstance(a, str) and a for a in check.argv))
            if check.profile in ("docs", "tooling"):
                self.assertEqual(check.argv[:2], (sys.executable, "-B"))
                self.assertTrue((REPO / check.argv[2]).is_file(), check.id)
            self.assertTrue((REPO / check.cwd).is_dir(), check.id)

    # --- tooling coverage (OPT-09) -----------------------------------------------

    REQUIRED_SUITES = (
        "scripts/tests/test_context_state.py",
        "scripts/tests/test_check_docs.py",
        "scripts/tests/test_check_scope.py",
        "scripts/tests/test_validate.py",
        "scripts/tests/test_session_recovery.py",
        "scripts/tests/test_commit_reviewed.py",
        "scripts/tests/test_create_task.py",
        "scripts/tests/test_run_task.py",
    )

    def test_regression_every_tooling_suite_is_registered_exactly_once(self) -> None:
        registered = [c.argv[2] for c in V.CHECKS if c.profile == "tooling"]
        self.assertEqual(sorted(registered), sorted(self.REQUIRED_SUITES))
        # A suite added to scripts/tests/ without a registry entry fails here.
        on_disk = sorted(
            p.relative_to(REPO).as_posix()
            for p in (REPO / "scripts" / "tests").glob("test_*.py")
        )
        self.assertEqual(on_disk, sorted(registered))
        commands = [(c.cwd, c.argv) for c in V.CHECKS]
        self.assertEqual(len(commands), len(set(commands)), "duplicate command")
        full = [c.argv[2] for c in V.select("full", []) if c.profile == "tooling"]
        self.assertEqual(sorted(full), sorted(self.REQUIRED_SUITES))

    def test_regression_a_failing_new_suite_fails_the_profile_and_ci_step(self) -> None:
        for suite in (
            "tooling.session-recovery",
            "tooling.commit-reviewed",
            "tooling.create-task",
        ):
            fake = Fake({suite: (1, "boom\n")})
            self.assertEqual(self.main(fake, "tooling"), 1, suite)
            out = fake.out.getvalue()
            self.assertIn(f"FAIL {suite}", out)
            self.assertIn("NOT RUN tooling.validate (stopped after a failure)", out)
            self.assertNotIn("validate: PASS", out)
        steps = ci_steps()
        self.assertEqual(
            steps[("backend", "Engineering tooling tests")], PROFILES["tooling"]
        )

    # --- execution --------------------------------------------------------------

    def test_all_pass_reports_each_check_and_skips(self) -> None:
        fake = Fake({"tooling.context-state": (0, "Ran 17 tests\n\nOK (skipped=1)\n")})
        self.assertEqual(self.main(fake, "tooling"), 0)
        self.assertEqual(fake.calls, PROFILES["tooling"])
        out = fake.out.getvalue()
        self.assertIn("PASS tooling.context-state", out)
        self.assertIn("1 skipped", out)
        self.assertIn("validate: PASS (pass 8, fail 0, error 0, not run 0)", out)

    def test_failure_stops_lists_unrun_checks_and_never_passes(self) -> None:
        fake = Fake({"backend.ruff": (1, "ruff: error at x.py:1\n")})
        self.assertEqual(self.main(fake, "backend"), 1)
        self.assertEqual(fake.calls, ["backend.lock", "backend.ruff"])
        out = fake.out.getvalue()
        self.assertIn("ruff: error at x.py:1", out)
        self.assertIn("FAIL backend.ruff (exit 1", out)
        self.assertIn("NOT RUN backend.mypy (stopped after a failure)", out)
        self.assertIn("validate: FAIL (pass 1, fail 1, error 0, not run 4)", out)
        self.assertNotIn("validate: PASS", out)

    def test_keep_going_runs_everything_and_still_fails(self) -> None:
        fake = Fake({"backend.ruff": (1, "")})
        self.assertEqual(self.main(fake, "--keep-going", "backend"), 1)
        self.assertEqual(fake.calls, PROFILES["backend"])

    def test_command_that_cannot_start(self) -> None:
        fake = Fake({"docs.check-docs": FileNotFoundError(2, "No such file")})  # type: ignore[dict-item]
        self.assertEqual(self.main(fake, "docs"), 4)
        self.assertIn("ERROR docs.check-docs: could not start", fake.out.getvalue())

    def test_missing_prerequisites_run_nothing(self) -> None:
        for kwargs in ({"which": False}, {"exists": False}):
            fake = Fake()
            self.assertEqual(self.main(fake, "frontend", **kwargs), 3)
            self.assertEqual(fake.calls, [])
            out = fake.out.getvalue()
            self.assertIn("MISSING frontend.eslint", out)
            self.assertIn("NOT RUN frontend.build", out)

    def test_expected_failure_and_empty_output_controls(self) -> None:
        good = (
            "368 deselected in 1.4s\napi-integration-tests: removed aiel-it-x (...)\n"
        )
        cases = [
            ({"integration.failure-path": (0, good)}, 1, "exit 0, expected 5"),
            (
                {
                    "integration.failure-path": (5, good),
                    "integration.no-leftovers": (0, "c1\n"),
                },
                1,
                "printed output",
            ),
            (
                {
                    "integration.failure-path": (5, good),
                    "integration.no-leftovers": (0, ""),
                },
                0,
                "validate: PASS",
            ),
        ]
        for results, code, text in cases:
            fake = Fake(results)
            args = [
                "--check",
                "integration.failure-path",
                "--check",
                "integration.no-leftovers",
            ]
            self.assertEqual(self.main(fake, *args), code)
            self.assertIn(text, fake.out.getvalue())

    def test_regression_failure_control_requires_the_no_tests_outcome(self) -> None:
        good = (
            "368 deselected in 1.4s\napi-integration-tests: removed aiel-it-x (...)\n"
        )
        wrong = [
            (1, good),  # a test failed: an unrelated failure
            (2, good),  # environment could not be prepared or cleaned up
            (127, good),  # command not found inside the runner
            (130, good),  # interrupted
            (143, good),  # terminated
            (-15, good),  # killed by a signal before the runner could report
            (5, "api-integration-tests: removed aiel-it-x\n"),  # no pytest summary
            (5, "368 deselected in 1.4s\n"),  # cleanup not confirmed
        ]
        for result in wrong:
            fake = Fake({"integration.failure-path": result})
            self.assertEqual(
                self.main(fake, "--check", "integration.failure-path"), 1, result
            )
            self.assertIn("FAIL integration.failure-path", fake.out.getvalue())
        fake = Fake({"integration.failure-path": (5, good)})
        self.assertEqual(self.main(fake, "--check", "integration.failure-path"), 0)
        self.assertTrue(V.BY_ID["integration.failure-path"].captures)
        self.assertTrue(V.BY_ID["integration.no-leftovers"].captures)

    def test_regression_security_needs_only_what_its_ci_job_provides(self) -> None:
        # The security job checks out, installs Gitleaks, sets up uv (uv sync
        # --locked in apps/api) and Node. It never installs node_modules.
        job = CI.read_text().split("\n  security:\n", 1)[1]
        self.assertNotIn("pnpm install", job)
        self.assertIn("uv sync --locked", job)
        provided_tools = {"bash", "git", "gitleaks", "python3", "uv", "corepack"}
        provided_paths = {V.ROOT / "apps/api/.venv"}
        fake = Fake()
        env = V.Environment(
            which=lambda tool: tool if tool in provided_tools else None,
            exists=lambda path: path in provided_paths,
            run=fake.run,
            out=fake.out,
        )
        self.assertEqual(V.missing(V.select("security", []), env), [])
        self.assertEqual(V.main(["security"], env), 0)
        self.assertEqual(fake.calls, PROFILES["security"])
        needs = {c.id: (c.tools, c.paths) for c in V.select("security", [])}
        self.assertEqual(
            needs,
            {
                "security.secrets": (("bash", "git", "gitleaks", "python3"), ()),
                "security.python-audit": (("bash", "uv"), ("apps/api/.venv",)),
                "security.javascript-audit": (("bash", "corepack", "python3"), ()),
            },
        )

    def test_usage_errors(self) -> None:
        for argv in (
            ["nope"],
            [],
            ["--check", "x.y"],
            ["docs", "--check", "docs.check-docs"],
            ["--check", "docs.check-docs", "--check", "docs.check-docs"],
        ):
            fake = Fake()
            self.assertEqual(self.main(fake, *argv), 2, argv)
            self.assertEqual(fake.calls, [])

    def test_plan_is_read_only(self) -> None:
        fake = Fake()
        self.assertEqual(self.main(fake, "--plan", "full", which=False), 0)
        self.assertEqual(fake.calls, [])
        out = fake.out.getvalue()
        self.assertIn(
            "backend.pytest: (apps/api) uv run --locked pytest | needs uv", out
        )
        self.assertIn("(missing prerequisite)", out)
        self.assertIn(f"plan: {len(V.CHECKS)} checks; nothing was run", out)

    def test_recursive_run_is_refused(self) -> None:
        fake = Fake()
        with mock.patch.dict(os.environ, {V.GUARD: "1"}):
            self.assertEqual(self.main(fake, "tooling"), 2)
            self.assertEqual(self.main(fake, "--plan", "tooling"), 0)
        self.assertEqual(fake.calls, [])

    # --- the real CLI, non-executing modes only ---------------------------------

    def test_cli_help_list_plan_and_errors(self) -> None:
        def cli(*args: str) -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                [sys.executable, "-B", str(SCRIPT), *args],
                capture_output=True,
                text=True,
                check=False,
            )

        self.assertEqual(cli("--help").returncode, 0)
        listing = cli("--list")
        self.assertIn("full: docs.check-docs tooling.context-state", listing.stdout)
        self.assertIn("nothing was run", cli("--plan", "docs").stdout)
        self.assertEqual(cli("unknown").returncode, 2)
        self.assertEqual(cli().returncode, 2)


if __name__ == "__main__":
    unittest.main(verbosity=1)
