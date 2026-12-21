"""Unified validation entry point for local runs and CI (docs/AI_ENGINEERING_WORKFLOW.md §4).

    python3 -B scripts/validate.py PROFILE            run a profile
    python3 -B scripts/validate.py --check ID ...     run named checks
    python3 -B scripts/validate.py --plan PROFILE     show what would run; runs nothing
    python3 -B scripts/validate.py --list             list profiles and checks

Profiles: docs, tooling, backend, frontend, contract, integration, e2e,
security and full (every check once, in this order). Each check is one fixed
command of the repository (the same commands CI ran before this entry point),
with its working directory and prerequisites. Environment preparation stays
outside: `uv sync --locked`, `corepack pnpm install --frozen-lockfile`,
Playwright browsers, Gitleaks installation and Docker are never installed or
started here.

All prerequisites of the selection are checked before anything runs; if one is
missing, nothing runs. Checks run in order and the run stops at the first
failure (--keep-going runs the rest); every check not run is listed. By default
output is captured: a passing check prints one line (with skipped tests when
the tool reports them), a failing check prints its full output. --stream passes
output through unchanged (used by CI for its result annotations); skips are
then not summarised.

Exit status: 0 all selected checks passed, 1 a check failed, 2 usage error
(unknown profile or check, empty selection, recursive run), 3 missing
prerequisite (nothing run), 4 a command could not be started.
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TextIO

ROOT = Path(__file__).resolve().parent.parent
PY = sys.executable
PASSED, FAILED, USAGE, MISSING, NOT_STARTED = 0, 1, 2, 3, 4
GUARD = "AIEL_VALIDATE_ACTIVE"
NODE = ("node_modules", "apps/web/node_modules")
_SKIPS = re.compile(r"skipped=(\d+)|(\d+) skipped")


@dataclass(frozen=True)
class Check:
    id: str
    cwd: str
    argv: tuple[str, ...]
    tools: tuple[str, ...] = ()
    paths: tuple[str, ...] = ()
    expect_exit: int = 0  # the exact exit status that passes
    expect_output: tuple[str, ...] = ()  # regexes (multiline) that must all match
    expect_empty: bool = False  # passes only if the command prints nothing

    @property
    def captures(self) -> bool:
        """Checks that judge output always capture it, also with --stream."""
        return self.expect_empty or bool(self.expect_output)

    @property
    def profile(self) -> str:
        return self.id.split(".", 1)[0]


def _uv(*args: str) -> tuple[str, ...]:
    return ("uv", "run", "--locked", *args)


_LEFTOVERS = (
    "docker",
    "ps",
    "-aq",
    "--filter",
    "label=org.aiel.test-infrastructure=disposable",
)

CHECKS: tuple[Check, ...] = (
    Check("docs.check-docs", ".", (PY, "-B", "scripts/check-docs.py"), ("git",)),
    Check(
        "tooling.context-state", ".", (PY, "-B", "scripts/tests/test_context_state.py")
    ),
    Check(
        "tooling.check-docs",
        ".",
        (PY, "-B", "scripts/tests/test_check_docs.py"),
        ("git",),
    ),
    Check(
        "tooling.check-scope",
        ".",
        (PY, "-B", "scripts/tests/test_check_scope.py"),
        ("git",),
    ),
    Check(
        "tooling.session-recovery",
        ".",
        (PY, "-B", "scripts/tests/test_session_recovery.py"),
        ("git",),
    ),
    Check(
        "tooling.commit-reviewed",
        ".",
        (PY, "-B", "scripts/tests/test_commit_reviewed.py"),
        ("git",),
    ),
    Check(
        "tooling.create-task",
        ".",
        (PY, "-B", "scripts/tests/test_create_task.py"),
        ("git",),
    ),
    Check(
        "tooling.run-task",
        ".",
        (PY, "-B", "scripts/tests/test_run_task.py"),
        ("git",),
    ),
    Check("tooling.validate", ".", (PY, "-B", "scripts/tests/test_validate.py")),
    Check("backend.lock", "apps/api", ("uv", "lock", "--check"), ("uv",)),
    Check("backend.ruff", "apps/api", _uv("ruff", "check"), ("uv",)),
    Check("backend.format", "apps/api", _uv("ruff", "format", "--check"), ("uv",)),
    Check("backend.mypy", "apps/api", _uv("mypy"), ("uv",)),
    Check("backend.pytest", "apps/api", _uv("pytest"), ("uv",)),
    Check(
        "backend.import-linter", "apps/api", _uv("lint-imports", "--no-cache"), ("uv",)
    ),
    Check(
        "frontend.eslint",
        "apps/web",
        ("corepack", "pnpm", "run", "lint"),
        ("corepack",),
        NODE,
    ),
    Check(
        "frontend.prettier",
        "apps/web",
        ("corepack", "pnpm", "run", "format:check"),
        ("corepack",),
        NODE,
    ),
    Check(
        "frontend.typecheck",
        "apps/web",
        ("corepack", "pnpm", "run", "typecheck"),
        ("corepack",),
        NODE,
    ),
    Check(
        "frontend.vitest",
        "apps/web",
        ("corepack", "pnpm", "run", "test"),
        ("corepack",),
        NODE,
    ),
    Check(
        "frontend.build",
        "apps/web",
        ("corepack", "pnpm", "run", "build"),
        ("corepack",),
        NODE,
    ),
    Check(
        "contract.drift",
        ".",
        ("corepack", "pnpm", "run", "contract:check"),
        ("corepack", "uv"),
        NODE,
    ),
    Check(
        "contract.typecheck",
        ".",
        (
            "corepack",
            "pnpm",
            "--filter",
            "@aiel/api-contract",
            "--fail-if-no-match",
            "run",
            "typecheck",
        ),
        ("corepack",),
        NODE,
    ),
    Check(
        "integration.suite",
        ".",
        ("scripts/api-integration-tests.sh",),
        ("bash", "docker", "uv"),
    ),
    Check(
        "integration.failure-path",
        ".",
        ("scripts/api-integration-tests.sh", "-q", "-k", "no_such_test_selected"),
        ("bash", "docker", "uv"),
        # pytest exits 5 when nothing is selected; the runner passes that status
        # through and turns cleanup failures into 2 (signals: 130, 143).
        expect_exit=5,
        expect_output=(r"^.*\b\d+ deselected\b", r"^api-integration-tests: removed "),
    ),
    Check("integration.no-leftovers", ".", _LEFTOVERS, ("docker",), expect_empty=True),
    Check(
        "e2e.playwright",
        "apps/web",
        ("corepack", "pnpm", "run", "test:e2e"),
        ("corepack", "uv"),
        NODE,
    ),
    Check(
        "security.secrets",
        ".",
        ("scripts/secret-scan.sh",),
        ("bash", "git", "gitleaks", "python3"),
    ),
    Check(
        "security.python-audit",
        ".",
        ("scripts/python-dependency-audit.sh",),
        ("bash", "uv"),
        ("apps/api/.venv",),  # pip-audit runs from the synced env (--no-sync)
    ),
    Check(
        "security.javascript-audit",
        ".",
        ("scripts/javascript-dependency-audit.sh",),
        ("bash", "corepack", "python3"),  # audits the lock file; no install needed
    ),
)
PROFILES = (
    "docs",
    "tooling",
    "backend",
    "frontend",
    "contract",
    "integration",
    "e2e",
    "security",
)
BY_ID = {check.id: check for check in CHECKS}


def select(profile: str | None, ids: Sequence[str]) -> list[Check]:
    if profile and ids:
        raise ValueError("give a profile or --check, not both")
    if profile == "full":
        return list(CHECKS)
    if profile:
        if profile not in PROFILES:
            raise ValueError(f"unknown profile: {profile}")
        return [c for c in CHECKS if c.profile == profile]
    unknown = [i for i in ids if i not in BY_ID]
    if unknown:
        raise ValueError(f"unknown check: {unknown[0]}")
    if len(set(ids)) != len(ids):
        raise ValueError("a check is named twice")
    chosen = [BY_ID[i] for i in ids]
    if not chosen:
        raise ValueError("nothing selected: give a profile or --check")
    return chosen


@dataclass
class Environment:
    """Side-effecting operations, injectable for tests."""

    which: Callable[[str], str | None] = shutil.which
    exists: Callable[[Path], bool] = Path.exists
    run: Callable[[Check, bool], tuple[int, str]] = field(
        default=lambda c, s: _run(c, s)
    )
    out: TextIO = sys.stdout


def _run(check: Check, stream: bool) -> tuple[int, str]:
    env = {**os.environ, GUARD: "1"}
    if stream and not check.captures:
        sys.stdout.flush()
        return subprocess.run(
            check.argv, cwd=ROOT / check.cwd, env=env, check=False
        ).returncode, ""
    done = subprocess.run(
        check.argv,
        cwd=ROOT / check.cwd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        check=False,
    )
    if stream and done.stdout:
        print(done.stdout, end="", flush=True)
    return done.returncode, done.stdout


def missing(checks: Sequence[Check], env: Environment) -> list[str]:
    problems: list[str] = []
    for check in checks:
        for tool in check.tools:
            if env.which(tool) is None:
                problems.append(f"{check.id}: {tool} not found")
        for path in check.paths:
            if not env.exists(ROOT / path):
                problems.append(
                    f"{check.id}: {path} missing (prepare the environment first)"
                )
    return problems


def plan(checks: Sequence[Check], env: Environment) -> None:
    gaps = set(missing(checks, env))
    for check in checks:
        argv = " ".join(Path(a).name if a == PY else a for a in check.argv)
        needs = ", ".join((*check.tools, *check.paths)) or "—"
        flag = (
            " (missing prerequisite)"
            if any(g.startswith(f"{check.id}:") for g in gaps)
            else ""
        )
        mode = f" [must exit {check.expect_exit}]" if check.expect_exit else ""
        mode += " [must print nothing]" if check.expect_empty else ""
        mode += " [checks output]" if check.expect_output else ""
        print(
            f"{check.id}{mode}: ({check.cwd}) {argv} | needs {needs}{flag}",
            file=env.out,
        )
    print(f"plan: {len(checks)} checks; nothing was run", file=env.out)


def passed(check: Check, code: int, output: str) -> bool:
    """Exact exit status, plus the output conditions of the check."""
    return (
        code == check.expect_exit
        and (not check.expect_empty or not output.strip())
        and all(re.search(p, output, re.MULTILINE) for p in check.expect_output)
    )


def execute(
    checks: Sequence[Check], env: Environment, *, stream: bool, keep_going: bool
) -> int:
    gaps = missing(checks, env)
    if gaps:
        for gap in gaps:
            print(f"MISSING {gap}", file=env.out)
        for check in checks:
            print(f"NOT RUN {check.id}", file=env.out)
        print(
            f"validate: NOT RUN ({len(checks)} checks; missing prerequisites)",
            file=env.out,
        )
        return MISSING
    results: dict[str, str] = {}
    status = PASSED
    for check in checks:
        if status != PASSED and not keep_going:
            break
        started = time.monotonic()
        try:
            code, output = env.run(check, stream)
        except OSError as error:
            print(f"ERROR {check.id}: could not start ({error.strerror})", file=env.out)
            results[check.id] = "ERROR"
            status = NOT_STARTED
            continue
        took = f"{time.monotonic() - started:.1f}s"
        if passed(check, code, output):
            skipped = sum(int(a or b) for a, b in _SKIPS.findall(output))
            note = f", {skipped} skipped" if skipped else ""
            print(f"PASS {check.id} ({took}{note})", file=env.out)
            results[check.id] = "PASS"
        else:
            if output:
                print(output.rstrip(), file=env.out)
            reason = f"exit {code}, expected {check.expect_exit}"
            if code == check.expect_exit:
                reason = (
                    "printed output"
                    if check.expect_empty
                    else "expected output missing"
                )
            print(f"FAIL {check.id} ({reason}, {took})", file=env.out)
            results[check.id] = "FAIL"
            status = status if status == NOT_STARTED else FAILED
    unrun = [c.id for c in checks if c.id not in results]
    for check_id in unrun:
        print(f"NOT RUN {check_id} (stopped after a failure)", file=env.out)
    counts = {k: list(results.values()).count(k) for k in ("PASS", "FAIL", "ERROR")}
    verdict = "PASS" if status == PASSED else "FAIL"
    print(
        f"validate: {verdict} (pass {counts['PASS']}, fail {counts['FAIL']}, "
        f"error {counts['ERROR']}, not run {len(unrun)})",
        file=env.out,
    )
    return status


def main(argv: Sequence[str], env: Environment | None = None) -> int:
    env = env or Environment()
    parser = argparse.ArgumentParser(
        prog="validate.py", description="Run the project's checks by profile or name."
    )
    parser.add_argument(
        "profile", nargs="?", help=f"one of: {', '.join((*PROFILES, 'full'))}"
    )
    parser.add_argument(
        "--check", action="append", default=[], metavar="ID", help="a check id"
    )
    parser.add_argument(
        "--plan", action="store_true", help="show the selection; run nothing"
    )
    parser.add_argument("--list", action="store_true", help="list profiles and checks")
    parser.add_argument(
        "--stream", action="store_true", help="pass output through (CI)"
    )
    parser.add_argument("--keep-going", action="store_true", help="run all checks")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exit_:
        return PASSED if exit_.code == 0 else USAGE
    if args.list:
        for profile in (*PROFILES, "full"):
            chosen = select(profile, [])
            print(f"{profile}: {' '.join(c.id for c in chosen)}", file=env.out)
        return PASSED
    try:
        checks = select(args.profile, args.check)
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return USAGE
    if args.plan:
        plan(checks, env)
        return PASSED
    if os.environ.get(GUARD):
        print(
            "error: validate.py is already running (recursive run refused)",
            file=sys.stderr,
        )
        return USAGE
    return execute(checks, env, stream=args.stream, keep_going=args.keep_going)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
