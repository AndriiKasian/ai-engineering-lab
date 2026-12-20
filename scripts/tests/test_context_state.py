"""Regression tests for scripts/context-state.py (real CLI calls, one process each).

Each test copies the script into a fresh fixture root under
.local/context/OPT-02A/, so the CLI resolves its repository root, its state
directory and all paths inside that fixture and never touches the real tree.

    python3 -B scripts/tests/test_context_state.py
"""

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "context-state.py"
FIXTURES = REPO / ".local" / "context" / "OPT-02A"
TASK, SESSION = "T1", "s1"
CONTENT_MARKER = "SYNTHETIC-CONTENT-7f3a"


def ensure_plain_dirs(base: Path, target: Path) -> None:
    """Create target under base one component at a time; refuse symlinks."""
    current = base
    for part in target.relative_to(base).parts:
        current /= part
        if current.is_symlink():
            raise RuntimeError(f"refusing symlinked fixture path: {current}")
        current.mkdir(exist_ok=True)
        if current.is_symlink() or not current.is_dir():
            raise RuntimeError(f"fixture path is not a plain directory: {current}")


class ContextStateTest(unittest.TestCase):
    def setUp(self) -> None:
        ensure_plain_dirs(REPO, FIXTURES)
        self.root = Path(tempfile.mkdtemp(prefix="fixture-", dir=FIXTURES))
        (self.root / "scripts").mkdir()
        shutil.copy2(SCRIPT, self.root / "scripts" / "context-state.py")
        (self.root / ".local" / "context").mkdir(parents=True)
        (self.root / "data").mkdir()
        self.write("data/a.md", f"alpha: 1111\n{CONTENT_MARKER}\n")

    def tearDown(self) -> None:
        for path in [self.root, *self.root.rglob("*")]:
            if path.is_symlink():
                continue
            if hasattr(os, "chflags"):
                os.chflags(path, 0, follow_symlinks=False)
            if path.is_dir():
                path.chmod(0o755)
        shutil.rmtree(self.root)

    # --- helpers ---------------------------------------------------------------

    def write(self, rel: str, text: str) -> None:
        (self.root / rel).write_text(text)

    def cli(self, *args: str, root: Path | None = None) -> tuple[int, str, str]:
        base = root or self.root
        done = subprocess.run(
            [sys.executable, "-B", str(base / "scripts" / "context-state.py"), *args],
            cwd=base,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotIn(CONTENT_MARKER, done.stdout + done.stderr)
        return done.returncode, done.stdout.strip(), done.stderr.strip()

    def h(self, rel: str) -> str:
        code, out, _ = self.cli("hash", rel)
        self.assertEqual(code, 0)
        self.assertRegex(out, r"^[0-9a-f]{64}$")
        return out

    def record(self, rel: str, task: str = TASK, session: str = SESSION) -> None:
        code, out, _ = self.cli("record", task, session, rel, self.h(rel))
        self.assertEqual((code, out), (0, f"RECORDED {rel}"))

    def check(self, rel: str, task: str = TASK, session: str = SESSION) -> int:
        return self.cli("check", task, session, rel)[0]

    def state(self, task: str = TASK) -> Path:
        return self.root / ".local" / "context" / task

    def manifest(self) -> Path:
        return self.state() / f"{SESSION}.json"

    def assert_state_files(self, *names: str) -> None:
        self.assertEqual(sorted(p.name for p in self.state().iterdir()), sorted(names))

    # --- freshness -------------------------------------------------------------

    def test_unchanged_across_processes_prints_no_content(self) -> None:
        self.record("data/a.md")
        code, out, err = self.cli("check", TASK, SESSION, "data/a.md")
        self.assertEqual((code, out, err), (0, "UNCHANGED data/a.md", ""))

    def test_two_same_length_edits_are_each_detected(self) -> None:
        self.write("data/a.md", f"alpha: 2222\n{CONTENT_MARKER}\n")
        self.record("data/a.md")
        size = (self.root / "data/a.md").stat().st_size
        self.write("data/a.md", f"alpha: 3333\n{CONTENT_MARKER}\n")
        self.assertEqual((self.root / "data/a.md").stat().st_size, size)
        self.assertEqual(self.check("data/a.md"), 1)
        self.record("data/a.md")  # selective refresh of the changed input
        self.assertEqual(self.check("data/a.md"), 0)

    def test_change_during_read_is_not_recorded(self) -> None:
        self.record("data/a.md")
        before = self.manifest().read_bytes()
        h1 = self.h("data/a.md")
        self.write("data/a.md", f"alpha: 9999\n{CONTENT_MARKER}\n")
        code, _out, err = self.cli("record", TASK, SESSION, "data/a.md", h1)
        self.assertEqual(code, 6)
        self.assertIn("changed during read", err)
        self.assertEqual(self.manifest().read_bytes(), before)
        self.assertEqual(self.check("data/a.md"), 1)

    def test_empty_or_invalid_h1_is_refused(self) -> None:
        for h1 in ["", "abc", "A" * 64, self.h("data/a.md")[:-1] + "g"]:
            self.assertEqual(self.cli("record", TASK, SESSION, "data/a.md", h1)[0], 2)
        self.assertFalse(self.state().exists())

    def test_missing_record_is_unknown_and_check_is_read_only(self) -> None:
        self.assertEqual(self.check("data/a.md"), 3)
        self.assertFalse(self.state().exists())
        self.record("data/a.md")
        before = self.manifest().read_bytes()
        self.write("data/b.md", "b\n")
        self.assertEqual(self.check("data/b.md"), 3)
        self.assertEqual(self.manifest().read_bytes(), before)

    def test_deleted_file_is_unreadable(self) -> None:
        self.record("data/a.md")
        (self.root / "data/a.md").unlink()
        code, out, _ = self.cli("check", TASK, SESSION, "data/a.md")
        self.assertEqual((code, out), (4, "UNREADABLE data/a.md"))
        self.assertEqual(self.cli("hash", "data/a.md")[0], 4)

    def test_shared_prefixes_and_spaces_stay_separate(self) -> None:
        names = ["data/my file.md", "data/my file.md.bak", "data/my", "data/a.md"]
        for name in names[:3]:
            self.write(name, f"{name}\n")
        for name in names:
            self.record(name)
        self.record("data/my file.md")  # re-record must keep its siblings
        self.write("data/my file.md.bak", "other\n")
        self.assertEqual([self.check(n) for n in names], [0, 1, 0, 0])

    def test_task_and_session_isolation(self) -> None:
        self.record("data/a.md")
        self.assertEqual(self.check("data/a.md", session="s2"), 3)
        self.assertEqual(self.check("data/a.md", task="T2"), 3)
        self.assertEqual(self.check("data/a.md"), 0)

    def test_state_from_another_checkout_is_corrupt(self) -> None:
        self.record("data/a.md")
        other = Path(tempfile.mkdtemp(prefix="fixture-", dir=FIXTURES))
        try:
            shutil.copytree(self.root / "scripts", other / "scripts")
            shutil.copytree(self.root / "data", other / "data")
            shutil.copytree(self.root / ".local", other / ".local")
            self.assertEqual(
                self.cli("check", TASK, SESSION, "data/a.md", root=other)[0], 5
            )
        finally:
            shutil.rmtree(other)

    # --- state integrity -------------------------------------------------------

    def test_corrupt_manifest_is_refused_without_overwrite(self) -> None:
        self.record("data/a.md")
        for corrupt in [b"{not json", b'{"format": 1, "entries": []}', b"\xff"]:
            self.manifest().write_bytes(corrupt)
            self.assertEqual(
                self.cli("record", TASK, SESSION, "data/a.md", self.h("data/a.md"))[0],
                5,
            )
            self.assertEqual(self.check("data/a.md"), 5)
            self.assertEqual(self.manifest().read_bytes(), corrupt)
            self.assert_state_files(f"{SESSION}.json")

    @unittest.skipUnless(hasattr(os, "chflags"), "needs chflags")
    def test_failed_replacement_keeps_manifest_and_leaves_no_temp(self) -> None:
        self.record("data/a.md")
        before = self.manifest().read_bytes()
        self.write("data/b.md", "b\n")
        os.chflags(self.manifest(), stat.UF_IMMUTABLE)
        code, _, _err = self.cli(
            "record", TASK, SESSION, "data/b.md", self.h("data/b.md")
        )
        os.chflags(self.manifest(), 0)
        self.assertEqual(code, 7)
        self.assertEqual(self.manifest().read_bytes(), before)
        self.assert_state_files(f"{SESSION}.json")

    def test_unwritable_state_directory_fails_cleanly(self) -> None:
        self.record("data/a.md")
        before = self.manifest().read_bytes()
        self.write("data/b.md", "b\n")
        h1 = self.h("data/b.md")
        self.state().chmod(0o555)
        try:
            code = self.cli("record", TASK, SESSION, "data/b.md", h1)[0]
        finally:
            self.state().chmod(0o755)
        self.assertEqual(code, 7)
        self.assertEqual(self.manifest().read_bytes(), before)
        self.assert_state_files(f"{SESSION}.json")

    # --- regressions -----------------------------------------------------------

    def test_regression_directory_at_manifest_path(self) -> None:
        self.manifest().parent.mkdir()
        self.manifest().mkdir()
        self.assertEqual(
            self.cli("record", TASK, SESSION, "data/a.md", self.h("data/a.md"))[0], 5
        )
        self.assertEqual(self.check("data/a.md"), 5)
        self.assertEqual(list(self.manifest().iterdir()), [])
        self.assert_state_files(f"{SESSION}.json")

    def test_regression_symlinks_traversal_and_unsafe_ids(self) -> None:
        outside = self.root / "outside"
        outside.mkdir()
        self.write("outside/target.md", "t\n")
        (self.root / "data/link.md").symlink_to("../outside/target.md")
        (self.root / "data/linkdir").symlink_to("../outside")
        for path in [
            "data/link.md",
            "data/linkdir/target.md",
            "../x",
            "/etc/hosts",
            "data/../data/a.md",
            "./data/a.md",
            "data//a.md",
            "data/a.md/",
            "data\\a.md",
            "data/a\n.md",
            "",
            "data",
        ]:
            for args in (("hash", path), ("check", TASK, SESSION, path)):
                self.assertEqual(self.cli(*args)[0], 2, (args, path))
        for task, session in [
            ("../x", SESSION),
            (TASK, "a/b"),
            (TASK, ".hidden"),
            ("", SESSION),
            (TASK, "s.json"),
            (TASK, "x" * 65),
        ]:
            self.assertEqual(self.check("data/a.md", task, session), 2)
            self.assertEqual(
                self.cli("record", task, session, "data/a.md", self.h("data/a.md"))[0],
                2,
            )
        # Redirected state: task directory, then an ancestor, as symlinks.
        self.state().symlink_to(outside)
        self.assertEqual(
            self.cli("record", TASK, SESSION, "data/a.md", self.h("data/a.md"))[0], 2
        )
        self.assertEqual(self.check("data/a.md"), 2)
        self.state().unlink()
        context = self.root / ".local" / "context"
        context.rename(self.root / "real-context")
        context.symlink_to(self.root / "real-context")
        self.assertEqual(
            self.cli("record", TASK, SESSION, "data/a.md", self.h("data/a.md"))[0], 2
        )
        self.assertEqual(self.check("data/a.md"), 2)
        self.assertEqual(sorted(p.name for p in outside.iterdir()), ["target.md"])
        self.assertEqual(list((self.root / "real-context").iterdir()), [])
        # Manifest itself as a symlink is refused and its target is untouched.
        context.unlink()
        (self.root / "real-context").rename(context)
        self.state().mkdir()
        self.manifest().symlink_to(outside / "target.md")
        self.assertEqual(
            self.cli("record", TASK, SESSION, "data/a.md", self.h("data/a.md"))[0], 5
        )
        self.assertEqual((outside / "target.md").read_text(), "t\n")

    def test_regression_invalid_stored_paths_are_corrupt(self) -> None:
        self.record("data/a.md")
        valid = json.loads(self.manifest().read_text())
        digest = valid["entries"]["data/a.md"]
        for bad in ["../x", "/abs", "data//a.md", "./data/a.md", "data/", "a\\b", ""]:
            body = {**valid, "entries": {**valid["entries"], bad: digest}}
            self.manifest().write_text(json.dumps(body))
            before = self.manifest().read_bytes()
            h1 = self.h("data/a.md")
            self.assertEqual(self.check("data/a.md"), 5, bad)
            self.assertEqual(
                self.cli("record", TASK, SESSION, "data/a.md", h1)[0], 5, bad
            )
            self.assertEqual(self.manifest().read_bytes(), before)
            self.assert_state_files(f"{SESSION}.json")

    def test_regression_fixture_setup_refuses_symlinks(self) -> None:
        base = self.root / "clean"
        base.mkdir()
        (base / "elsewhere").mkdir()
        (base / ".local").symlink_to(base / "elsewhere")
        with self.assertRaises(RuntimeError):
            ensure_plain_dirs(base, base / ".local" / "context" / "OPT-02A")
        self.assertEqual(list((base / "elsewhere").iterdir()), [])
        fresh = self.root / "fresh"
        fresh.mkdir()
        ensure_plain_dirs(fresh, fresh / ".local" / "context" / "OPT-02A")
        self.assertTrue((fresh / ".local" / "context" / "OPT-02A").is_dir())

    def test_usage_errors_are_nonzero(self) -> None:
        for args in [(), ("hash",), ("check", TASK, SESSION), ("nope", "x")]:
            self.assertEqual(self.cli(*args)[0], 2)


if __name__ == "__main__":
    unittest.main(verbosity=1)
