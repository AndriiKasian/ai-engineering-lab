"""Tests for scripts/session-recovery.py (real CLI in synthetic Git repositories).

Each test builds a disposable repository under .local/validation/OPT-06/ with
isolated Git configuration, commits a copy of the CLI and synthetic canonical
documents, and runs the CLI there. The real checkout is never changed.

    python3 -B scripts/tests/test_session_recovery.py
"""

import hashlib
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Callable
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

### Collaboration rules

- Synthetic architect rule.
- Synthetic mentor rule.

## 2. Context

- **Targeted reads.** Read what is needed.
- **Reuse.** Answer from context when the source is unchanged. Do not resend it. Check before relying.
- **Freshness.** An observation is bound to one path.
  - Committed version: Git compares revisions.
  - Dirty file: compare the SHA-256 of the exact bytes.
  - Unknown inputs are never treated as unchanged.
- **Deltas.** Load a trustworthy delta or reload sections. Git diff is not a delta.
- **Context loss.** A matching hash proves the bytes are unchanged; it does not restore lost content. Re-read only what is needed.
- **Validation reuse.** Reuse a result only when inputs are unchanged.

- The CLI compares bytes only. It cannot know what the model remembers.

## 4. Execution

- **Scope.** Change only the allowed paths.
- **Blocking conditions.** Stop on synthetic conflicts.
- **In-scope failures.** One synthetic correction.
- **Diff review.** Review synthetic diffs.
- **Scope check (opt-in).** Snapshot first. Export last.
- **Validation.** Run synthetic profiles. Profiles: alpha and beta.
- **Reviewed commit (opt-in).** Preview is the default. The Owner approves the commit. The digest is supplied separately. It never pushes.
- **Git.** No synthetic commits.
- **Model routing (opt-in, manual).** The Architect picks the route; nothing is automatic. More text.
  - **Haiku** (`route-s`): small synthetic tasks.
  - **Sonnet** (`route-m`): default synthetic tasks.
  - **Opus** (`route-l`): hard synthetic tasks.
  - **Fable:** only with explicit Owner approval.
  - **Entering a task.** Inline for short tasks. Files for long tasks.
  - **Task delivery (opt-in).** A tool writes the task file. It never calls an AI.
  - **Long pasted text.** Long pastes may be routed wrongly. No size threshold is known.
  - **No automatic routing.** Nothing selects a route.
  - **Limits.** The route applies to one turn. The runtime may refuse it.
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


LEARNING = """# Learning Roadmap

## 1. Depth convention

| Level | Name | Definition |
|---|---|---|
| **B** | Awareness | Explain. |
| **P** | Practical | Implement. |
| **D** | Design | Justify. |

## 5. Learning strategy and pace

- **Priority:** synthetic design over syntax. More text here.
- **Explanations:** concise and practical. More text.
- **Checkpoints** are short and non-blocking. More text.

## 10. Learning progress checkpoint

Actual progress, apart from the curriculum.

| Field | Value |
|---|---|
| Recorded | 2030-01-01 |
| Stage | Stage 9 — Synthetic Stage |
| Block | Block 9.4 |
| Covered | Synthetic basics |
| Next topic | Synthetic Locking |
| Depth | P (Practical) |
| Resume | After synthetic work |
| Pace | One topic at a time |
"""


BRIEF = """# Synthetic Product — Project Brief

| Field | Value |
|---|---|
| Purpose | Describes the document |

## 1. Overview and objectives

Synthetic Product is a demo assistant for tests. It does other things too.

## 2. Next section

Other text.
"""


ARCHITECTURE_DOC = """# Synthetic Architecture

## 1. Architecture goals and constraints

### 1.1 Architectural drivers

1. **Synthetic isolation** between owners.
2. **Synthetic measurability:** every capability is measured.

### 1.2 Other

Text.

### 1.4 Approved architectural constraints

- A **synthetic monolith** with layers.
- **Synthetic storage** for data and **synthetic jobs** for work.

### 1.5 Excluded

Text.
"""

STANDARDS_DOC = """# Synthetic Standards

## 1. General engineering principles

- **Synthetic simplicity.** Keep it simple.
- **Synthetic honesty.** Report actual results.

## 2. Next

Text.
"""

TASK_DOC = """# <ID> — <title>
Model: <simple | standard | complex>

Preamble text.

## Objective

x

## Scope

x

## Delta

x

## Constraints

x

## Acceptance Criteria

x

## Validation

x

END OF TASK
"""

TOOL_WRAPPED = r'''"""Synthetic check-docs tool (docs/WORKFLOW.md §4).

    python3 -B scripts/check-docs.py FIRST            first form
    python3 -B scripts/check-docs.py second SECOND    second form
    python3 -B scripts/check-docs.py --third-option \\
        CONTINUED                                     wrapped form

More text that is not extracted.
"""
'''


APPROVED_NAMES = (
    "check-docs",
    "check-scope",
    "commit-reviewed",
    "context-state",
    "create-task",
    "session-recovery",
    "validate",
)


def stub_tool(name: str) -> str:
    return (
        f'"""Synthetic {name} summary (docs/WORKFLOW.md §4).\n\n'
        f"    python3 -B scripts/{name}.py ARG            usage\n\n"
        'More text that is not extracted.\n"""\n'
    )


