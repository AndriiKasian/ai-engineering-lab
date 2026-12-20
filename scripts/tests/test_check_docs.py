"""Tests for scripts/check-docs.py (real CLI calls on synthetic repositories).

Each test builds a small Git repository under .local/validation/OPT-03/, copies
the validator into its scripts/ directory and runs it there, so the real
documentation is never read or changed.

    python3 -B scripts/tests/test_check_docs.py
"""

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "check-docs.py"
FIXTURES = REPO / ".local" / "validation" / "OPT-03"
GIT_ENV = {
    **os.environ,
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
}

INDEX_HEADER = (
    "| ID | Decision or pattern | Status | Authoritative record | Dependents "
    "| Block | Primary evidence |\n|---|---|---|---|---|---|---|\n"
)


def row(decision_id: str, record: str, dependents: str = "—") -> str:
    return f"| {decision_id} | Something | Implemented | {record} | {dependents} | 1.1 | — |\n"


VALID = {
    "README.md": (
        "# Project\n\n"
        "See [overview](docs/OVERVIEW.md#scope-and-limits), "
        "[repeat](docs/OVERVIEW.md#notes-1), [spaces](<docs/my notes.md>), "
        "[encoded](docs/my%20notes.md#top), [self](#project) and "
        "[external](https://example.invalid/x.md#nope).\n\n"
        "```md\n[fenced, not checked](missing.md)\n```\n\n"
        "Inline `[code](missing.md)` is not checked either.\n"
    ),
    "CLAUDE.md": "# Instructions\n",
    "docs/OVERVIEW.md": (
        "# Overview\n\n## Scope and limits\n\n## Notes\n\n## Notes\n\n"
        "## 7.2 Gates — `ci.yml` and [links](../README.md)\n\n"
        '<a id="custom-target"></a>\n\n'
        "Back to [readme](../README.md), [gates](#72-gates--ciyml-and-links), "
        "[custom](#custom-target), [index](adr/DECISION_INDEX.md#index), "
        "[mail](mailto:someone@example.invalid), ![alt](img.png).\n"
    ),
    "docs/img.png": "png",
    "docs/my notes.md": "# Top\n",
    "docs/adr/0001-first.md": "# ADR-0001\n\n## Decision\n",
    "docs/adr/DECISION_INDEX.md": (
        "# Decision Index\n\n## Index\n\n### Group\n\n"
        + INDEX_HEADER
        + row("DI-01", "[ADR-0001](0001-first.md#decision)", "CLAUDE.md")
        + row("DI-02", "[ADR-0001](0001-first.md)", "DI-01 (repeat reference)")
    ),
}


