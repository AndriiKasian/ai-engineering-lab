"""Tests for scripts/check-scope.py (real CLI calls in synthetic Git repositories).

Each test creates a disposable repository under .local/validation/OPT-04/ with
isolated Git settings and hooks disabled, commits a copy of the CLI there and
runs it in that repository. Exported patches are applied forward only in a
separate clone. The real checkout is never changed.

    python3 -B scripts/tests/test_check_scope.py
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "check-scope.py"
FIXTURES = REPO / ".local" / "validation" / "OPT-04"
ENV = {
    **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@t.invalid",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@t.invalid",
}


def plain_dirs(target: Path) -> None:
    current = REPO
    for part in target.relative_to(REPO).parts:
        current /= part
        if current.is_symlink():
            raise RuntimeError(f"refusing symlinked fixture parent: {current}")
        current.mkdir(exist_ok=True)


class CheckScopeTest(unittest.TestCase):
    def setUp(self) -> None:
        plain_dirs(FIXTURES)
        self.root = Path(tempfile.mkdtemp(prefix="fixture-", dir=FIXTURES))
        self.git("init", "-q", "-b", "main")
        self.git("config", "core.hooksPath", os.devnull)
        (self.root / "scripts").mkdir()
        shutil.copy2(SCRIPT, self.root / "scripts" / "check-scope.py")
        files = {
            ".gitignore": ".DS_Store\n/.local/\n/ignored/\n",
            "CLAUDE.md": "# Instructions\n",
            "docs/a.md": "alpha 1111\n",
            "docs/b.md": "beta\n",
            "docs/old name.md": "rename me\n",
            "docs/benchmarks/r.md": "frozen\n",
            "tool.sh": "echo hi\n",
            "dirty.md": "dirty 0000\n",
        }
        for rel, text in files.items():
            self.write(rel, text)
        self.git("add", "-A")
        self.git("commit", "-qm", "base")
        # Prior unrelated work, present before the task starts.
        self.write("dirty.md", "dirty 1111\n")
        self.write("notes untracked.md", "mine\n")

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

    def cli(self, *args: str) -> tuple[int, str]:
        done = subprocess.run(
            [sys.executable, "-B", "scripts/check-scope.py", *args],
            cwd=self.root,
            capture_output=True,
            text=True,
            check=False,
            env=ENV,
        )
        return done.returncode, done.stdout + done.stderr

    def snapshot(self, *paths: str, task: str = "T1") -> None:
        args = [a for p in paths for a in ("--allow", p)]
        code, out = self.cli("snapshot", task, *args)
        self.assertEqual(code, 0, out)

    def expect(self, code: int, *args: str, text: str = "") -> str:
        actual, out = self.cli(*args)
        self.assertEqual(actual, code, out)
        self.assertIn(text, out)
        return out

    def reviews(self) -> list[str]:
        directory = self.root / ".local" / "reviews"
        return sorted(p.name for p in directory.iterdir()) if directory.exists() else []

    def apply_forward(self, task: str = "T1") -> Path:
        """Apply the export to a fresh clone of the base and return the clone."""
        clone = Path(tempfile.mkdtemp(prefix="clone-", dir=FIXTURES))
        self.addCleanup(shutil.rmtree, clone)
        self.git("clone", "-q", str(self.root), str(clone), cwd=FIXTURES)
        patch = self.root / ".local" / "reviews" / f"{task}.diff"
        self.git("apply", str(patch), cwd=clone)
        return clone

    # --- successful exports ------------------------------------------------------

    def test_edit_and_new_file_with_spaces_export_exactly(self) -> None:
        self.snapshot("docs/a.md", "docs/new file.md")
        self.write("docs/a.md", "alpha 2222\nno final newline")
        self.write("docs/new file.md", "fresh\n")
        self.expect(0, "verify", "T1", text="OK T1: 2 allowed paths changed")
        self.expect(0, "export", "T1", text="EXPORTED T1: 2 paths")
        patch = (self.root / ".local/reviews/T1.diff").read_text()
        self.assertNotIn("dirty", patch)
        self.assertNotIn("notes untracked", patch)
        clone = self.apply_forward()
        for rel in ("docs/a.md", "docs/new file.md"):
            self.assertEqual((clone / rel).read_bytes(), (self.root / rel).read_bytes())
        self.assertEqual(self.reviews(), ["T1.diff"])

    def test_deletion_rename_and_mode_change_export(self) -> None:
        self.snapshot("docs/b.md", "docs/old name.md", "docs/new name.md", "tool.sh")
        (self.root / "docs/b.md").unlink()
        (self.root / "docs/old name.md").rename(self.root / "docs/new name.md")
        (self.root / "tool.sh").chmod(0o755)
        self.expect(0, "export", "T1", text="EXPORTED T1: 4 paths")
        clone = self.apply_forward()
        self.assertFalse((clone / "docs/b.md").exists())
        self.assertFalse((clone / "docs/old name.md").exists())
        self.assertEqual((clone / "docs/new name.md").read_text(), "rename me\n")
        self.assertTrue(os.access(clone / "tool.sh", os.X_OK))

    def test_ignored_finder_metadata_is_not_inventoried(self) -> None:
        self.snapshot("docs/a.md")
        self.write(".DS_Store", "finder")
        self.write("docs/.DS_Store", "finder")
        self.write("docs/a.md", "alpha 2222\n")
        self.expect(0, "verify", "T1")

    # --- detected drift ------------------------------------------------------------

    def test_second_same_length_edit_of_prior_dirty_file_is_detected(self) -> None:
        self.snapshot("docs/a.md")
        status = self.git("status", "--porcelain")
        self.write("dirty.md", "dirty 2222\n")
        self.assertEqual(self.git("status", "--porcelain"), status)
        self.expect(1, "verify", "T1", text="UNEXPECTED edited")
        self.write("docs/a.md", "alpha 2222\n")
        self.expect(1, "export", "T1", text="nothing exported")
        self.assertEqual(self.reviews(), [])

    def test_unexpected_addition_and_deletion(self) -> None:
        self.snapshot("docs/a.md")
        self.write("docs/surprise.md", "x\n")
        (self.root / "docs/b.md").unlink()
        (self.root / "notes untracked.md").unlink()
        out = self.expect(1, "verify", "T1")
        self.assertIn("UNEXPECTED changed (was clean): docs/surprise.md", out)
        self.assertIn("UNEXPECTED deleted: docs/b.md", out)
        self.assertIn("UNEXPECTED removed or reverted: notes untracked.md", out)

    def test_unexpected_mode_change_and_rename(self) -> None:
        self.snapshot("docs/a.md")
        (self.root / "tool.sh").chmod(0o755)
        (self.root / "docs/b.md").rename(self.root / "docs/c.md")
        out = self.expect(1, "verify", "T1")
        self.assertIn("tool.sh", out)
        self.assertIn("UNEXPECTED deleted: docs/b.md", out)
        self.assertIn("UNEXPECTED changed (was clean): docs/c.md", out)

    def test_staged_drift_even_of_allowed_paths(self) -> None:
        self.snapshot("docs/a.md")
        self.write("docs/a.md", "alpha 2222\n")
        self.git("add", "docs/a.md")
        self.expect(1, "verify", "T1", text="UNEXPECTED index changed")
        self.expect(1, "export", "T1")
        self.assertEqual(self.reviews(), [])

    def test_baseline_drift_head_and_branch(self) -> None:
        self.snapshot("docs/a.md")
        self.git("commit", "-q", "--allow-empty", "-m", "moved")
        self.expect(1, "verify", "T1", text="UNEXPECTED head changed")
        self.snapshot("docs/a.md", task="T2")
        self.git("checkout", "-q", "-b", "other")
        self.expect(1, "verify", "T2", text="UNEXPECTED branch changed")

    # --- refused snapshots ---------------------------------------------------------

    def test_overlapping_prior_changes_are_refused(self) -> None:
        self.write("docs/staged.md", "s\n")
        self.git("add", "docs/staged.md")
        for path in ("dirty.md", "notes untracked.md", "docs/staged.md"):
            self.expect(2, "snapshot", "T1", "--allow", path, text="already changed")
        self.assertFalse((self.root / ".local/scope/T1").exists())

    def test_protected_unsafe_and_ignored_paths_are_refused(self) -> None:
        self.write("ignored/x.md", "i\n")
        for path in [
            "CLAUDE.md",
            "docs/benchmarks/r.md",
            ".local/x.md",
            ".git/config",
            "app/.env",
            "app/.env.local",
            "keys/server.pem",
            "ignored/x.md",
            "docs/*.md",
            "../outside.md",
            "/abs.md",
            "docs/./a.md",
            "docs/",
            "docs",
        ]:
            self.expect(2, "snapshot", "T1", "--allow", path)
        self.expect(2, "snapshot", "T1")
        self.expect(2, "snapshot", "../x", "--allow", "docs/a.md")
        self.expect(2, "snapshot", "T1", "--allow", "docs/a.md", "--allow", "docs/a.md")

    def test_state_paths_must_be_ignored(self) -> None:
        self.write(".gitignore", ".DS_Store\n")
        self.expect(2, "snapshot", "T1", "--allow", "docs/a.md", text="not ignored")
        self.assertFalse((self.root / ".local").exists())

    def test_symlinks_are_refused(self) -> None:
        (self.root / "linked").symlink_to(self.root / "docs")
        (self.root / "docs/link.md").symlink_to("a.md")
        self.expect(2, "snapshot", "T1", "--allow", "linked/a.md", text="symlinked")
        self.expect(2, "snapshot", "T1", "--allow", "docs/link.md")
        (self.root / "linked").unlink()
        (self.root / "docs/link.md").unlink()
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        (self.root / ".local").mkdir()
        (self.root / ".local/scope").symlink_to(elsewhere)
        self.expect(2, "snapshot", "T1", "--allow", "docs/a.md")
        self.assertEqual(list(elsewhere.iterdir()), [])
        (self.root / ".local/scope").unlink()
        self.snapshot("docs/a.md")
        self.write("docs/a.md", "alpha 2222\n")
        (self.root / ".local/reviews").symlink_to(elsewhere)
        self.expect(6, "export", "T1", text="unsafe review directory")
        self.assertEqual(list(elsewhere.iterdir()), [])

    # --- state and export integrity ------------------------------------------------

    def test_missing_malformed_and_tampered_snapshots(self) -> None:
        self.expect(3, "verify", "T1")
        self.snapshot("docs/a.md")
        path = self.root / ".local/scope/T1/snapshot.json"
        original = path.read_bytes()
        self.expect(2, "snapshot", "T1", "--allow", "docs/b.md", text="already exists")
        self.assertEqual(path.read_bytes(), original)
        path.chmod(0o600)
        for corrupt in (b"{not json", b"[]", json.dumps({"format": 1}).encode()):
            path.write_bytes(corrupt)
            self.expect(4, "verify", "T1")
            self.expect(4, "export", "T1")
        data = json.loads(original)
        data["allow"] = ["CLAUDE.md"]
        path.write_text(json.dumps(data))
        self.expect(4, "verify", "T1", text="allowlist invalid")
        self.assertEqual(self.reviews(), [])

    def test_empty_export_collision_and_unsupported_content(self) -> None:
        self.snapshot("docs/a.md", "docs/bin.dat", "docs/ws.md")
        self.expect(6, "export", "T1", text="no allowed changes")
        self.write("docs/a.md", "alpha 2222\n")
        reviews = self.root / ".local/reviews"
        reviews.mkdir()
        (reviews / "T1.diff").write_text("earlier export\n")
        self.expect(6, "export", "T1", text="refusing to overwrite")
        self.assertEqual((reviews / "T1.diff").read_text(), "earlier export\n")
        self.expect(0, "export", "T1", "--name", "T1-v2.diff")
        self.expect(2, "export", "T1", "--name", "../x.diff")
        (self.root / "docs/bin.dat").write_bytes(b"\x00\x01binary")
        self.expect(6, "export", "T1", "--name", "T1-v3.diff", text="binary")
        (self.root / "docs/bin.dat").unlink()
        self.write("docs/ws.md", "trailing space \n")
        self.expect(6, "export", "T1", "--name", "T1-v3.diff", text="whitespace")
        self.assertEqual(self.reviews(), ["T1-v2.diff", "T1.diff"])

    # --- regressions (OPT-04 review) -----------------------------------------------

    def test_regression_inconsistent_snapshots_are_corrupt(self) -> None:
        self.snapshot("docs/a.md")
        path = self.root / ".local/scope/T1/snapshot.json"
        original = json.loads(path.read_bytes())
        path.chmod(0o600)
        self.write("docs/a.md", "alpha 2222\n")
        digest = "0" * 64
        variants: dict[str, dict[str, Any]] = {
            "empty allowlist": {"allow": []},
            "duplicate allowlist": {"allow": ["docs/a.md", "docs/a.md"]},
            "overlap": {"paths": {**original["paths"], "docs/a.md": f"644 {digest}"}},
            "bad fingerprint": {"paths": {"dirty.md": "644 nothex"}},
            "unsafe inventory path": {"paths": {"../x": f"644 {digest}"}},
            "fingerprint type": {"paths": {"dirty.md": 644}},
            "head format": {"head": "HEAD"},
            "branch format": {"branch": "main"},
            "index format": {"index": 1},
            "format type": {"format": True},
            "allow type": {"allow": "docs/a.md"},
        }
        for label, change in variants.items():
            path.write_text(json.dumps({**original, **change}))
            self.expect(4, "verify", "T1")
            self.expect(4, "export", "T1")
            self.assertEqual(self.reviews(), [], label)

    def test_regression_core_filemode_false_is_refused(self) -> None:
        self.git("config", "core.fileMode", "false")
        self.expect(2, "snapshot", "T1", "--allow", "docs/a.md", text="core.fileMode")
        self.git("config", "core.fileMode", "true")
        self.snapshot("docs/a.md")
        self.write("docs/a.md", "alpha 2222\n")
        self.git("config", "core.fileMode", "false")
        self.expect(2, "verify", "T1", text="core.fileMode")
        self.expect(2, "export", "T1", text="core.fileMode")
        self.assertEqual(self.reviews(), [])

    def test_regression_nonignored_export_destination_is_refused(self) -> None:
        self.write(".gitignore", "/.local/scope/\n/.local/reviews/T1.diff\n")
        self.snapshot("docs/a.md")
        self.write("docs/a.md", "alpha 2222\n")
        self.expect(6, "export", "T1", "--name", "T1-v2.diff", text="not ignored")
        self.assertFalse((self.root / ".local/reviews").exists())
        self.expect(0, "export", "T1")
        self.assertEqual(self.reviews(), ["T1.diff"])


if __name__ == "__main__":
    unittest.main(verbosity=1)