def delta_entry(
    entry_id: str,
    affects: str,
    decision: str,
    *,
    status: str | None = None,
    recorded: str = "not recorded",
) -> str:
    lines = [f"## {entry_id}", "- Source: Owner", "- Date: 2030-01-03"]
    if status:
        lines.append(f"- Status: {status}")
    lines += [
        f"- Affects: {affects}",
        f"- Recorded state: {recorded}",
        f"- Decision: {decision}",
        "- Reconcile when: next checkpoint",
    ]
    return "\n".join(lines) + "\n"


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
        self.write("docs/LEARNING_ROADMAP.md", LEARNING)
        self.write("docs/PROJECT_BRIEF.md", BRIEF)
        self.write("docs/ARCHITECTURE.md", ARCHITECTURE_DOC)
        self.write("docs/ENGINEERING_STANDARDS.md", STANDARDS_DOC)
        self.write("docs/templates/TASK.md", TASK_DOC)
        for name in APPROVED_NAMES:
            if name not in ("create-task", "session-recovery"):
                self.write(f"scripts/{name}.py", stub_tool(name))
        self.write("scripts/check-docs.py", TOOL_WRAPPED)
        shutil.copy2(
            SCRIPT.parent / "create-task.py", self.root / "scripts" / "create-task.py"
        )
        (self.root / ".local").mkdir()
        self.git("add", "-A")
        self.git("commit", "-qm", "base commit subject")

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
            f"- **Branch/HEAD:** main @ {head} — latest commit: base commit subject",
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
            "DI-901; records: 0042-synthetic-decision.md",
            "- **Track B:** Do not change the synthetic baseline.",
            "- **Roles:** Owner: Synthetic approvals. · Architect: Synthetic review.",
            "- **Blocking conditions:** Stop on synthetic conflicts.",
            "- **Product:** Synthetic Product — a demo assistant for tests _(Brief §1 overview)_",
            "Brief=docs/PROJECT_BRIEF.md",
            "- **Learning topic and depth:** Synthetic Locking, depth P (Practical)",
            (
                "- **Learning progress:** covered: Synthetic basics; "
                "resume: After synthetic work; pace: One topic at a time"
            ),
            "PARTIAL — UNKNOWN: Upstream",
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
            r"origin/main@[0-9a-f]{12} behind 0, ahead 1 \(local tracking ref",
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
        self.assertIn("PARTIAL: 2 more in Status §Blockers", out)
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
        self.assertIn("(grants no permission)", out)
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
        self.assertIn(
            "Superseded, omitted here and kept unchanged in the delta file: D-002", out
        )
        self.assertNotIn(
            "Review of the synthetic patch", out
        )  # its text is not summarised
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
        self.assertIn("attributed only", out)
        self.assertIn("- **Next permitted action:** Pause until confirmation.", out)

    # --- OPT-12: learning checkpoint, compact handoff, size report ------------------------

    def learning_with(self, old: str, new: str) -> None:
        self.assertIn(old, LEARNING)
        self.write("docs/LEARNING_ROADMAP.md", LEARNING.replace(old, new))

    def test_learning_checkpoint_is_recovered_without_a_delta(self) -> None:
        self.assertFalse((self.root / ".local/SESSION_DELTA.md").exists())
        out = self.handoff()
        self.assertIn(
            "- **Learning topic and depth:** Synthetic Locking, depth P (Practical) "
            "_(Learning §10. Learning progress checkpoint)_",
            out,
        )
        self.assertIn("covered: Synthetic basics", out)
        self.assertIn("Learning=docs/LEARNING_ROADMAP.md", out)
        self.assertNotIn("Learning conflict", out)
        self.assertNotIn(
            "Learning topic and depth", out.split("**Coverage:**")[1].split("\n")[0]
        )
        self.assertIn("CURRENT = inputs unchanged, not completeness or approval", out)

    def test_missing_or_conflicting_learning_records(self) -> None:
        cases: dict[str, Callable[[], object]] = {
            "no document": lambda: (self.root / "docs/LEARNING_ROADMAP.md").unlink(),
            "no section": lambda: self.write(
                "docs/LEARNING_ROADMAP.md", "# Learning\n"
            ),
            "no topic": lambda: self.learning_with(
                "| Next topic | Synthetic Locking |\n", ""
            ),
            "no depth": lambda: self.learning_with("| Depth | P (Practical) |\n", ""),
        }
        for label, change in cases.items():
            with self.subTest(label):
                change()
                out = self.handoff()
                self.assertIn("- **Learning topic and depth:** UNKNOWN", out)
                self.assertRegex(
                    out, r"Coverage:\*\* PARTIAL — UNKNOWN: .*Learning topic and depth"
                )
                self.write("docs/LEARNING_ROADMAP.md", LEARNING)
        for label, (old, new, message) in {
            "invalid depth": (
                "P (Practical)",
                "Q (Odd)",
                "Depth must start with B, P or D",
            ),
            "conflicting rows": (
                "| Depth | P (Practical) |\n",
                "| Depth | P (Practical) |\n| Depth | D (Design) |\n",
                "conflicting Depth rows",
            ),
            "stale stage": (
                "Stage 9 —",
                "Stage 8 —",
                "records Stage 8 but Project Status records Stage 9",
            ),
            "stale block": (
                "| Block 9.4 |",
                "| Block 9.3 |",
                "records Block 9.3 but Project Status records Block 9.4",
            ),
        }.items():
            with self.subTest(label):
                self.learning_with(old, new)
                out = self.handoff()
                self.assertIn("- **Learning conflict:**", out)
                self.assertIn(message, out)
                self.assertIn("NEEDS CONFIRMATION", out)
                self.assertRegex(
                    out, r"Coverage:\*\* PARTIAL — UNKNOWN: .*Learning conflict"
                )
                self.assertIn(
                    "Synthetic Locking", out
                )  # the checkpoint is not overridden
                self.write("docs/LEARNING_ROADMAP.md", LEARNING)

    def test_learning_conflict_with_an_attributed_delta_entry(self) -> None:
        topic = "Next learning step is Other Topic (D, Design)."
        self.write(
            ".local/SESSION_DELTA.md",
            "# Session delta\n\n" + delta_entry("D-001", "Learning topic", topic),
        )
        out = self.handoff()
        self.assertIn("D-001 (attributed) names a different topic or depth", out)
        self.assertIn("depth P (Practical)", out)
        agree = "Resume Synthetic Locking (P, Practical)."
        self.write(
            ".local/SESSION_DELTA.md",
            "# Session delta\n\n" + delta_entry("D-001", "Learning topic", agree),
        )
        self.assertNotIn("Learning conflict", self.handoff())
        retired = delta_entry("D-001", "Learning topic", topic, status="superseded")
        self.write(".local/SESSION_DELTA.md", "# Session delta\n\n" + retired)
        self.assertNotIn("Learning conflict", self.handoff())

    def test_changing_the_learning_source_invalidates_older_handoffs(self) -> None:
        old = self.fingerprint(self.handoff())
        self.assertEqual(self.cli("--check", old)[0], 0)
        self.learning_with("| Depth | P (Practical) |", "| Depth | D (Design) |")
        self.assertEqual(self.cli("--check", old)[0], 1)
        out = self.handoff()
        self.assertIn("depth D (Design)", out)
        self.assertIn("**Dirty canonical inputs:** docs/LEARNING_ROADMAP.md", out)
        self.assertNotEqual(self.fingerprint(out), old)

    def test_superseded_entries_are_excluded_and_the_delta_is_unchanged(self) -> None:
        marker = "RETIRED-DECISION-TEXT"
        delta = "# Session delta\n\n" + "\n".join(
            [
                delta_entry("D-001", "Old plan", marker, status="superseded"),
                delta_entry(
                    "D-002", "Working constraint", "Keep one root. No commit or push."
                ),
            ]
        )
        self.write(".local/SESSION_DELTA.md", delta)
        before = (self.root / ".local/SESSION_DELTA.md").read_bytes()
        out = self.handoff()
        self.assertNotIn(marker, out)
        self.assertIn(
            "Superseded, omitted here and kept unchanged in the delta file: D-001", out
        )
        self.assertIn(
            "**D-002** Working constraint — Keep one root. No commit or push. (grants no permission)",
            out,
        )
        self.assertIn(
            "Owner, 2030-01-03; attributed only", out
        )  # source, date and state stay
        self.assertEqual((self.root / ".local/SESSION_DELTA.md").read_bytes(), before)

    def test_active_decisions_and_restrictions_are_preserved(self) -> None:
        self.write(
            ".local/SESSION_DELTA.md",
            "# Session delta\n\n"
            + delta_entry("D-001", "Working constraint", "Keep one root."),
        )
        out = self.handoff()
        for expected in (
            "**D-001** Working constraint — Keep one root.",
            "- **Blocking conditions:** Stop on synthetic conflicts.",
            "- **Track B:** Do not change the synthetic baseline.",
            "- **Approvals:** never infer approval from code, tests, task IDs or commits",
            "- **Not implemented (do not claim; qualifiers in the source):** Not implemented: synthetic automation.",
            "--check ",
            "- **Next permitted action:**",
        ):
            self.assertIn(expected, out)

    def test_critical_information_beyond_the_soft_budget_is_kept_with_a_warning(
        self,
    ) -> None:
        items = "\n".join(f"- Blocker {n} " + "detail " * 40 for n in range(1, 11))
        questions = "\n\n".join(f"Question {n} " + "detail " * 40 for n in range(1, 11))
        status = STATUS.replace("None recorded.", items).replace(
            "None. Older questions were resolved.",
            "\n".join(f"- Question {n} " + "detail " * 40 for n in range(1, 11)),
        )
        self.write("docs/PROJECT_STATUS.md", status)
        self.assertNotIn(questions, "")
        code, out, err = self.cli()
        self.assertEqual(code, 0)
        words = len(out.split())
        self.assertGreater(words, 1000)
        self.assertIn(
            f"WARNING: {words} words exceeds the claude soft budget of 1000", err
        )
        for n in range(1, 9):
            self.assertIn(f"Blocker {n} ", out)
            self.assertIn(f"Question {n} ", out)
        self.assertIn("PARTIAL: 2 more in Status §Blockers", out)
        self.assertIn("PARTIAL: 2 more in Status §Open questions for review", out)
        self.assertRegex(out, r"lists cut: .*Recorded blockers.*Open questions")

    def load_fixture_module(self) -> object:
        spec = importlib.util.spec_from_file_location(
            "recovery_fixture", self.root / "scripts" / "session-recovery.py"
        )
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_word_count_and_warning_threshold_are_exact(self) -> None:
        module = self.load_fixture_module()
        at_budget, over = "w " * 1000, "w " * 1001
        note, warning = module.size_report(at_budget)  # type: ignore[attr-defined]
        self.assertEqual(
            (note, warning), ("1000 words (whitespace-separated, not tokens)", None)
        )
        note, warning = module.size_report(over)  # type: ignore[attr-defined]
        self.assertTrue(note.startswith("1001 words"))
        self.assertIn("1001 words exceeds the claude soft budget of 1000", warning)
        self.assertEqual(module.size_report("")[0].split()[0], "0")  # type: ignore[attr-defined]
        self.assertIn("never dropped", warning)

    def test_reported_word_count_matches_the_written_file(self) -> None:
        code, out, err = self.cli()
        self.assertEqual(code, 0)
        self.assertIn(
            f"{len(out.split())} words (whitespace-separated, not tokens)", err
        )
        self.assertNotIn("WARNING", err)
        code, written, _ = self.cli("--output", ".local/SESSION_RECOVERY.md")
        self.assertEqual(code, 0)
        text = (self.root / ".local/SESSION_RECOVERY.md").read_text()
        self.assertIn(
            f"({len(text.split())} words (whitespace-separated, not tokens))", written
        )
        self.assertEqual(text, out)

    def test_latest_commit_subject_is_bounded_and_redacted(self) -> None:
        subject = "fix: see /Users/someone/private token=SYNTH-SECRET-9 " + "long " * 40
        self.git("commit", "-q", "--allow-empty", "-m", subject)
        out = self.handoff()
        self.assertIn("— latest commit: fix: see <path> [REDACTED]", out)
        for marker in ("someone", "SYNTH-SECRET"):
            self.assertNotIn(marker, out)
        self.assertIn("[truncated; read the source]", out)

    # --- OPT-12A: structured learning matching and product identity ---------------------

    def learning_decision(self, decision: str, affects: str = "Learning topic") -> str:
        self.write(
            ".local/SESSION_DELTA.md",
            "# Session delta\n\n" + delta_entry("D-001", affects, decision),
        )
        return self.handoff()

    def test_regression_depth_markers_in_every_supported_format(self) -> None:
        for decision in (
            "Resume Synthetic Locking (P).",
            "Resume Synthetic Locking (P, Practical).",
            "Resume synthetic locking (P).",
            "Next topic: Synthetic Locking (P)",
            "Do the review before resuming Synthetic Locking (P, Practical). More text.",
        ):
            with self.subTest(decision):
                self.assertNotIn("Learning conflict", self.learning_decision(decision))

    def test_regression_explicit_conflicting_depths_are_detected(self) -> None:
        cases = {
            "Resume Synthetic Locking (D).": "states depth D for Synthetic Locking, but the checkpoint records P",
            "Resume Synthetic Locking (B).": "states depth B for Synthetic Locking, but the checkpoint records P",
            "Resume Synthetic Locking (D, Design).": "states depth D for Synthetic Locking",
            "Switch to Other Topic (P).": "names a different topic or depth than the checkpoint",
            "Learn Other Topic (D, Design).": "names a different topic or depth than the checkpoint",
        }
        for decision, message in cases.items():
            with self.subTest(decision):
                out = self.learning_decision(decision)
                self.assertIn(f"D-001 (attributed) {message}", out)
                self.assertIn("NEEDS CONFIRMATION", out)
                self.assertIn("Synthetic Locking, depth P (Practical)", out)
                self.assertRegex(
                    out, r"Coverage:\*\* PARTIAL — UNKNOWN: .*Learning conflict"
                )

    def test_regression_ambiguous_learning_decisions_need_confirmation(self) -> None:
        cases = {
            "Switch from Synthetic Locking (P) to Other Topic (D).": "has several depth markers",
            "Synthetic Locking was dropped; learn Other Topic (P).": "mentions the checkpoint topic but not as",
            "(P) is the depth for Synthetic Locking.": "mentions the checkpoint topic but not as",
            "Resume Synthetic Locking (P, Design).": "has a depth whose name does not match its letter",
            "Keep the same learning pace.": "states no depth as",
            "Depth is practical for Synthetic Locking.": "states no depth as",
            "Later: Synthetic Locking (P, Practical)": "is not an accepted positive form",
        }
        for decision, message in cases.items():
            with self.subTest(decision):
                out = self.learning_decision(decision)
                self.assertIn(f"D-001 (attributed) {message}", out)
                self.assertIn("NEEDS CONFIRMATION", out)
                self.assertRegex(
                    out, r"Coverage:\*\* PARTIAL — UNKNOWN: .*Learning conflict"
                )

    def test_regression_inactive_or_unrelated_decisions_are_not_checked(self) -> None:
        text = "# Session delta\n\n" + delta_entry(
            "D-001", "Learning topic", "Keep the same pace.", status="superseded"
        )
        self.write(
            ".local/SESSION_DELTA.md",
            text + delta_entry("D-002", "Working constraint", "Keep one root."),
        )
        self.assertNotIn("Learning conflict", self.handoff())

    def test_regression_existing_d005_style_decision_stays_consistent(self) -> None:
        self.write(
            "docs/LEARNING_ROADMAP.md",
            LEARNING.replace("Synthetic Locking", "PostgreSQL Advisory Locks"),
        )
        decision = (
            "Finish the agreed workflow process before resuming PostgreSQL Advisory Locks "
            "(P, Practical). Admission and idempotency are already covered. Continue one "
            "topic at a time. Task 3.8.3 (SSE, streaming and finalization) is a later "
            "candidate only, not authorized."
        )
        out = self.learning_decision(decision, "Learning and Block 3.8 continuation")
        self.assertNotIn("Learning conflict", out)
        self.assertIn("PostgreSQL Advisory Locks, depth P (Practical)", out)
        self.assertEqual(self.fingerprint(out), self.fingerprint(self.handoff()))

    def test_regression_canonical_depth_name_must_match_its_letter(self) -> None:
        self.learning_with("P (Practical)", "P (Design)")
        out = self.handoff()
        self.assertIn("the depth name does not match its letter", out)
        self.assertIn("NEEDS CONFIRMATION", out)

    def test_product_identity_comes_from_the_brief_not_the_code(self) -> None:
        self.assertNotIn("AI Engineering Lab", SCRIPT.read_text())
        self.assertIn(
            "**Product:** Synthetic Product — a demo assistant for tests",
            self.handoff(),
        )
        renamed = BRIEF.replace("Synthetic Product", "Other Name").replace(
            "a demo assistant for tests", "a different thing"
        )
        self.write("docs/PROJECT_BRIEF.md", renamed)
        self.assertIn("**Product:** Other Name — a different thing", self.handoff())

    def test_changing_the_brief_invalidates_older_handoffs(self) -> None:
        old = self.fingerprint(self.handoff())
        self.assertEqual(self.cli("--check", old)[0], 0)
        self.write(
            "docs/PROJECT_BRIEF.md", BRIEF.replace("demo assistant", "demo helper")
        )
        self.assertEqual(self.cli("--check", old)[0], 1)
        out = self.handoff()
        self.assertIn("**Dirty canonical inputs:** docs/PROJECT_BRIEF.md", out)
        self.assertIn("a demo helper for tests", out)

    def test_missing_product_evidence_is_reported(self) -> None:
        cases = {
            "no brief": (None, "- **Product:** UNKNOWN", "Product"),
            "no title": (
                "## 1. Overview\n\nSomething is here.\n",
                "- **Product:** UNKNOWN",
                "Product",
            ),
            "no overview": (
                "# Name Only — Brief\n",
                "purpose UNKNOWN",
                "Product purpose",
            ),
        }
        for label, (content, line, unknown) in cases.items():
            with self.subTest(label):
                if content is None:
                    (self.root / "docs/PROJECT_BRIEF.md").unlink()
                else:
                    self.write("docs/PROJECT_BRIEF.md", content)
                out = self.handoff()
                self.assertIn(line, out)
                self.assertIn("NEEDS CONFIRMATION", out)
                self.assertRegex(out, rf"Coverage:\*\* PARTIAL — UNKNOWN: .*{unknown}")
                self.write("docs/PROJECT_BRIEF.md", BRIEF)

    # --- OPT-12B: only accepted positive forms count as agreement ---------------------------

    FALSE_AGREEMENTS = (
        "Switch from Synthetic Locking (P) to Embeddings.",
        "Replace Synthetic Locking (P) with Embeddings.",
        "Resume Synthetic Locking (P) with Embeddings.",
        "Resume Synthetic Locking (P) later, after Embeddings.",
        "Do not resume Synthetic Locking (P).",
        "Never resume Synthetic Locking (P)",
        "Synthetic Locking (P) is dropped.",
        "Synthetic Locking (P)",
        "Pause Synthetic Locking (P, Practical) for now.",
        "Skip Embeddings (for now) before resuming Synthetic Locking (P).",
    )

    def test_regression_prose_around_the_topic_is_not_agreement(self) -> None:
        for decision in self.FALSE_AGREEMENTS:
            with self.subTest(decision):
                out = self.learning_decision(decision)
                self.assertIn(
                    "D-001 (attributed) is not an accepted positive form", out
                )
                self.assertIn("NEEDS CONFIRMATION", out)
                self.assertRegex(
                    out, r"Coverage:\*\* PARTIAL — UNKNOWN: .*Learning conflict"
                )
                self.assertIn("Synthetic Locking, depth P (Practical)", out)

    def test_regression_only_the_closed_set_of_positive_forms_agrees(self) -> None:
        accepted = (
            "Resume Synthetic Locking (P).",
            "resume synthetic locking (P, Practical)",
            "Next topic: Synthetic Locking (P).",
            "Finish the agreed workflow process before resuming Synthetic Locking (P, Practical).",
            "Finish it before resuming Synthetic Locking (P). Admission is covered. One topic at a time.",
        )
        for decision in accepted:
            with self.subTest(decision):
                self.assertNotIn("Learning conflict", self.learning_decision(decision))

    def test_regression_a_different_depth_is_still_an_explicit_conflict(self) -> None:
        out = self.learning_decision("Switch from Synthetic Locking (D) to Embeddings.")
        self.assertIn(
            "states depth D for Synthetic Locking, but the checkpoint records P", out
        )

    # --- OPT-13C: Architect target ---------------------------------------------------------------

    def arch(self, *args: str) -> tuple[int, str, str]:
        return self.cli("--target", "architect", *args)

    def arch_handoff(self) -> str:
        code, out, err = self.arch()
        self.assertEqual(code, 0, err)
        return out

    def test_default_and_explicit_claude_targets_are_identical(self) -> None:
        default = self.cli()
        explicit = self.cli("--target", "claude")
        self.assertEqual(default[:2], explicit[:2])
        self.assertEqual(default[0], 0)
        self.assertTrue(default[1].startswith("# Session recovery handoff\n"))
        self.assertNotIn("## Stable context", default[1])
        fingerprint = self.fingerprint(default[1])
        self.assertEqual(self.cli("--check", fingerprint)[0], 0)
        self.assertEqual(self.cli("--check", fingerprint, "--target", "claude")[0], 0)

    def test_architect_target_is_one_file_with_stable_then_dynamic_context(
        self,
    ) -> None:
        out = self.arch_handoff()
        self.assertTrue(
            out.startswith("# Session recovery handoff — Architect (portable)")
        )
        self.assertLess(out.index("## Stable context"), out.index("## Dynamic context"))
        self.assertIn("--target architect", out)
        code, written, _ = self.arch("--output", ".local/SESSION_RECOVERY-ARCH.md")
        self.assertEqual(code, 0)
        self.assertIn("architect", written.lower() + "architect")
        self.assertEqual(
            (self.root / ".local/SESSION_RECOVERY-ARCH.md").read_text(), out
        )
        self.assertEqual(
            sorted(
                p.name
                for p in (self.root / ".local").iterdir()
                if p.name.startswith("SESSION")
            ),
            ["SESSION_RECOVERY-ARCH.md"],
        )

    def test_invalid_targets_are_rejected(self) -> None:
        for value in ("other", "ARCHITECT", "", "claude,architect", "arch"):
            code, out, err = self.cli("--target", value)
            self.assertEqual((code, out), (2, ""), value)
            self.assertIn("invalid choice", err)
        self.assertEqual(self.cli("--target")[0], 2)
        self.assertEqual(self.cli("--check", "0" * 16, "--target", "other")[0], 2)
        self.assertFalse(list((self.root / ".local").glob("SESSION*")))

    def test_stable_context_is_recovered_from_canonical_sources(self) -> None:
        stable = (
            self.arch_handoff()
            .split("## Stable context")[1]
            .split("## Dynamic context")[0]
        )
        for expected in (
            "**Product:** Synthetic Product — a demo assistant for tests",
            "**Architecture drivers:** Synthetic isolation; Synthetic measurability",
            "synthetic monolith; Synthetic storage; synthetic jobs",
            "**Engineering principles (names; text in the source):** Synthetic simplicity; Synthetic honesty",
            "**Collaboration rules:** Synthetic architect rule. Synthetic mentor rule.",
            "**Depth levels:** B Awareness: Explain.; P Practical: Implement.; D Design: Justify.",
            "Priority: synthetic design over syntax.",
            "**Deterministic checks first:** Tools handle mechanical checks",
            "**Blocking conditions:** Stop on synthetic conflicts.",
            "**Git:** No synthetic commits.",
            "**Track B:** Do not change the synthetic baseline.",
        ):
            self.assertIn(expected, stable)
        self.assertNotIn("UNKNOWN", stable)

    def test_dynamic_context_is_recovered(self) -> None:
        self.write(
            ".local/SESSION_DELTA.md",
            "# Session delta\n\n"
            + delta_entry("D-001", "Working constraint", "Keep one root."),
        )
        self.git("commit", "-q", "--allow-empty", "-m", "second subject")
        dynamic = self.arch_handoff().split("## Dynamic context")[1]
        for expected in (
            "**D-001** Working constraint — Keep one root.",
            "**Next permitted action:**",
            "**Current stage:** Stage 9",
            "**Current block:** Block 9.4",
            "Task 9.4.1 — First thing",
            "**Learning topic and depth:** Synthetic Locking, depth P (Practical)",
            "**Branch/HEAD:** main @",
            "staged 0, unstaged 0, untracked 0",
            "**Recent commits (latest first):** second subject | base commit subject",
            "**Dirty canonical inputs:** none",
        ):
            self.assertIn(expected, dynamic)
        self.assertNotIn(
            "**Not yet approved:**", dynamic
        )  # the task list already shows it

    def test_task_delivery_and_model_routing_are_recovered(self) -> None:
        out = self.arch_handoff()
        for expected in (
            (
                "line 1 `# <ID> — <title>`; `Model: <simple | standard | complex>`; sections in order: "
                "Objective → Scope → Delta → Constraints → Acceptance Criteria → Validation; last line `END OF TASK`"
            ),
            "**Model selection:** The Architect picks the route; nothing is automatic.",
            "**Route Haiku:** (`route-s`): small synthetic tasks.",
            "**Route Sonnet:** (`route-m`): default synthetic tasks.",
            "**Route Opus:** (`route-l`): hard synthetic tasks.",
            "**Route Fable:** only with explicit Owner approval.",
            "**Task entry:** Inline for short tasks. Files for long tasks.",
            "**Long-paste limitation:** Long pastes may be routed wrongly. No size threshold is known.",
            "**Task delivery:** A tool writes the task file.",
            "**No automatic routing:** Nothing selects a route.",
            "**Routing limits:** The route applies to one turn.",
        ):
            self.assertIn(expected, out)

    def test_validation_and_commit_approval_rules_are_recovered(self) -> None:
        out = self.arch_handoff()
        for expected in (
            "**Validation:** Run synthetic profiles. Profiles: alpha and beta.",
            "**Scope check:** Snapshot first. Export last.",
            "**Diff review:** Review synthetic diffs.",
            (
                "**Reviewed commit:** Preview is the default. The Owner approves the commit. "
                "The digest is supplied separately. It never pushes."
            ),
        ):
            self.assertIn(expected, out)

    def test_tools_are_listed_with_usage_from_their_docstrings(self) -> None:
        out = self.arch_handoff()
        self.assertIn("(implemented; opt-in, agents are not forced to use them)", out)
        self.assertIn(
            "**check-docs.py:** Synthetic check-docs tool (docs/WORKFLOW.md §4). — "
            "`python3 -B scripts/check-docs.py FIRST` | `second SECOND` | "
            "`--third-option CONTINUED` _(docstring)_",
            out,
        )
        for name in APPROVED_NAMES:
            self.assertIn(f"**{name}.py:**", out)
        self.assertNotIn("More text that is not extracted", out)
        (self.root / "scripts/check-docs.py").write_text("x = 1\n")
        broken = self.arch_handoff()
        self.assertIn(
            "**check-docs.py:** UNKNOWN — no summary and usage in scripts/check-docs.py",
            broken,
        )
        self.assertRegex(broken, r"Coverage:\*\* PARTIAL — UNKNOWN: .*check-docs.py")

    def test_every_real_tool_task_protocol_and_rule_is_recovered_from_the_repository(
        self,
    ) -> None:
        done = subprocess.run(
            [sys.executable, "-B", str(SCRIPT), "--target", "architect"],
            cwd=REPO,
            capture_output=True,
            text=True,
            check=False,
            env=ENV,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        out = done.stdout
        stable = out.split("## Dynamic context")[0]
        for tool in (
            "check-docs",
            "check-scope",
            "commit-reviewed",
            "context-state",
            "create-task",
            "session-recovery",
            "validate",
        ):
            self.assertIn(f"**{tool}.py:**", stable)
        for expected in (
            "Objective → Scope → Delta → Constraints → Acceptance Criteria → Validation",
            "`Model: <simple | standard | complex>`",
            "last line `END OF TASK`",
            "**Route Fable:** only with the developer's explicit approval",
            "ChatGPT acts as Architect and Engineering Mentor.",
            "never infer approval",
            "`--commit`",
            "a passing preview never implies approval",
            "The digest is supplied separately",
            "**Long-paste limitation:**",
            "**Task delivery:** `python3 -B scripts/create-task.py`",
            "B Awareness",
            "P Practical",
            "D Design",
        ):
            self.assertIn(expected, stable)
        self.assertNotIn("UNKNOWN —", stable)
        self.assertIn("Dynamic context", out)

    def test_missing_canonical_evidence_makes_coverage_partial(self) -> None:
        cases = {
            "architecture": ("docs/ARCHITECTURE.md", None, "Architecture drivers"),
            "standards": (
                "docs/ENGINEERING_STANDARDS.md",
                None,
                "Engineering principles",
            ),
            "template": ("docs/templates/TASK.md", None, "Task format"),
            "constraints section": (
                "docs/ARCHITECTURE.md",
                ARCHITECTURE_DOC.replace(
                    "### 1.4 Approved architectural constraints", "### 1.4 Renamed"
                ),
                "Approved architectural constraints",
            ),
            "reviewed commit bullet": (
                "docs/AI_ENGINEERING_WORKFLOW.md",
                WORKFLOW.replace("**Reviewed commit (opt-in).**", "**Renamed.**"),
                "Reviewed commit",
            ),
            "routes": (
                "docs/AI_ENGINEERING_WORKFLOW.md",
                WORKFLOW.replace("**Fable:**", "**Other:**"),
                "Route Fable",
            ),
            "collaboration rules": (
                "docs/AI_ENGINEERING_WORKFLOW.md",
                WORKFLOW.replace("### Collaboration rules", "### Other rules"),
                "Collaboration rules",
            ),
            "depth table": (
                "docs/LEARNING_ROADMAP.md",
                LEARNING.replace("| **D** | Design | Justify. |\n", "")
                .replace("| **B** | Awareness | Explain. |\n", "")
                .replace("| **P** | Practical | Implement. |\n", ""),
                "Depth levels",
            ),
        }
        for label, (path, content, unknown) in cases.items():
            with self.subTest(label):
                original = (self.root / path).read_text()
                if content is None:
                    (self.root / path).unlink()
                else:
                    self.write(path, content)
                out = self.arch_handoff()
                self.assertIn(f"- **{unknown}", out)
                self.assertRegex(
                    out, rf"Coverage:\*\* PARTIAL — UNKNOWN: .*{unknown.split(' (')[0]}"
                )
                self.assertIn("UNKNOWN —", out)
                self.write(path, original)
        # the Claude target does not need the Architect-only sources
        for path in (
            "docs/ARCHITECTURE.md",
            "docs/ENGINEERING_STANDARDS.md",
            "docs/templates/TASK.md",
        ):
            (self.root / path).unlink()
        self.assertIn(
            "Coverage:** PARTIAL — UNKNOWN: Upstream",
            self.handoff(),
        )

    def test_regression_d014_style_decisions_are_complete_and_cuts_are_reported(
        self,
    ) -> None:
        long_decision = (
            "OPT-14 is approved for feasibility research and architecture analysis of a "
            "Deterministic Task Runner. Task Runner implementation requires separate approval. "
            "OPT-15 to OPT-18 are provisional implementation, context management, validation and "
            "measurement steps. OPT-19 is the proposed final setup validation. Final marker."
        )
        self.assertGreater(len(long_decision), 300)
        self.write(
            ".local/SESSION_DELTA.md",
            "# Session delta\n\n"
            + delta_entry("D-014", "Optimization roadmap", long_decision),
        )
        for out in (self.handoff(), self.arch_handoff()):
            self.assertIn(long_decision, out)
            self.assertNotIn("[truncated", out)
            self.assertNotRegex(out, r"Coverage:\*\* PARTIAL.*text cut")
        # a field that does exceed its display limit is cut visibly and coverage says so
        self.write(
            "docs/PROJECT_STATUS.md",
            STATUS.replace(
                "Stage 9 — Synthetic Stage: in progress", "Stage 9 — " + "Long " * 80
            ),
        )
        out = self.handoff()
        self.assertIn("[truncated; read the source]", out)
        self.assertRegex(out, r"Coverage:\*\* PARTIAL — .*text cut: Current stage")

    def test_target_specific_word_budgets(self) -> None:
        module = self.load_fixture_module()
        text = "w " * 1500
        _, warning = module.size_report(text)  # type: ignore[attr-defined]
        self.assertIn("1500 words exceeds the claude soft budget of 1000", warning)
        _, warning = module.size_report(text, "architect")  # type: ignore[attr-defined]
        self.assertIsNone(warning)
        _, warning = module.size_report("w " * 2001, "architect")  # type: ignore[attr-defined]
        self.assertIn("2001 words exceeds the architect soft budget of 2000", warning)
        self.assertIn("never dropped", warning)
        code, out, err = self.arch()
        self.assertEqual(code, 0)
        self.assertIn(
            f"{len(out.split())} words (whitespace-separated, not tokens)", err
        )
        self.assertNotIn(
            "WARNING", err
        )  # short output is not padded and under both budgets
        self.assertLess(len(out.split()), 2000)  # small input, small output: not padded

    def test_architect_freshness_covers_its_additional_sources(self) -> None:
        old = self.fingerprint(self.arch_handoff())
        self.assertEqual(self.arch("--check", old)[0], 0)
        self.assertEqual(
            self.cli("--check", old)[0], 1
        )  # wrong target is never CURRENT
        changes = {
            "docs/ARCHITECTURE.md": ARCHITECTURE_DOC.replace(
                "Synthetic isolation", "Changed isolation"
            ),
            "docs/ENGINEERING_STANDARDS.md": STANDARDS_DOC.replace(
                "Synthetic honesty", "Changed honesty"
            ),
            "docs/templates/TASK.md": TASK_DOC.replace("Preamble text.", "Other text."),
            "scripts/check-docs.py": TOOL_WRAPPED.replace("More text", "Changed text"),
        }
        for path, content in changes.items():
            with self.subTest(path):
                original = (self.root / path).read_text()
                self.write(path, content)
                self.assertEqual(self.arch("--check", old)[0], 1, path)
                self.write(path, original)
                self.assertEqual(self.arch("--check", old)[0], 0, path)
        extra = self.root / "scripts/experimental.py"
        extra.write_text("x = 1\n")  # untracked: the Git fingerprint still sees it
        self.assertEqual(self.arch("--check", old)[0], 1)
        extra.unlink()

    def test_architect_sources_are_hashed_explicitly_not_only_via_git(self) -> None:
        paths = [
            "docs/ARCHITECTURE.md",
            "docs/ENGINEERING_STANDARDS.md",
            "docs/templates/TASK.md",
            "scripts/check-docs.py",
        ]
        for path in paths:  # Git no longer reports edits to these files
            self.git("update-index", "--assume-unchanged", path)
        architect = self.fingerprint(self.arch_handoff())
        claude = self.fingerprint(self.handoff())
        for path in paths:
            with self.subTest(path):
                original = (self.root / path).read_text()
                (self.root / path).write_text(
                    original + "\nChanged without Git noticing.\n"
                )
                self.assertEqual(self.git("diff", "HEAD", "--", path), "")
                self.assertEqual(self.arch("--check", architect)[0], 1, path)
                self.assertEqual(self.cli("--check", claude)[0], 0, path)
                (self.root / path).write_text(original)
                self.assertEqual(self.arch("--check", architect)[0], 0, path)

    def test_ignored_additional_scripts_cannot_inject_portable_content(self) -> None:
        self.write(
            ".gitignore", "/.local/\n/scripts/ignored-tool.py\n/scripts/validate.py\n"
        )
        claude, architect = (
            self.fingerprint(self.handoff()),
            self.fingerprint(self.arch_handoff()),
        )
        self.assertNotEqual(claude, architect)
        extra = self.root / "scripts/ignored-tool.py"  # ignored and not approved
        extra.write_text(
            TOOL_WRAPPED.replace("check-docs", "ignored-tool").replace(
                "Synthetic", "INJECTED"
            )
        )
        self.assertEqual(self.cli("--check", claude)[0], 0)
        self.assertEqual(self.arch("--check", architect)[0], 0)  # not an input at all
        out = self.arch_handoff()
        self.assertNotIn("ignored-tool", out)
        self.assertNotIn("INJECTED", out)
        # an ignored file with an approved name is not evidence either
        self.git("rm", "-q", "--cached", "scripts/validate.py")
        (self.root / "scripts/validate.py").write_text(
            stub_tool("validate").replace("Synthetic", "INJECTED")
        )
        out = self.arch_handoff()
        self.assertNotIn("INJECTED", out)
        self.assertIn(
            "**validate.py:** UNKNOWN — required tool scripts/validate.py is missing, unreadable or ignored by Git",
            out,
        )
        self.assertRegex(out, r"Coverage:\*\* PARTIAL — UNKNOWN: .*validate.py")

    def test_architect_target_keeps_output_path_and_approval_restrictions(self) -> None:
        self.write("docs/PROJECT_STATUS.md", STATUS)
        for bad in (
            "../x.md",
            ".local/other.md",
            "docs/SESSION_RECOVERY.md",
            ".local/sub/SESSION_RECOVERY.md",
        ):
            self.assertEqual(self.arch("--output", bad)[0], 2, bad)
        self.assertEqual(self.arch("--output", ".local/SESSION_RECOVERY-ARCH.md")[0], 0)
        code, _, err = self.arch("--output", ".local/SESSION_RECOVERY-ARCH.md")
        self.assertEqual(code, 2)
        self.assertIn("refusing to overwrite", err)
        self.write(".gitignore", "/.local/other/\n")
        self.assertEqual(
            self.arch("--output", ".local/SESSION_RECOVERY-ARCH2.md")[0], 2
        )
        self.write(".gitignore", "/.local/\n")
        self.write(
            ".local/SESSION_DELTA.md",
            "# Session delta\n\n"
            + delta_entry("D-001", "Working constraint", "Keep one root."),
        )
        out = self.arch_handoff()
        self.assertIn("never grant Git, execution or security permissions", out)
        self.assertIn("**Approvals:** never infer approval", out)
        self.assertNotIn("push is authorized", out.replace("no push is authorized", ""))

    # --- OPT-13C1: approved tools and template validation -----------------------------------

    def test_each_required_tool_missing_or_unreadable_is_reported(self) -> None:
        for name in APPROVED_NAMES:
            if name == "session-recovery":
                continue  # the script that is running cannot be removed
            with self.subTest(name):
                path = self.root / f"scripts/{name}.py"
                original = path.read_text()
                path.unlink()
                out = self.arch_handoff()
                self.assertIn(
                    f"**{name}.py:** UNKNOWN — required tool scripts/{name}.py is missing, "
                    "unreadable or ignored by Git",
                    out,
                )
                self.assertRegex(out, rf"Coverage:\*\* PARTIAL — UNKNOWN: .*{name}.py")
                for other in APPROVED_NAMES:
                    if other != name:
                        self.assertNotIn(f"**{other}.py:** UNKNOWN", out)
                path.write_bytes(b"\xff\xfe not UTF-8\n")  # unreadable as text
                self.assertRegex(
                    self.arch_handoff(),
                    rf"Coverage:\*\* PARTIAL — UNKNOWN: .*{name}.py",
                )
                path.unlink()
                path.symlink_to(self.root / "docs/templates/TASK.md")  # not evidence
                self.assertIn(
                    f"**{name}.py:** UNKNOWN — required tool", self.arch_handoff()
                )
                path.unlink()
                path.write_text(original)
        self.assertNotIn(
            "UNKNOWN —", self.arch_handoff().split("## Dynamic context")[0]
        )

    def test_only_approved_tools_are_represented(self) -> None:
        (self.root / "scripts/experimental.py").write_text(
            TOOL_WRAPPED.replace("check-docs", "experimental")
        )
        self.git("add", "scripts/experimental.py")
        out = self.arch_handoff()
        self.assertNotIn("experimental", out)
        listed = re.findall(r"^- \*\*([a-z-]+\.py):\*\*", out, re.MULTILINE)
        self.assertEqual(sorted(listed), sorted(f"{n}.py" for n in APPROVED_NAMES))
        self.assertEqual(self.cli()[1].count("experimental"), 0)

    def test_malformed_task_templates_make_coverage_partial(self) -> None:
        sections = [
            "Objective",
            "Scope",
            "Delta",
            "Constraints",
            "Acceptance Criteria",
            "Validation",
        ]
        cases = {
            "missing section": TASK_DOC.replace("## Delta\n\nx\n\n", ""),
            "reordered sections": TASK_DOC.replace(
                "## Scope\n\nx\n\n## Delta", "## Delta\n\nx\n\n## Scope"
            ),
            "duplicate section": TASK_DOC.replace(
                "## Delta", "## Scope\n\nx\n\n## Delta"
            ),
            "extra section": TASK_DOC.replace(
                "## Validation", "## Notes\n\nx\n\n## Validation"
            ),
            "empty section": TASK_DOC.replace("## Delta\n\nx", "## Delta\n\n"),
            "no end marker": TASK_DOC.replace("END OF TASK\n", ""),
            "text after end marker": TASK_DOC + "\ntrailing\n",
            "no model line": TASK_DOC.replace(
                "Model: <simple | standard | complex>\n", ""
            ),
            "fixed model": TASK_DOC.replace(
                "<simple | standard | complex>", "standard"
            ),
            "two model lines": TASK_DOC.replace(
                "Preamble text.", "Model: <simple | standard | complex>"
            ),
            "altered header": TASK_DOC.replace(
                "# <ID> — <title>", "# Task <ID> — <title>"
            ),
            "filled header": TASK_DOC.replace("# <ID> — <title>", "# OPT-1 — Real"),
            "unclosed fence": TASK_DOC.replace("Preamble text.", "```\ncode"),
            "empty file": "",
        }
        for label, content in cases.items():
            with self.subTest(label):
                self.write("docs/templates/TASK.md", content)
                out = self.arch_handoff()
                self.assertIn("- **Task format:** UNKNOWN — template invalid:", out)
                self.assertIn("NEEDS CONFIRMATION", out)
                self.assertRegex(out, r"Coverage:\*\* PARTIAL — UNKNOWN: .*Task format")
                self.assertNotIn("sections in order:", out)
        del sections
        self.write("docs/templates/TASK.md", TASK_DOC)
        self.assertNotRegex(
            self.arch_handoff(), r"Coverage:\*\* PARTIAL — UNKNOWN: .*Task format"
        )

    def test_a_valid_template_with_code_fences_stays_complete(self) -> None:
        fenced = TASK_DOC.replace(
            "Preamble text.", "```\n## Not a section\nEND OF TASK\n```"
        )
        self.write("docs/templates/TASK.md", fenced)
        out = self.arch_handoff()
        self.assertIn("sections in order: Objective → Scope → Delta", out)
        self.assertNotRegex(out, r"Coverage:\*\* PARTIAL — UNKNOWN: .*Task format")

    def test_the_template_cannot_be_validated_without_the_task_parser(self) -> None:
        (self.root / "scripts/create-task.py").unlink()
        out = self.arch_handoff()
        self.assertIn(
            "scripts/create-task.py is unavailable, so the template cannot be validated",
            out,
        )
        self.assertRegex(out, r"Coverage:\*\* PARTIAL — UNKNOWN: .*Task format")
        self.assertIn("**create-task.py:** UNKNOWN", out)

    def test_claude_target_is_unaffected_by_the_tool_set_and_template(self) -> None:
        before = self.handoff()
        (self.root / "scripts/validate.py").unlink()
        self.write("docs/templates/TASK.md", "broken\n")
        self.assertEqual(
            self.handoff().split("Input fingerprint")[0].count("UNKNOWN"), 0
        )
        self.assertEqual(
            re.search(r"Coverage:\*\* (.*)", self.handoff()).group(1),  # type: ignore[union-attr]
            re.search(r"Coverage:\*\* (.*)", before).group(1),  # type: ignore[union-attr]
        )

    # --- OPT-13C2: context reuse rules --------------------------------------------------------

    def test_context_reuse_rules_are_extracted_from_workflow_section_2(self) -> None:
        out = self.arch_handoff()
        self.assertIn("### Context reuse (Workflow §2)", out)
        for expected in (
            "**Reuse:** Answer from context when the source is unchanged. Do not resend it. Check before relying.",
            "**Deltas:** Load a trustworthy delta or reload sections. Git diff is not a delta.",
            "**Context loss and hashes:** A matching hash proves the bytes are unchanged; it does not restore lost content. Re-read only what is needed.",
            "**Validation reuse:** Reuse a result only when inputs are unchanged.",
            "**Freshness checks:** An observation is bound to one path. Committed version: Git compares revisions. Dirty file: compare the SHA-256 of the exact bytes. Unknown inputs are never treated as unchanged.",
            "**Hashes versus available context:** The CLI compares bytes only. It cannot know what the model remembers.",
        ):
            self.assertIn(expected, out)
        self.assertNotRegex(
            out, r"Coverage:\*\* PARTIAL — UNKNOWN: .*(Reuse|Deltas|Freshness)"
        )
        self.assertNotIn("Context reuse", self.handoff())  # Claude target unchanged

    def test_rewording_workflow_section_2_changes_the_handoff_not_the_code(
        self,
    ) -> None:
        self.write(
            "docs/AI_ENGINEERING_WORKFLOW.md",
            WORKFLOW.replace(
                "Answer from context when the source is unchanged.",
                "Use what you already have when nothing changed.",
            ),
        )
        out = self.arch_handoff()
        self.assertIn("**Reuse:** Use what you already have when nothing changed.", out)
        self.assertNotIn("Answer from context when the source is unchanged", out)
        self.assertNotIn("Answer from context", SCRIPT.read_text())

    def test_missing_context_reuse_evidence_makes_coverage_partial(self) -> None:
        cases = {
            "reuse": ("**Reuse.**", "**Renamed.**", "Reuse"),
            "deltas": ("**Deltas.**", "**Renamed.**", "Deltas"),
            "context loss": (
                "**Context loss.**",
                "**Renamed.**",
                "Context loss and hashes",
            ),
            "validation reuse": (
                "**Validation reuse.**",
                "**Renamed.**",
                "Validation reuse",
            ),
            "freshness": (
                "**Freshness.** An observation",
                "**Renamed.** An observation",
                "Freshness checks",
            ),
            "cli statement": (
                "The CLI compares bytes only.",
                "The CLI does something.",
                "Hashes versus available context",
            ),
        }
        for label, (old, new, unknown) in cases.items():
            with self.subTest(label):
                self.write(
                    "docs/AI_ENGINEERING_WORKFLOW.md", WORKFLOW.replace(old, new)
                )
                out = self.arch_handoff()
                self.assertIn(f"- **{unknown}:** UNKNOWN —", out)
                reason = (
                    "no statement of what the freshness CLI can and cannot know"
                    if label == "cli statement"
                    else "bullet in the workflow's context section"
                )
                self.assertIn(reason, out)
                self.assertRegex(out, rf"Coverage:\*\* PARTIAL — UNKNOWN: .*{unknown}")
                self.assertIn("NEEDS CONFIRMATION", out)
        self.write(
            "docs/AI_ENGINEERING_WORKFLOW.md",
            WORKFLOW.replace("## 2. Context", "## 2. Renamed"),
        )
        out = self.arch_handoff()
        for name in (
            "Reuse",
            "Deltas",
            "Context loss and hashes",
            "Validation reuse",
            "Freshness checks",
            "Hashes versus available context",
        ):
            self.assertIn(f"- **{name}:** UNKNOWN —", out)

    def test_context_reuse_rules_are_recovered_from_the_real_workflow(self) -> None:
        done = subprocess.run(
            [sys.executable, "-B", str(SCRIPT), "--target", "architect"],
            cwd=REPO,
            capture_output=True,
            text=True,
            check=False,
            env=ENV,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        section_text = done.stdout.split("### Context reuse (Workflow §2)")[1].split(
            "###"
        )[0]
        for expected in (
            "Answer from context already in the session when its source is unchanged.",
            "Do not resend unchanged content.",
            "compare the SHA-256 of the exact bytes at the last trusted read with the current bytes",
            "never treated as unchanged",
            "load a trustworthy delta plus the content it depends on",
            "A matching hash proves the bytes are unchanged; it does not restore content that left the context",
            "Re-read only the sections still needed.",
            "Reuse an earlier check result only when its inputs, environment and gate policy are unchanged",
            "It cannot know what the model still remembers",
        ):
            self.assertIn(expected, section_text)
        self.assertNotIn("UNKNOWN —", section_text)


if __name__ == "__main__":
    unittest.main(verbosity=1)