class CheckDocsTest(unittest.TestCase):
    def setUp(self) -> None:
        current = REPO
        for part in FIXTURES.relative_to(REPO).parts:
            current /= part
            if current.is_symlink():
                raise RuntimeError(f"refusing symlinked fixture parent: {current}")
            current.mkdir(exist_ok=True)
        self.root = Path(tempfile.mkdtemp(prefix="fixture-", dir=FIXTURES))
        self.git("init", "-q")
        (self.root / "scripts").mkdir()
        shutil.copy2(SCRIPT, self.root / "scripts" / "check-docs.py")
        self.write(".gitignore", "/private/\n")
        for rel, text in VALID.items():
            self.write(rel, text)
        self.git("add", "-A")
        self.git(
            "-c", "user.name=t", "-c", "user.email=t@t.invalid", "commit", "-qm", "v"
        )

    def tearDown(self) -> None:
        shutil.rmtree(self.root)

    def git(self, *args: str) -> str:
        done = subprocess.run(
            ["git", "-C", str(self.root), *args],
            capture_output=True,
            text=True,
            check=True,
            env=GIT_ENV,
        )
        return done.stdout

    def write(self, rel: str, text: str) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def append(self, rel: str, text: str) -> None:
        with (self.root / rel).open("a") as handle:
            handle.write(text)

    def cli(self) -> tuple[int, list[str]]:
        done = subprocess.run(
            [sys.executable, "-B", str(self.root / "scripts" / "check-docs.py")],
            cwd=self.root,
            capture_output=True,
            text=True,
            check=False,
            env=GIT_ENV,
        )
        return done.returncode, (done.stdout + done.stderr).splitlines()

    def tree_digest(self) -> str:
        sha = hashlib.sha256()
        for path in sorted(self.root.rglob("*")):
            if ".git" in path.relative_to(self.root).parts:
                continue
            sha.update(str(path.relative_to(self.root)).encode())
            if path.is_file() and not path.is_symlink():
                sha.update(path.read_bytes())
        return sha.hexdigest()

    def expect(self, code: int, *lines: str) -> list[str]:
        actual_code, output = self.cli()
        self.assertEqual(actual_code, code, output)
        for line in lines:
            self.assertIn(line, output)
        return output

    # --- passing fixture --------------------------------------------------------

    def test_valid_fixture_passes_repeatably_and_read_only(self) -> None:
        before = (self.tree_digest(), self.git("status", "--porcelain"))
        first = self.expect(0)
        self.assertEqual(
            first[-1],
            "files 5 · local links 13 · anchor checks 8 · external 2 · decisions 2 "
            "· index references 1 · broken 0 · unverified 0",
        )
        self.assertEqual(self.cli()[1], first)
        self.assertEqual(
            (self.tree_digest(), self.git("status", "--porcelain")), before
        )

    def test_dirty_and_untracked_files_are_checked_ignored_ones_are_not(self) -> None:
        self.append("docs/OVERVIEW.md", "\n[dirty](gone.md)\n")
        self.write("docs/NEW.md", "[untracked](also-gone.md)\n")
        self.write("private/SECRET.md", "[ignored](never-read.md)\n")
        output = self.expect(
            1,
            "docs/OVERVIEW.md:15: BROKEN missing file: gone.md",
            "docs/NEW.md:1: BROKEN missing file: also-gone.md",
        )
        self.assertFalse(any("never-read" in line for line in output))

    # --- broken references ---------------------------------------------------------

    def test_missing_file(self) -> None:
        self.append("README.md", "\n[x](docs/NOPE.md)\n")
        self.expect(1, "README.md:11: BROKEN missing file: docs/NOPE.md")

    def test_broken_anchors_same_and_cross_file(self) -> None:
        self.append("README.md", "\n[a](#nope) [b](docs/OVERVIEW.md#notes-2)\n")
        self.expect(
            1,
            "README.md:11: BROKEN broken anchor: #nope",
            "README.md:11: BROKEN broken anchor: docs/OVERVIEW.md#notes-2",
        )

    def test_unsafe_paths_are_refused(self) -> None:
        outside = self.root.parent / f"{self.root.name}-outside.md"
        outside.write_text("# Outside\n")
        try:
            (self.root / "docs" / "link.md").symlink_to(outside)
            self.append(
                "README.md",
                f"\n[up](../{outside.name}) [link](docs/link.md#outside)\n",
            )
            self.expect(
                1,
                f"README.md:11: BROKEN outside repository: ../{outside.name}",
                "README.md:11: BROKEN missing file: docs/link.md",
                "docs/link.md:0: UNVERIFIED not a plain file, not checked",
            )
        finally:
            outside.unlink()

    # --- Decision Index ----------------------------------------------------------

    def test_duplicate_decision_id(self) -> None:
        self.append("docs/adr/DECISION_INDEX.md", row("DI-01", "[A](0001-first.md)"))
        self.expect(
            1, "docs/adr/DECISION_INDEX.md:11: BROKEN duplicate decision ID: DI-01"
        )

    def test_missing_adr_and_plain_path(self) -> None:
        self.append(
            "docs/adr/DECISION_INDEX.md",
            row("DI-03", "[ADR-0002](0002-missing.md)", "docs/GONE.md"),
        )
        self.expect(
            1,
            "docs/adr/DECISION_INDEX.md:11: BROKEN missing file: 0002-missing.md",
            "docs/adr/DECISION_INDEX.md:11: BROKEN missing file: docs/GONE.md",
        )

    def test_row_without_record_and_malformed_row(self) -> None:
        self.append(
            "docs/adr/DECISION_INDEX.md",
            row("DI-03", "Only prose") + "| DI-04 | too | few |\n",
        )
        self.expect(
            1,
            "docs/adr/DECISION_INDEX.md:11: BROKEN no authoritative record: DI-03",
            "docs/adr/DECISION_INDEX.md:12: BROKEN malformed index row: DI-04",
        )

    def test_empty_malformed_or_missing_index_is_an_error(self) -> None:
        index = "docs/adr/DECISION_INDEX.md"
        self.write(index, "# Decision Index\n\n" + INDEX_HEADER)
        self.expect(2, f"error: {index}: no decision rows found")
        self.write(index, "| ID | Decision |\n|---|---|\n" + row("DI-01", "x"))
        self.expect(2, f"error: {index}:1: index header malformed")
        (self.root / index).unlink()
        self.git("rm", "-q", "--cached", index)
        self.expect(2, f"error: {index} not found")

    def test_nothing_discovered_is_an_error(self) -> None:
        self.git("rm", "-q", "-r", "--cached", "README.md", "docs")
        shutil.rmtree(self.root / "docs")
        (self.root / "README.md").unlink()
        self.expect(2, "error: no Markdown files discovered")

    # --- unsupported constructs ---------------------------------------------------

    def test_regression_plain_index_path_fragment_is_checked(self) -> None:
        self.append(
            "docs/adr/DECISION_INDEX.md",
            row("DI-03", "docs/adr/0001-first.md#missing")
            + row("DI-04", "docs/adr/0001-first.md#decision"),
        )
        output = self.expect(
            1,
            "docs/adr/DECISION_INDEX.md:11: BROKEN broken anchor: "
            "docs/adr/0001-first.md#missing",
        )
        self.assertFalse(any(":12: BROKEN" in line for line in output))

    def test_regression_whitespace_inside_link_destination(self) -> None:
        self.append(
            "README.md",
            "\n[broken]( missing.md ) [ok](  docs/OVERVIEW.md#notes  )\n",
        )
        output = self.expect(1, "README.md:11: BROKEN missing file: missing.md")
        self.assertEqual(sum("BROKEN" in line for line in output), 1)

    def test_regression_html_anchor_in_code_span_is_not_an_anchor(self) -> None:
        self.append(
            "docs/OVERVIEW.md",
            '\nExample: `<a id="fake-target"></a>`\n\n[fake](#fake-target)\n',
        )
        self.expect(1, "docs/OVERVIEW.md:17: BROKEN broken anchor: #fake-target")

    def test_unsupported_constructs_are_unverified(self) -> None:
        self.write("private/HIDDEN.md", "# Hidden\n")
        self.append(
            "README.md",
            "\n[ref][label]\n[label]: docs/OVERVIEW.md\n"
            '<a href="docs/OVERVIEW.md">html</a>\n[root](/docs/OVERVIEW.md)\n'
            "[py](scripts/check-docs.py#L1) [ignored](private/HIDDEN.md#hidden)\n",
        )
        self.expect(
            3,
            "README.md:11: UNVERIFIED reference-style link",
            "README.md:12: UNVERIFIED reference-style link",
            "README.md:13: UNVERIFIED HTML link",
            "README.md:14: UNVERIFIED root-absolute link: /docs/OVERVIEW.md",
            "README.md:15: UNVERIFIED anchor into non-Markdown target: "
            "scripts/check-docs.py#L1",
            "README.md:15: UNVERIFIED anchor into ignored file: private/HIDDEN.md#hidden",
        )


if __name__ == "__main__":
    unittest.main(verbosity=1)
