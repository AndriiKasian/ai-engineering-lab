"""Tests for scripts/commit-reviewed.py (real CLI in disposable Git repositories).

Each test builds a repository under .local/validation/OPT-08/ with isolated Git
configuration, commits copies of the CLI and check-scope.py there, and runs the
CLI in it. Commits, staging and hooks happen only in those fixtures; the real
checkout is never touched.

    python3 -B scripts/tests/test_commit_reviewed.py
"""

import contextlib
import hashlib
import importlib.util
import io
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
SCRIPTS = REPO / "scripts"
FIXTURES = REPO / ".local" / "validation" / "OPT-08"
ENV = {
    **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@t.invalid",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@t.invalid",
}
MESSAGE = "feat: reviewed change"


def plain_dirs(target: Path) -> None:
    current = REPO
    for part in target.relative_to(REPO).parts:
        current /= part
        if current.is_symlink():
            raise RuntimeError(f"refusing symlinked fixture parent: {current}")
        current.mkdir(exist_ok=True)


class CommitReviewedTest(unittest.TestCase):
    def setUp(self) -> None:
        plain_dirs(FIXTURES)
        self.root = Path(tempfile.mkdtemp(prefix="fixture-", dir=FIXTURES))
        self.git("init", "-q", "-b", "main")
        (self.root / "scripts").mkdir()
        for name in ("commit-reviewed.py", "check-scope.py"):
            shutil.copy2(SCRIPTS / name, self.root / "scripts" / name)
        files = {
            ".gitignore": "/.local/\n",
            "CLAUDE.md": "# Instructions\n",
            "docs/a.md": "alpha 1\nbeta\n",
            "docs/old name.md": "rename me\n",
            "docs/benchmarks/r.md": "frozen\n",
            "tool.sh": "echo hi\n",
            "unrelated.txt": "u 1\n",
        }
        for rel, text in files.items():
            self.write(rel, text)
        self.git("add", "-A")
        self.git("commit", "-qm", "base")
        self.base = self.git("rev-parse", "HEAD").strip()
        self.dirty_unrelated()
        (self.root / ".local" / "reviews").mkdir(parents=True)

    def tearDown(self) -> None:
        for path in [self.root, *self.root.rglob("*")]:
            if not path.is_symlink() and path.is_dir():
                path.chmod(0o755)
        shutil.rmtree(self.root)

    # --- helpers ---------------------------------------------------------------------

    def git(
        self, *args: str, ok: tuple[int, ...] = (0,), cwd: Path | None = None
    ) -> str:
        done = subprocess.run(
            ["git", *args],
            cwd=cwd or self.root,
            capture_output=True,
            text=True,
            check=False,
            env=ENV,
        )
        self.assertIn(done.returncode, ok, done.stderr)
        return done.stdout

    def write(self, rel: str, text: str) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def dirty_unrelated(self) -> None:
        self.write("unrelated.txt", "u 2\n")
        self.write("notes untracked.md", "mine\n")

    def reset_fixture(self) -> None:
        for flag in ("--no-skip-worktree", "--no-assume-unchanged"):
            self.git("update-index", flag, "unrelated.txt")
        self.git("reset", "-q", "--hard", self.base)
        self.git("clean", "-fdq", "-e", ".local")
        (self.root / ".git" / "MERGE_HEAD").unlink(missing_ok=True)
        self.dirty_unrelated()

    def reviewed_change(self) -> None:
        self.write("docs/a.md", "alpha 2\nbeta\n")
        self.write("docs/new file.md", "hello\n")

    def export(self, *paths: str, flags: tuple[str, ...] = ("--binary",)) -> bytes:
        tracked = set(
            self.git("ls-tree", "-r", "--name-only", "-z", "HEAD").split("\0")
        )
        chunks = []
        for path in paths:
            if path in tracked:
                args = ["diff", *flags, "HEAD", "--", path]
            else:
                args = ["diff", "--no-index", *flags, "--", os.devnull, path]
            done = subprocess.run(
                ["git", *args], cwd=self.root, capture_output=True, check=False, env=ENV
            )
            self.assertIn(done.returncode, (0, 1))
            chunks.append(done.stdout)
        return b"".join(chunks)

    def review(self, patch: bytes, review_id: str = "R1") -> str:
        target = self.root / ".local" / "reviews" / f"{review_id}.diff"
        target.write_bytes(patch)
        return hashlib.sha256(patch).hexdigest()

    def standard_review(self, review_id: str = "R1") -> str:
        self.reviewed_change()
        return self.review(self.export("docs/a.md", "docs/new file.md"), review_id)

    def deletion_review(self, review_id: str = "R1") -> str:
        """A mixed review: one addition, one modification and one deletion."""
        self.reviewed_change()
        (self.root / "docs/old name.md").unlink()
        return self.review(
            self.export("docs/a.md", "docs/new file.md", "docs/old name.md"),
            review_id,
        )

    def run_cli(
        self,
        digest: str,
        *,
        review_id: str = "R1",
        base: str | None = None,
        message: str = MESSAGE,
        commit: bool = False,
    ) -> tuple[int, str, str]:
        args = [
            "--review",
            review_id,
            "--base",
            base or self.base,
            "--sha256",
            digest,
            "--message",
            message,
        ]
        done = subprocess.run(
            [
                sys.executable,
                "-B",
                "scripts/commit-reviewed.py",
                *args,
                *(["--commit"] if commit else []),
            ],
            cwd=self.root,
            capture_output=True,
            text=True,
            check=False,
            env=ENV,
        )
        return done.returncode, done.stdout, done.stderr

    def snapshot(self, *, exact_index: bool = True) -> tuple[str, ...]:
        """Index (bytes or entries), HEAD, refs, status and every working-tree file."""
        sha = hashlib.sha256()
        for path in sorted(self.root.rglob("*")):
            rel = path.relative_to(self.root)
            if ".git" in rel.parts or not (path.is_file() or path.is_symlink()):
                continue
            sha.update(str(rel).encode())
            sha.update(
                os.readlink(path).encode() if path.is_symlink() else path.read_bytes()
            )
            sha.update(str(stat.S_IMODE(path.lstat().st_mode)).encode())
        raw = (self.root / ".git" / "index").read_bytes()
        index = (
            hashlib.sha256(raw).hexdigest()
            if exact_index
            else self.git("ls-files", "-s", "-z")
        )
        return (
            index,
            self.git("rev-parse", "HEAD"),
            self.git("for-each-ref"),
            self.git(
                "--no-optional-locks",
                "status",
                "--porcelain=v1",
                "-z",
                "--untracked-files=all",
            ),
            sha.hexdigest(),
        )

    def assert_blocked(
        self,
        code: int,
        digest: str,
        *,
        base: str | None = None,
        review_id: str = "R1",
        message: str = MESSAGE,
    ) -> None:
        before = self.snapshot()
        result = self.run_cli(
            digest, base=base, review_id=review_id, message=message, commit=True
        )
        self.assertEqual(result[0], code, result)
        self.assertEqual(self.snapshot(), before)

    def temp_dirs(self) -> list[str]:
        return [
            p.name for p in (self.root / ".git").iterdir() if p.name.startswith("aiel-")
        ]

    def install_hook(self, name: str, body: str) -> Path:
        hook = self.root / ".git" / "hooks" / name
        hook.parent.mkdir(exist_ok=True)
        hook.write_text(f"#!/bin/sh\n{body}\n")
        hook.chmod(0o755)
        return hook

    # --- preview ---------------------------------------------------------------------

    def test_preview_changes_nothing_and_is_deterministic(self) -> None:
        digest = self.standard_review()
        before = self.snapshot()
        code, out, err = self.run_cli(digest)
        self.assertEqual((code, err), (0, ""))
        for line in (
            f"BASE {self.base} branch main",
            "  A 100644 docs/new file.md",
            "  M 100644 docs/a.md",
            "UNRELATED 2 changed paths, left untouched",
            "PREVIEW OK: nothing staged or committed",
        ):
            self.assertIn(line, out)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.temp_dirs(), [])
        self.assertEqual(self.run_cli(digest), (0, out, ""))

    # --- successful commit -------------------------------------------------------------

    def test_commit_new_and_modified_files_keeps_unrelated_changes(self) -> None:
        digest = self.standard_review()
        unrelated = {
            p: (self.root / p).read_bytes()
            for p in ("unrelated.txt", "notes untracked.md")
        }
        code, out, err = self.run_cli(
            digest, commit=True, message=f"{MESSAGE}\n\nBody line."
        )
        self.assertEqual((code, err), (0, ""))
        head = self.git("rev-parse", "HEAD").strip()
        self.assertIn(f"COMMITTED {head} parent {self.base}", out)
        # independent verification of parent, paths, contents, tree, index
        self.assertEqual(
            self.git("rev-list", "--parents", "-n1", "HEAD").split(), [head, self.base]
        )
        changed = self.git(
            "diff-tree",
            "-r",
            "--no-commit-id",
            "--name-status",
            "-z",
            self.base,
            "HEAD",
        )
        self.assertEqual(
            sorted(changed.split("\0")[:-1]),
            ["A", "M", "docs/a.md", "docs/new file.md"],
        )
        for rel in ("docs/a.md", "docs/new file.md"):
            self.assertEqual(
                self.git("show", f"HEAD:{rel}"), (self.root / rel).read_text()
            )
        self.assertEqual(
            self.git("rev-parse", "HEAD^{tree}").strip(), self.independent_tree()
        )
        self.git("diff", "--cached", "--quiet")
        self.assertEqual(
            self.git("status", "--porcelain=v1", "-z").split("\0")[:2],
            [" M unrelated.txt", "?? notes untracked.md"],
        )
        for rel, data in unrelated.items():
            self.assertEqual((self.root / rel).read_bytes(), data)
        self.assertTrue(
            self.git("log", "-1", "--format=%B").startswith(f"{MESSAGE}\n\nBody line.")
        )
        self.assertEqual(self.temp_dirs(), [])

    def independent_tree(self) -> str:
        """Expected tree rebuilt without the CLI: the base tree plus the working files."""
        index = self.root / ".git" / "test-index"
        env = {**ENV, "GIT_INDEX_FILE": str(index)}

        def run(*args: str, data: bytes | None = None) -> str:
            done = subprocess.run(
                ["git", *args],
                cwd=self.root,
                input=data,
                capture_output=True,
                check=True,
                env=env,
            )
            return done.stdout.decode().strip()

        run("read-tree", self.base)
        for rel in ("docs/a.md", "docs/new file.md"):
            oid = run("hash-object", "-w", "--no-filters", "--", rel)
            run("update-index", "--add", "--cacheinfo", f"100644,{oid},{rel}")
        tree = run("write-tree")
        index.unlink()
        return tree

    def test_executable_bit_and_mode_only_change(self) -> None:
        self.write("bin/run.sh", "#!/bin/sh\n")
        (self.root / "bin/run.sh").chmod(0o755)
        (self.root / "tool.sh").chmod(0o755)
        digest = self.review(self.export("bin/run.sh", "tool.sh"))
        self.assertEqual(self.run_cli(digest, commit=True)[0], 0)
        listing = self.git("ls-tree", "HEAD", "bin/run.sh", "tool.sh")
        self.assertIn("100755 blob", listing.splitlines()[0])
        self.assertIn("100755 blob", listing.splitlines()[1])

    # --- blocked executions --------------------------------------------------------------

    def test_wrong_head_and_digest_and_invalid_arguments(self) -> None:
        digest = self.standard_review()
        self.assert_blocked(3, digest, base="1" * 40)
        self.assert_blocked(3, "0" * 64)
        self.assert_blocked(2, digest, base="abc")
        self.assert_blocked(2, digest.upper())
        self.assert_blocked(2, "xyz")
        for message in ("", "  \n", "bad\x07control"):
            self.assert_blocked(2, digest, message=message)
        self.assert_blocked(2, digest, review_id="nope")

    def test_edits_outside_the_reviewed_change_block_execution(self) -> None:
        digest = self.standard_review()
        original = (self.root / "docs/a.md").read_text()
        mutations: dict[str, Callable[[], object]] = {
            "appended line": lambda: self.write("docs/a.md", original + "extra\n"),
            "same-length edit": lambda: self.write(
                "docs/a.md", original.replace("alpha 2", "alpha 3")
            ),
            "new file edited": lambda: self.write("docs/new file.md", "hellO\n"),
            "mode flipped": lambda: (self.root / "docs/new file.md").chmod(0o755),
            "reviewed file deleted": lambda: (self.root / "docs/new file.md").unlink(),
        }
        for label, mutate in mutations.items():
            with self.subTest(label):
                mutate()
                before = self.snapshot()
                code, out, err = self.run_cli(digest, commit=True)
                self.assertEqual(code, 3, err)
                self.assertRegex(
                    err + out,
                    "differs from the reviewed result|missing or not a regular",
                )
                self.assertEqual(self.snapshot(), before)
                self.write("docs/a.md", original)
                self.write("docs/new file.md", "hello\n")
                (self.root / "docs/new file.md").chmod(0o644)
        self.assertEqual(self.run_cli(digest)[0], 0)

    def test_review_that_does_not_apply_to_the_base(self) -> None:
        digest = self.standard_review()
        self.write("docs/a.md", "completely different\n")
        self.git("add", "docs/a.md")
        self.git("commit", "-qm", "moves HEAD and content")
        head = self.git("rev-parse", "HEAD").strip()
        self.assert_blocked(3, digest, base=self.base)
        code, _, err = self.run_cli(digest, base=head, commit=True)
        self.assertEqual(code, 3)
        self.assertIn("does not apply", err)

    def test_staged_changes_and_index_flags(self) -> None:
        digest = self.standard_review()
        self.git("add", "unrelated.txt")
        self.assert_blocked(3, digest)
        self.git("reset", "-q")
        self.git("add", "-N", "notes untracked.md")
        self.assert_blocked(3, digest)
        self.git("reset", "-q")
        for flag in ("--skip-worktree", "--assume-unchanged"):
            self.git("update-index", flag, "unrelated.txt")
            self.assert_blocked(4, digest)
            self.git("update-index", flag.replace("--", "--no-"), "unrelated.txt")
        self.assertEqual(self.run_cli(digest)[0], 0)

    def test_ongoing_operations_detached_head_and_configuration(self) -> None:
        digest = self.standard_review()
        (self.root / ".git" / "MERGE_HEAD").write_text(f"{self.base}\n")
        self.assert_blocked(3, digest)
        (self.root / ".git" / "MERGE_HEAD").unlink()
        (self.root / ".git" / "index.lock").write_text("")
        self.assert_blocked(3, digest)
        (self.root / ".git" / "index.lock").unlink()
        self.git("checkout", "-q", "--detach")
        self.assert_blocked(3, digest)
        self.git("checkout", "-q", "main")
        for key, value in (("core.fileMode", "false"), ("core.sparseCheckout", "true")):
            self.git("config", key, value)
            self.assert_blocked(4, digest)
            self.git("config", "--unset", key)
        self.assertEqual(self.run_cli(digest)[0], 0)

    # --- unsupported and unsafe -------------------------------------------------------------

    def test_unsafe_review_ids_and_files(self) -> None:
        digest = self.standard_review()
        for review_id in ("../x", "a/b", ".hidden", "a b", "x" * 65, ""):
            self.assert_blocked(2, digest, review_id=review_id)
        reviews = self.root / ".local" / "reviews"
        (self.root / "real.diff").write_bytes((reviews / "R1.diff").read_bytes())
        (reviews / "LINK.diff").symlink_to(self.root / "real.diff")
        self.assert_blocked(2, digest, review_id="LINK")
        (reviews / "EMPTY.diff").write_bytes(b"")
        self.assert_blocked(2, hashlib.sha256(b"").hexdigest(), review_id="EMPTY")
        (reviews / "BIG.diff").write_bytes(b"x" * ((1 << 20) + 1))
        self.assert_blocked(2, "0" * 64, review_id="BIG")
        reviews.rename(self.root / ".local" / "real-reviews")
        reviews.symlink_to(self.root / ".local" / "real-reviews")
        self.assert_blocked(2, digest)

    def test_unsupported_changes_are_refused(self) -> None:
        def file_replaced_by_symlink() -> bytes:
            (self.root / "docs/a.md").unlink()
            (self.root / "docs/a.md").symlink_to("tool.sh")
            return self.export("docs/a.md")

        def rename() -> bytes:
            (self.root / "docs/old name.md").rename(self.root / "docs/renamed.md")
            self.git("add", "-A", "docs")
            patch = self.git("diff", "--cached", "-M", "HEAD").encode()
            self.git("reset", "-q")
            self.assertIn(b"\nrename from docs/old name.md\n", patch)
            return patch

        def copy() -> bytes:
            shutil.copy2(self.root / "docs/old name.md", self.root / "docs/copied.md")
            self.git("add", "-A", "docs")
            patch = self.git(
                "diff", "--cached", "-C", "--find-copies-harder", "HEAD"
            ).encode()
            self.git("reset", "-q")
            self.assertIn(b"\ncopy from docs/old name.md\n", patch)
            return patch

        def symlink() -> bytes:
            (self.root / "link").symlink_to("docs/a.md")
            return self.export("link")

        def binary() -> bytes:
            (self.root / "data.bin").write_bytes(b"\x00\x01\x02")
            return self.export("data.bin")

        def not_utf8() -> bytes:
            (self.root / "latin.txt").write_bytes(b"caf\xe9\n")
            return self.export("latin.txt")

        def claude() -> bytes:
            self.write("CLAUDE.md", "# Changed\n")
            return self.export("CLAUDE.md")

        def benchmark() -> bytes:
            self.write("docs/benchmarks/x.md", "new\n")
            return self.export("docs/benchmarks/x.md")

        def secret() -> bytes:
            self.write("app/.env", "TOKEN=SYNTHETIC\n")
            return self.export("app/.env")

        def filtered() -> bytes:
            self.write(".gitattributes", "docs/a.md filter=custom\n")
            self.write("docs/a.md", "alpha 2\nbeta\n")
            return self.export("docs/a.md")

        def too_many() -> bytes:
            names = [f"many/{n}.txt" for n in range(51)]
            for name in names:
                self.write(name, "x\n")
            return self.export(*names)

        cases: dict[str, Callable[[], bytes]] = {
            "regular file replaced by a symlink": file_replaced_by_symlink,
            "rename": rename,
            "copy": copy,
            "symlink": symlink,
            "binary": binary,
            "not utf-8": not_utf8,
            "CLAUDE.md": claude,
            "benchmarks": benchmark,
            "secret-bearing name": secret,
            "git attribute": filtered,
            "too many paths": too_many,
        }
        for label, build in cases.items():
            with self.subTest(label):
                self.reset_fixture()
                digest = self.review(build())
                self.assert_blocked(4, digest)

    # --- reviewed deletions --------------------------------------------------------------------

    def test_preview_of_a_mixed_review_with_a_deletion_changes_nothing(self) -> None:
        digest = self.deletion_review()
        before = self.snapshot()
        code, out, err = self.run_cli(digest)
        self.assertEqual((code, err), (0, ""))
        for line in (
            "  A 100644 docs/new file.md",
            "  M 100644 docs/a.md",
            "  D 000000 docs/old name.md",
            "PREVIEW OK: nothing staged or committed",
        ):
            self.assertIn(line, out)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.temp_dirs(), [])

    def test_commit_mixed_additions_modifications_and_deletions(self) -> None:
        digest = self.deletion_review()
        code, out, err = self.run_cli(digest, commit=True)
        self.assertEqual((code, err), (0, ""))
        head = self.git("rev-parse", "HEAD").strip()
        self.assertIn(f"COMMITTED {head} parent {self.base}", out)
        changed = self.git(
            "diff-tree", "-r", "--no-commit-id", "--name-status", "-z", self.base, "HEAD"
        ).split("\0")[:-1]
        self.assertEqual(
            sorted(changed),
            ["A", "D", "M", "docs/a.md", "docs/new file.md", "docs/old name.md"],
        )
        self.assertEqual(
            self.git("ls-tree", "-r", "--name-only", "HEAD", "--", "docs/old name.md"),
            "",
        )
        self.assertFalse((self.root / "docs/old name.md").exists())
        # the tree is the base tree with the file removed and the other two applied
        index = self.root / ".git" / "test-index"
        env = {**ENV, "GIT_INDEX_FILE": str(index)}
        for args in (
            ("read-tree", self.base),
            ("rm", "-q", "--cached", "--", "docs/old name.md"),
        ):
            subprocess.run(["git", *args], cwd=self.root, check=True, env=env)
        for rel in ("docs/a.md", "docs/new file.md"):
            subprocess.run(
                ["git", "add", "--", rel], cwd=self.root, check=True, env=env
            )
        expected = subprocess.run(
            ["git", "write-tree"],
            cwd=self.root,
            check=True,
            capture_output=True,
            text=True,
            env=env,
        ).stdout.strip()
        index.unlink()
        self.assertEqual(self.git("rev-parse", "HEAD^{tree}").strip(), expected)
        self.git("diff", "--cached", "--quiet")
        self.assertEqual(
            self.git("status", "--porcelain=v1", "-z").split("\0")[:2],
            [" M unrelated.txt", "?? notes untracked.md"],
        )
        self.assertEqual((self.root / "unrelated.txt").read_text(), "u 2\n")
        self.assertEqual(self.temp_dirs(), [])

    def test_a_move_without_rename_headers_is_two_reviewed_changes(self) -> None:
        # Documented limitation: without rename metadata this is not a rename to the
        # tool; the deletion and the addition are each reviewed and committed.
        (self.root / "docs/old name.md").rename(self.root / "docs/moved.md")
        patch = self.export("docs/old name.md", "docs/moved.md")
        self.assertNotIn(b"rename from", patch)
        digest = self.review(patch)
        code, out, _ = self.run_cli(digest, commit=True)
        self.assertEqual(code, 0, out)
        changed = self.git(
            "diff-tree", "-r", "--no-commit-id", "--no-renames", "--name-status",
            "-z", self.base, "HEAD",
        ).split("\0")[:-1]
        self.assertEqual(sorted(changed), ["A", "D", "docs/moved.md", "docs/old name.md"])

    def test_a_deleted_executable_file_is_supported(self) -> None:
        (self.root / "tool.sh").unlink()
        digest = self.review(self.export("tool.sh"))
        self.assertIn("  D 000000 tool.sh", self.run_cli(digest)[1])
        self.assertEqual(self.run_cli(digest, commit=True)[0], 0)
        self.assertEqual(self.git("ls-tree", "HEAD", "tool.sh"), "")

    def test_a_deleted_path_that_exists_again_blocks_execution(self) -> None:
        def file() -> None:
            self.write("docs/old name.md", "back again\n")

        def directory() -> None:
            (self.root / "docs/old name.md").mkdir()

        def directory_with_content() -> None:
            (self.root / "docs/old name.md").mkdir()
            self.write("docs/old name.md/inner.txt", "x\n")

        def symlink() -> None:
            (self.root / "docs/old name.md").symlink_to("a.md")

        def dangling_symlink() -> None:
            (self.root / "docs/old name.md").symlink_to("does-not-exist")

        cases = {
            "file": file,
            "directory": directory,
            "directory with content": directory_with_content,
            "symlink": symlink,
            "dangling symlink": dangling_symlink,
        }
        for label, restore_path in cases.items():
            with self.subTest(label):
                self.reset_fixture()
                digest = self.deletion_review()
                restore_path()
                # the preview refuses, and so does --commit, both without a trace
                before = self.snapshot()
                code, out, _ = self.run_cli(digest)
                self.assertEqual(code, 3, out)
                self.assertNotIn("PREVIEW OK", out)
                self.assertEqual(self.snapshot(), before)
                self.assert_blocked(3, digest)
                self.git("diff", "--cached", "--quiet")
                self.assertEqual(self.temp_dirs(), [])

    def test_the_deleted_file_must_be_the_reviewed_regular_file(self) -> None:
        # deleting a tracked symlink, or a file whose mode is not regular, is refused
        (self.root / "link").symlink_to("docs/a.md")
        self.git("add", "link")
        self.git("commit", "-qm", "add a symlink")
        self.base = self.git("rev-parse", "HEAD").strip()
        (self.root / "link").unlink()
        digest = self.review(self.export("link"))
        self.assert_blocked(4, digest)

    def test_a_tampered_review_with_a_deletion_is_refused(self) -> None:
        digest = self.deletion_review()
        patch = (self.root / ".local/reviews/R1.diff").read_bytes()
        (self.root / ".local/reviews/R1.diff").write_bytes(patch + b"\n")
        self.assert_blocked(3, digest)

    def test_editing_a_file_beside_the_deletion_still_blocks(self) -> None:
        digest = self.deletion_review()
        self.write("docs/a.md", "alpha 3\nbeta\n")
        self.assert_blocked(3, digest)

    def test_failed_commit_of_a_deletion_restores_the_index(self) -> None:
        digest = self.deletion_review()
        self.install_hook("pre-commit", "echo hook-says-no >&2\nexit 1")
        before = self.snapshot(exact_index=False)
        code, out, _ = self.run_cli(digest, commit=True)
        self.assertEqual(code, 6)
        self.assertIn("index restored", out)
        self.assertEqual(self.snapshot(exact_index=False), before)
        self.git("diff", "--cached", "--quiet")
        self.assertFalse((self.root / "docs/old name.md").exists())
        self.assertEqual(self.temp_dirs(), [])

    # --- failure and recovery ------------------------------------------------------------------

    def test_failing_hook_restores_the_index_and_allows_a_retry(self) -> None:
        digest = self.standard_review()
        hook = self.install_hook("pre-commit", "echo hook-says-no >&2\nexit 1")
        before = self.snapshot(exact_index=False)
        code, out, _ = self.run_cli(digest, commit=True)
        self.assertEqual(code, 6)
        self.assertIn("COMMIT FAILED: git commit exited 1; index restored", out)
        self.assertIn("hook-says-no", out)
        self.assertEqual(self.snapshot(exact_index=False), before)
        self.git("diff", "--cached", "--quiet")
        self.assertEqual(self.temp_dirs(), [])
        hook.unlink()
        self.assertEqual(self.run_cli(digest, commit=True)[0], 0)

    def test_hook_that_changes_the_index_is_left_untouched(self) -> None:
        digest = self.standard_review()
        self.install_hook("pre-commit", 'git add "notes untracked.md"\nexit 1')
        code, out, _ = self.run_cli(digest, commit=True)
        self.assertEqual(code, 6)
        self.assertIn("index changed by another process; left untouched", out)
        staged = self.git("diff", "--cached", "--name-only", "-z").split("\0")
        self.assertEqual(
            sorted(p for p in staged if p),
            ["docs/a.md", "docs/new file.md", "notes untracked.md"],
        )
        self.assertEqual((self.root / "unrelated.txt").read_text(), "u 2\n")

    def test_signing_failure_restores_the_index(self) -> None:
        digest = self.standard_review()
        self.git("config", "commit.gpgsign", "true")
        self.git("config", "gpg.program", sys.executable)
        before = self.snapshot(exact_index=False)
        code, out, _ = self.run_cli(digest, commit=True)
        self.assertEqual(code, 6)
        self.assertIn("index restored", out)
        self.assertEqual(self.snapshot(exact_index=False), before)

    def test_a_commit_with_an_unreviewed_tree_is_reported_not_undone(self) -> None:
        digest = self.standard_review()
        self.install_hook("pre-commit", "echo extra > extra.txt\ngit add extra.txt")
        code, out, _ = self.run_cli(digest, commit=True)
        self.assertEqual(code, 7)
        self.assertIn("the committed tree differs from the reviewed tree", out)
        self.assertIn("not undone, not retried", out)
        self.assertNotEqual(self.git("rev-parse", "HEAD").strip(), self.base)

    def test_replay_is_refused(self) -> None:
        digest = self.standard_review()
        self.assertEqual(self.run_cli(digest, commit=True)[0], 0)
        head = self.git("rev-parse", "HEAD").strip()
        self.assert_blocked(3, digest)  # old base
        self.assert_blocked(3, digest, base=head)  # new base: nothing left to apply
        self.assertEqual(self.git("rev-parse", "HEAD").strip(), head)

    def test_staging_that_misses_the_reviewed_tree_is_not_committed(self) -> None:
        digest = self.standard_review()
        spec = importlib.util.spec_from_file_location(
            "commit_reviewed_fixture", self.root / "scripts" / "commit-reviewed.py"
        )
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        real = module.run_git

        def skipping_update_index(*args: str, **kwargs: Any) -> Any:
            if args[0] == "update-index":  # reports success but stages nothing
                return subprocess.CompletedProcess(args, 0, b"", b"")
            return real(*args, **kwargs)

        before = self.snapshot(exact_index=False)
        output = io.StringIO()
        with (
            mock.patch.object(module, "run_git", skipping_update_index),
            contextlib.redirect_stdout(output),
        ):
            code = module.main(
                [
                    "--review",
                    "R1",
                    "--base",
                    self.base,
                    "--sha256",
                    digest,
                    "--message",
                    MESSAGE,
                    "--commit",
                ]
            )
        self.assertEqual(code, 6)
        self.assertIn(
            "staging did not produce the reviewed tree; index unchanged",
            output.getvalue(),
        )
        self.assertEqual(self.snapshot(exact_index=False), before)

    # --- OPT-08A regressions --------------------------------------------------------------

    def test_regression_abbreviated_commit_flag_cannot_commit(self) -> None:
        digest = self.standard_review()
        before = self.snapshot()
        for flag in ("--comm", "--commi", "--com", "--co"):
            done = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "scripts/commit-reviewed.py",
                    *("--review", "R1", "--base", self.base),
                    *("--sha256", digest, "--message", MESSAGE, flag),
                ],
                cwd=self.root,
                capture_output=True,
                text=True,
                check=False,
                env=ENV,
            )
            self.assertEqual(done.returncode, 2, flag)
            self.assertIn("unrecognized arguments", done.stderr)
            self.assertEqual(self.snapshot(), before, flag)
        self.assertEqual(self.git("rev-parse", "HEAD").strip(), self.base)
        self.git("diff", "--cached", "--quiet")
        self.assertEqual(
            self.run_cli(digest, commit=True)[0], 0
        )  # the exact flag works

    def test_regression_ignored_new_paths_cannot_pass_preview_or_commit(self) -> None:
        exclude = self.root / ".git" / "info" / "exclude"
        exclude.write_text("/ignored/\n*.log\n")
        self.write("docs/ok.md", "fine\n")
        self.write("ignored/x.md", "hidden\n")
        self.write("build.log", "output\n")
        reviews = {
            "ONLY": ("ignored/x.md",),
            "LOG": ("build.log",),
            "MIXED": ("docs/ok.md", "ignored/x.md"),
        }
        for review_id, paths in reviews.items():
            digest = self.review(
                self.export(*paths, flags=("--binary",)), review_id=review_id
            )
            before = self.snapshot()
            for commit in (False, True):
                code, out, err = self.run_cli(
                    digest, review_id=review_id, commit=commit
                )
                self.assertEqual(code, 4, (review_id, commit, err))
                self.assertIn("new path is ignored by Git", err)
                self.assertNotIn("PREVIEW OK", out)
            self.assertEqual(self.snapshot(), before)
            self.assertEqual(self.git("rev-parse", "HEAD").strip(), self.base)
            self.git("diff", "--cached", "--quiet")
        self.assertEqual(self.temp_dirs(), [])

    def test_regression_tracked_file_matching_an_ignore_rule_is_still_allowed(
        self,
    ) -> None:
        (self.root / ".git" / "info" / "exclude").write_text("*.log\n")
        self.write("kept.log", "one\n")
        self.git("add", "-f", "kept.log")
        self.git("commit", "-qm", "track an ignored-pattern file on purpose")
        self.base = self.git("rev-parse", "HEAD").strip()
        self.write("kept.log", "two\n")
        digest = self.review(self.export("kept.log"))
        self.assertEqual(self.run_cli(digest)[0], 0)
        self.assertEqual(self.run_cli(digest, commit=True)[0], 0)


if __name__ == "__main__":
    unittest.main(verbosity=1)
