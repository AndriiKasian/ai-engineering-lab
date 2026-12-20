"""Tests for scripts/session-recovery.py (real CLI in synthetic Git repositories).

Each test builds a disposable repository under .local/validation/OPT-06/ with
isolated Git configuration, commits a copy of the CLI and synthetic canonical
documents, and runs the CLI there. The real checkout is never changed.

    python3 -B scripts/tests/test_session_recovery.py
"""

import hashlib
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "session-recovery.py"
FIXTURES = REPO / ".local" / "validation" / "OPT-06"
ENV = {
    **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@t.invalid",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@t.invalid",
}

STATUS = """# Status

## Current checkpoint

| Item | Value |
|---|---|
| Current stage | Stage 9 — Synthetic Stage: in progress (plan accepted) |
| Current block | Block 9.4 — Synthetic Block, in progress. Task 9.4.1 (thing) implemented and approved; Task 9.4.2 (other) implemented and awaiting review |
| Last completed block | Block 9.3 — Earlier Block (completed) |
| Blockers | None |

## Current work

### Block 9.4 — Synthetic Block

Uses [ADR-0042](adr/0042-synthetic-decision.md).

#### Task 9.4.1 — First thing (implemented 2030-01-01; approved; not committed)

#### Task 9.4.2 — Second thing (implemented 2030-01-02; awaiting review; not committed)

## Open decisions and blockers

### Blockers

None recorded.

### Open questions for review

None. Older questions were resolved.

## Next implementation action

1. Review of Task 9.4.2. Task 9.4.3 starts only after approval.
"""
WORKFLOW = """# Workflow

## 1. Roles

| Role | Responsibility |
|---|---|
| Owner | Synthetic approvals. |
| Architect | Synthetic review. |

Tools handle mechanical checks; AI handles synthetic judgment.

## 4. Execution

- **Scope.** Change only the allowed paths.
- **Blocking conditions.** Stop on synthetic conflicts.
- **In-scope failures.** One synthetic correction.
- **Git.** No synthetic commits.
- **Track B.** Do not change the synthetic baseline.

## 5. Pending

Not implemented: synthetic automation.
"""

INDEX = """# Decision Index

| ID | Decision or pattern | Status | Authoritative record | Dependents | Block | Primary evidence |
|---|---|---|---|---|---|---|
| DI-901 | Synthetic decision | Accepted | [ADR-0042](0042-synthetic-decision.md) | — | 9.4 | — |
| DI-902 | Older decision | Implemented | [ADR-0041](0041-older.md) | — | 9.3 | — |
"""


def plain_dirs(target: Path) -> None:
    current = REPO
    for part in target.relative_to(REPO).parts:
        current /= part
        if current.is_symlink():
            raise RuntimeError(f"refusing symlinked fixture parent: {current}")
        current.mkdir(exist_ok=True)


class SessionRecoveryTest(unittest.TestCase):
    def setUp(self) -> None:
        plain_dirs(FIXTURES)
        self.root = Path(tempfile.mkdtemp(prefix="fixture-", dir=FIXTURES))
        self.git("init", "-q", "-b", "main")
        self.git("config", "core.hooksPath", os.devnull)
        (self.root / "scripts").mkdir()
        shutil.copy2(SCRIPT, self.root / "scripts" / "session-recovery.py")
        self.write(".gitignore", "/.local/\n")
        self.write("docs/PROJECT_STATUS.md", STATUS)
        self.write("docs/AI_ENGINEERING_WORKFLOW.md", WORKFLOW)
        self.write("docs/adr/DECISION_INDEX.md", INDEX)
        (self.root / ".local").mkdir()
        self.git("add", "-A")
        self.git("commit", "-qm", "base")

    def tearDown(self) -> None:
        shutil.rmtree(self.root)

    # --- helpers ---------------------------------------------------------------

    def git(self, *args: str, cwd: Path | None = None) -> str:
        return subprocess.run(
            ["git", *args],
            cwd=cwd or self.root,
            capture_output=True,
            text=True,
            check=True,
            env=ENV,
        ).stdout

    def write(self, rel: str, text: str) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def cli(self, *args: str, root: Path | None = None) -> tuple[int, str, str]:
        base = root or self.root
        done = subprocess.run(
            [sys.executable, "-B", "scripts/session-recovery.py", *args],
            cwd=base,
            capture_output=True,
            text=True,
            check=False,
            env=ENV,
        )
        return done.returncode, done.stdout, done.stderr

    def handoff(self) -> str:
        code, out, err = self.cli()
        self.assertEqual(code, 0, err)
        return out

    def tree(self) -> str:
        sha = hashlib.sha256()
        for path in sorted(self.root.rglob("*")):
            if ".git" in path.relative_to(self.root).parts:
                continue
            sha.update(str(path.relative_to(self.root)).encode())
            if path.is_file() and not path.is_symlink():
                sha.update(path.read_bytes())
        return sha.hexdigest() + self.git("status", "--porcelain")

    def fingerprint(self, text: str) -> str:
        line = next(l for l in text.splitlines() if "Input fingerprint" in l)
        return line.split("`")[1]

    # --- facts ------------------------------------------------------------------

    def test_clean_state_is_read_only_repeatable_and_sourced(self) -> None:
        before = self.tree()
        first = self.handoff()
        self.assertEqual(self.handoff(), first)
        self.assertEqual(self.tree(), before)
        head = self.git("rev-parse", "HEAD").strip()
        for expected in (
            "- **Branch:** main",
            f"- **HEAD:** {head}",
            "staged 0, unstaged 0, untracked 0",
            "- **Dirty canonical inputs:** none",
            "- **Current stage:** Stage 9 — Synthetic Stage: in progress",
            "- **Current block:** Block 9.4 — Synthetic Block, in progress",
            "- **Last completed block:** Block 9.3 — Earlier Block",
            "Task 9.4.1 — First thing: implemented 2030-01-01; approved; not committed",
            "- **Last explicitly approved task:** 9.4.1",
            "- **Not yet approved:** 9.4.2 (implemented 2030-01-02; awaiting review",
            "- **Next recorded action:** Review of Task 9.4.2.",
            "- **Condition on further work:** Task 9.4.3 starts only after approval.",
            "DI-901 Synthetic decision → 0042-synthetic-decision.md",
            "- **Track B:** Do not change the synthetic baseline.",
            "- **Roles:** Owner: Synthetic approvals.; Architect: Synthetic review.",
            "- **Blocking conditions:** Stop on synthetic conflicts.",
            "- **Learning topic and depth:** UNKNOWN",
            "PARTIAL — UNKNOWN: Upstream, Learning topic and depth, Verification commands",
            "- **Later decisions:** none supplied (.local/SESSION_DELTA.md absent)",
            "- **Next permitted action:** Review of Task 9.4.2. _(repository)_",
        ):
            self.assertIn(expected, first)
        self.assertLess(len(first.split()), 800)

    def test_dirty_staged_unstaged_and_untracked_counts(self) -> None:
        self.write(
            "docs/PROJECT_STATUS.md", STATUS.replace("Synthetic Stage", "Changed Stage")
        )
        self.write("src/new.py", "x\n")
        self.write("src/staged.py", "y\n")
        self.git("add", "src/staged.py")
        out = self.handoff()
        self.assertIn("staged 1, unstaged 1, untracked 1", out)
        self.assertIn("- **Dirty canonical inputs:** docs/PROJECT_STATUS.md", out)
        self.assertIn("Stage 9 — Changed Stage", out)
        self.assertIn("src 2", out)

    def test_changed_inputs_make_an_old_handoff_stale(self) -> None:
        old = self.fingerprint(self.handoff())
        self.assertEqual(
            self.cli("--check", old)[:2], (0, "CURRENT (inputs unchanged)\n")
        )
        self.write(
            "docs/PROJECT_STATUS.md", STATUS.replace("None |", "Synthetic blocker |")
        )
        code, out, _ = self.cli("--check", old)
        self.assertEqual(code, 1)
        self.assertIn("STALE", out)
        self.assertIn("Synthetic blocker", self.handoff())
        self.assertEqual(self.cli("--check", "nothex")[0], 2)

    def test_upstream_is_reported_from_local_refs_only(self) -> None:
        clone = Path(tempfile.mkdtemp(prefix="clone-", dir=FIXTURES))
        self.addCleanup(shutil.rmtree, clone)
        self.git("clone", "-q", str(self.root), str(clone / "r"), cwd=FIXTURES)
        (clone / "r" / "extra.md").write_text("e\n")
        self.git("add", "extra.md", cwd=clone / "r")
        self.git("commit", "-qm", "ahead", cwd=clone / "r")
        out = self.cli(root=clone / "r")[1]
        self.assertRegex(
            out,
            r"origin/main at [0-9a-f]{12}: behind 0, ahead 1 \(local tracking ref",
        )

    # --- missing, malformed and conflicting evidence ----------------------------

    def test_missing_or_malformed_required_sources_fail_without_output(self) -> None:
        (self.root / "docs/AI_ENGINEERING_WORKFLOW.md").unlink()
        code, out, err = self.cli()
        self.assertEqual((code, out), (2, ""))
        self.assertIn("required source missing", err)
        self.write("docs/AI_ENGINEERING_WORKFLOW.md", WORKFLOW)
        self.write("docs/PROJECT_STATUS.md", "# Status\n\nNo checkpoint here.\n")
        self.assertEqual(self.cli()[:2], (2, ""))
        self.assertEqual(self.cli("--output", ".local/SESSION_RECOVERY.md")[0], 2)
        self.assertFalse((self.root / ".local/SESSION_RECOVERY.md").exists())

    def test_absent_and_conflicting_approvals_need_confirmation(self) -> None:
        self.write(
            "docs/PROJECT_STATUS.md", STATUS.replace("; approved;", "; reviewed;")
        )
        out = self.handoff()
        self.assertIn("- **Last explicitly approved task:** UNKNOWN", out)
        self.assertIn("- **Approval state:** CONFLICT for 9.4.1", out)
        self.write(
            "docs/PROJECT_STATUS.md",
            STATUS.replace("; approved;", "; reviewed;").replace(
                "implemented and approved", "implemented and not approved"
            ),
        )
        out = self.handoff()
        self.assertIn("- **Last explicitly approved task:** UNKNOWN", out)
        self.assertNotIn("CONFLICT", out)
        self.write(
            "docs/PROJECT_STATUS.md",
            STATUS.replace("## Next implementation action", "## Later"),
        )
        self.assertIn("- **Next recorded action:** UNKNOWN", self.handoff())

    def test_redaction_of_paths_secrets_and_secret_bearing_names(self) -> None:
        marked = STATUS.replace(
            "| Blockers | None |",
            "| Blockers | see /Users/someone/private/x and token=SYNTH-SECRET-1 "
            "plus sk-SYNTHETICKEY12345 |",
        )
        self.write("docs/PROJECT_STATUS.md", marked)
        self.write("config/.env.local", "AIEL_SECRET=SYNTH-SECRET-2\n")
        out = self.handoff()
        for marker in ("someone", "SYNTH-SECRET", "SYNTHETICKEY", ".env.local"):
            self.assertNotIn(marker, out)
        self.assertIn("<path>", out)
        self.assertIn("[REDACTED]", out)
        self.assertIn("(secret-bearing name) 1", out)

    def test_inputs_changing_during_generation_publish_nothing(self) -> None:
        spec = importlib.util.spec_from_file_location(
            "recovery_fixture", self.root / "scripts" / "session-recovery.py"
        )
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with (
            mock.patch.object(module, "fingerprint", side_effect=["a" * 64, "b" * 64]),
            mock.patch.object(module, "git_facts", return_value=[]),
        ):
            code = module.main(["--output", ".local/SESSION_RECOVERY.md"])
        self.assertEqual(code, 3)
        self.assertFalse((self.root / ".local/SESSION_RECOVERY.md").exists())

    # --- output files ------------------------------------------------------------

    def test_output_is_new_ignored_and_matches_stdout(self) -> None:
        stdout = self.handoff()
        self.assertEqual(self.cli("--output", ".local/SESSION_RECOVERY.md")[0], 0)
        written = self.root / ".local/SESSION_RECOVERY.md"
        self.assertEqual(written.read_text(), stdout)
        code, _, err = self.cli("--output", ".local/SESSION_RECOVERY.md")
        self.assertEqual(code, 2)
        self.assertIn("refusing to overwrite", err)
        self.assertEqual(written.read_text(), stdout)
        self.assertEqual(
            self.cli("--output", ".local/SESSION_RECOVERY-2030-01-02.md")[0], 0
        )
        for bad in (
            "../SESSION_RECOVERY.md",
            ".local/other.md",
            "docs/SESSION_RECOVERY.md",
            ".local/sub/SESSION_RECOVERY.md",
            ".local/SESSION_RECOVERY-../x.md",
        ):
            self.assertEqual(self.cli("--output", bad)[0], 2, bad)
        self.assertEqual(
            sorted(p.name for p in (self.root / ".local").iterdir()),
            ["SESSION_RECOVERY-2030-01-02.md", "SESSION_RECOVERY.md"],
        )

    def test_nonignored_and_symlinked_destinations_are_refused(self) -> None:
        self.write(".gitignore", "/.local/other/\n")
        code, _, err = self.cli("--output", ".local/SESSION_RECOVERY.md")
        self.assertEqual(code, 2)
        self.assertIn("not ignored", err)
        self.write(".gitignore", "/.local/\n")
        shutil.rmtree(self.root / ".local")
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        (self.root / ".local").symlink_to(elsewhere)
        self.assertEqual(self.cli("--output", ".local/SESSION_RECOVERY.md")[0], 2)
        self.assertEqual(list(elsewhere.iterdir()), [])
        (self.root / ".local").unlink()
        (self.root / ".local").mkdir()
        (self.root / ".local/SESSION_RECOVERY.md").symlink_to(elsewhere / "x.md")
        self.assertEqual(self.cli("--output", ".local/SESSION_RECOVERY.md")[0], 2)
        self.assertEqual(list(elsewhere.iterdir()), [])

    def test_symlinked_source_is_not_read(self) -> None:
        real = self.root / "real-status.md"
        real.write_text(STATUS)
        (self.root / "docs/PROJECT_STATUS.md").unlink()
        (self.root / "docs/PROJECT_STATUS.md").symlink_to(real)
        code, out, err = self.cli()
        self.assertEqual((code, out), (2, ""))
        self.assertIn("docs/PROJECT_STATUS.md", err)

    # --- OPT-06A: upstream, complete lists, local decision delta -------------------

    DELTA = """# Session delta

## D-001
- Source: Architect
- Date: 2030-01-03
- Affects: Task 9.4.2 review
- Recorded state: docs/PROJECT_STATUS.md § Block 9.4 — Synthetic Block: "Task 9.4.2 — Second thing (implemented 2030-01-02; awaiting review; not committed)"
- Decision: Accepted; do not repeat the review. token=SYNTH-DELTA-SECRET
- Reconcile when: next checkpoint

## D-002
- Source: Owner
- Date: 2030-01-03
- Affects: Next permitted action
- Recorded state: docs/PROJECT_STATUS.md § Next implementation action: "Review of Task 9.4.2"
- Decision: Review of the synthetic patch. No commit or push without Owner authorization.
- Reconcile when: after the review
"""

    def clone(self) -> Path:
        base = Path(tempfile.mkdtemp(prefix="clone-", dir=FIXTURES))
        self.addCleanup(shutil.rmtree, base)
        self.git("clone", "-q", str(self.root), str(base / "r"), cwd=FIXTURES)
        return base / "r"

    def test_regression_upstream_changes_make_a_handoff_stale(self) -> None:
        repo = self.clone()
        self.git("commit", "-q", "--allow-empty", "-m", "second", cwd=repo)

        def fp() -> str:
            return self.fingerprint(self.cli(root=repo)[1])

        def check(value: str) -> int:
            return self.cli("--check", value, root=repo)[0]

        start = fp()
        self.git("branch", "--unset-upstream", cwd=repo)
        self.assertEqual(check(start), 1)
        self.assertIn("UNKNOWN — no upstream configured", self.cli(root=repo)[1])
        self.git("branch", "--set-upstream-to=origin/main", cwd=repo)
        self.assertEqual(check(start), 0)
        head = self.git("rev-parse", "HEAD", cwd=repo).strip()
        self.git("update-ref", "refs/remotes/origin/main", head, cwd=repo)
        self.assertEqual(check(start), 1)  # tracking ref moved, HEAD unchanged
        moved = fp()
        self.git("update-ref", "refs/remotes/origin/other", head, cwd=repo)
        self.git("branch", "--set-upstream-to=origin/other", cwd=repo)
        self.assertEqual(check(moved), 1)  # switched upstream, same revision

    def test_regression_every_blocker_and_question_is_kept(self) -> None:
        many = "\n".join(f"- Synthetic blocker {n}." for n in range(1, 11))
        text = STATUS.replace("None recorded.", many).replace(
            "None. Older questions were resolved.",
            "Is the first synthetic thing ready? A second sentence matters."
            "\n\nA second open question.",
        )
        self.write("docs/PROJECT_STATUS.md", text)
        out = self.handoff()
        for n in range(1, 9):
            self.assertIn(f"  - Synthetic blocker {n}.", out)
        self.assertIn("PARTIAL: 2 more in docs/PROJECT_STATUS.md § Blockers", out)
        self.assertIn("lists cut: Recorded blockers", out)
        self.assertIn("ready? A second sentence matters.", out)
        self.assertIn("  - A second open question.", out)
        self.assertNotIn("  - None", out)

    def test_regression_delta_is_attributed_and_drives_the_next_action(self) -> None:
        self.write(".local/SESSION_DELTA.md", self.DELTA)
        before = (self.root / ".local/SESSION_DELTA.md").read_bytes()
        out = self.handoff()
        self.assertIn("**D-001** Task 9.4.2 review — Accepted; do not repeat", out)
        self.assertIn("pending canonical reconciliation", out)
        self.assertIn(
            "- **Next permitted action:** Review of the synthetic patch.", out
        )
        self.assertIn("(grants no Git, execution or security permission)", out)
        self.assertIn("- **Last explicitly approved task:** 9.4.1", out)
        self.assertNotIn("SYNTH-DELTA-SECRET", out)
        self.assertEqual((self.root / ".local/SESSION_DELTA.md").read_bytes(), before)

    def test_regression_delta_edits_and_deletion_make_a_handoff_stale(self) -> None:
        absent = self.fingerprint(self.handoff())
        self.write(".local/SESSION_DELTA.md", self.DELTA)
        self.assertEqual(self.cli("--check", absent)[0], 1)
        valid = self.fingerprint(self.handoff())
        edited = self.DELTA.replace("Accepted;", "Accepted again;")
        self.write(".local/SESSION_DELTA.md", edited)
        self.assertEqual(self.cli("--check", valid)[0], 1)
        (self.root / ".local/SESSION_DELTA.md").unlink()
        self.assertEqual(self.cli("--check", absent)[0], 0)
        self.assertIn("none supplied", self.handoff())

    def test_regression_unsafe_or_malformed_delta_fails_closed(self) -> None:
        fp = self.fingerprint(self.handoff())
        bad = [
            self.DELTA.replace("- Source: Owner", "- Owner: x"),
            self.DELTA.replace("## D-002", "## D-001"),
            self.DELTA.replace("2030-01-03", "2030-13-40", 1),
            self.DELTA.replace("- Reconcile when: after the review\n", ""),
            self.DELTA + "\nfree text that is not schema\n",
            "# Session recovery handoff\n\nanything\n",
            self.DELTA.replace("- Source: Owner", "- Status: maybe\n- Source: Owner"),
        ]
        for text in bad:
            self.write(".local/SESSION_DELTA.md", text)
            code, out, _ = self.cli()
            self.assertEqual((code, out), (2, ""), text[:60])
            self.assertEqual(self.cli("--check", fp)[0], 2)
            self.assertEqual(self.cli("--output", ".local/SESSION_RECOVERY.md")[0], 2)
        self.assertFalse((self.root / ".local/SESSION_RECOVERY.md").exists())
        (self.root / ".local/SESSION_DELTA.md").unlink()
        (self.root / "real-delta.md").write_text(self.DELTA)
        (self.root / ".local/SESSION_DELTA.md").symlink_to(self.root / "real-delta.md")
        self.assertEqual(self.cli()[:2], (2, ""))
        self.assertEqual(self.cli("--check", fp)[0], 2)

    def test_regression_stale_or_conflicting_entries_authorise_nothing(self) -> None:
        stale = self.DELTA.replace('"Review of Task 9.4.2"', '"Review of Task 9.4.1"')
        self.write(".local/SESSION_DELTA.md", stale)
        out = self.handoff()
        self.assertIn("the primary recorded action changed", out)
        self.assertIn("- **Next permitted action:** NEEDS CONFIRMATION", out)
        gone = self.DELTA.replace("awaiting review; not committed)", "rejected)")
        self.write(".local/SESSION_DELTA.md", gone)
        self.assertIn(
            "the repository no longer records the quoted state", self.handoff()
        )
        extra = self.DELTA.split("# Session delta\n")[1]
        extra = extra.replace("D-001", "D-003").replace("D-002", "D-004")
        extra = extra.replace("Review of the synthetic patch.", "Start the next task.")
        self.write(".local/SESSION_DELTA.md", self.DELTA + extra)
        out = self.handoff()
        self.assertIn("several active entries affect the same item", out)
        self.assertIn("- **Next permitted action:** NEEDS CONFIRMATION", out)
        self.assertNotIn("- **Next permitted action:** Start the next task", out)
        superseded = self.DELTA.replace(
            "- Source: Owner", "- Status: superseded\n- Source: Owner"
        )
        self.write(".local/SESSION_DELTA.md", superseded)
        out = self.handoff()
        self.assertIn("superseded (not effective)", out)
        self.assertIn("Review of Task 9.4.2. _(repository; no delta entry)_", out)

    # --- OPT-06A review: multiline lists, primary next action ----------------------

    def test_regression_multiline_and_nested_entries_are_kept(self) -> None:
        blockers = (
            "- First blocker starts here\n"
            "  and continues on an indented line\n"
            "lazy continuation of the first blocker.\n"
            "  - nested detail A\n"
            "  - nested detail B\n"
            "- Second blocker.\n"
            "\n"
            "Note after the list stays visible."
        )
        self.write("docs/PROJECT_STATUS.md", STATUS.replace("None recorded.", blockers))
        out = self.handoff()
        self.assertIn(
            "  - First blocker starts here and continues on an indented line lazy "
            "continuation of the first blocker.; nested detail A; nested detail B",
            out,
        )
        self.assertIn("  - Second blocker.", out)
        self.assertIn("  - Note after the list stays visible.", out)

    def test_regression_next_action_delta_needs_the_primary_action(self) -> None:
        self.write(".local/SESSION_DELTA.md", self.DELTA)
        self.assertIn(
            "- **Next permitted action:** Review of the synthetic", self.handoff()
        )
        moved = STATUS.replace(
            "1. Review of Task 9.4.2. Task 9.4.3 starts only after approval.",
            "1. Pause until confirmation.\n2. Review of Task 9.4.2.",
        )
        self.write("docs/PROJECT_STATUS.md", moved)
        out = self.handoff()
        self.assertIn("NEEDS CONFIRMATION: the primary recorded action changed", out)
        self.assertIn("- **Next permitted action:** NEEDS CONFIRMATION", out)
        self.assertNotIn("- **Next permitted action:** Review of the synthetic", out)
        self.assertIn("- **Next recorded action:** Pause until confirmation.", out)
        elsewhere = self.DELTA.replace(
            "§ Next implementation action:", "§ Block 9.4 — Synthetic Block:"
        ).replace('"Review of Task 9.4.2"', '"Task 9.4.2"')
        self.write(".local/SESSION_DELTA.md", elsewhere)
        self.assertIn("a next-action entry must quote", self.handoff())
        self.write("docs/PROJECT_STATUS.md", STATUS.replace("1. Review", "Review"))
        self.write(".local/SESSION_DELTA.md", self.DELTA)
        self.assertIn("no primary recorded action", self.handoff())

    def test_regression_unrecorded_next_action_cannot_become_effective(self) -> None:
        unrecorded = self.DELTA.replace(
            '- Recorded state: docs/PROJECT_STATUS.md § Next implementation action: "Review of Task 9.4.2"',
            "- Recorded state: not recorded",
        )
        self.assertIn("- Recorded state: not recorded", unrecorded)
        self.write(".local/SESSION_DELTA.md", unrecorded)
        moved = STATUS.replace(
            "1. Review of Task 9.4.2. Task 9.4.3 starts only after approval.",
            "1. Pause until confirmation.",
        )
        self.write("docs/PROJECT_STATUS.md", moved)
        out = self.handoff()
        self.assertIn("a next-action entry needs a verifiable reference", out)
        self.assertIn("- **Next permitted action:** NEEDS CONFIRMATION", out)
        self.assertNotIn("- **Next permitted action:** Review of the synthetic", out)
        other = unrecorded.replace(
            "Affects: Next permitted action", "Affects: Synthetic note"
        )
        self.write(".local/SESSION_DELTA.md", other)
        out = self.handoff()
        self.assertIn("not recorded in the repository; attributed decision only", out)
        self.assertIn("- **Next permitted action:** Pause until confirmation.", out)


if __name__ == "__main__":
    unittest.main(verbosity=1)
