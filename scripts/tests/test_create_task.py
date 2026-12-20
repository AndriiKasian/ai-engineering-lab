"""Tests for scripts/create-task.py (real CLI, fake clipboard, disposable repositories).

Each test builds a repository under .local/validation/OPT-10/ with a copy of the
CLI and fake `pbpaste` and `pbcopy` scripts first on PATH. The fake clipboard is
one file; every call is logged, so the tests also prove when the clipboard is NOT
used. The real clipboard, Claude and the real project tasks are never touched.

    python3 -B scripts/tests/test_create_task.py
"""

import errno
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
from typing import Any, ClassVar
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "create-task.py"
TEMPLATE = REPO / "docs" / "templates" / "TASK.md"
FIXTURES = REPO / ".local" / "validation" / "OPT-10"
BASE_ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
CANON = (
    "# OPT-11 — Session Recovery Validation\n"
    "Model: standard\n"
    "\n"
    "## Objective\nTask objective.\n"
    "\n"
    "## Scope\nAllowed scope.\n"
    "\n"
    "## Delta\nRequired changes.\n"
    "\n"
    "## Constraints\nRestrictions.\n"
    "\n"
    "## Acceptance Criteria\nSuccess conditions.\n"
    "\n"
    "## Validation\nRequired checks.\n"
    "\n"
    "END OF TASK\n"
)
PBPASTE = (
    '#!/bin/sh\necho pbpaste >> "$AIEL_FAKE_LOG"\n'
    '[ -n "$AIEL_FAKE_PBPASTE_FAIL" ] && exit 1\ncat "$AIEL_FAKE_CLIP"\n'
)
PBCOPY = (
    '#!/bin/sh\necho pbcopy >> "$AIEL_FAKE_LOG"\n'
    '[ -n "$AIEL_FAKE_PBCOPY_FAIL" ] && exit 1\ncat > "$AIEL_FAKE_CLIP"\n'
)
CLAUDE = '#!/bin/sh\necho claude >> "$AIEL_FAKE_LOG"\n'


def plain_dirs(target: Path) -> None:
    current = REPO
    for part in target.relative_to(REPO).parts:
        current /= part
        if current.is_symlink():
            raise RuntimeError(f"refusing symlinked fixture parent: {current}")
        current.mkdir(exist_ok=True)


class CreateTaskTest(unittest.TestCase):
    def setUp(self) -> None:
        plain_dirs(FIXTURES)
        self.root = Path(tempfile.mkdtemp(prefix="fixture-", dir=FIXTURES))
        subprocess.run(
            ["git", "init", "-q", "-b", "main"], cwd=self.root, check=True, env=BASE_ENV
        )
        (self.root / "scripts").mkdir()
        shutil.copy2(SCRIPT, self.root / "scripts" / "create-task.py")
        (self.root / ".gitignore").write_text("/.local/\n")
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        for name, body in (
            ("pbpaste", PBPASTE),
            ("pbcopy", PBCOPY),
            ("claude", CLAUDE),
        ):
            (bin_dir / name).write_text(body)
            (bin_dir / name).chmod(0o755)
        self.clip = self.root / "clip.bin"
        self.log = self.root / "calls.log"
        self.log.write_text("")
        self.clip.write_bytes(b"ORIGINAL CLIPBOARD\n")
        self.env = {
            **BASE_ENV,
            "PATH": f"{bin_dir}{os.pathsep}{BASE_ENV['PATH']}",
            "AIEL_FAKE_CLIP": str(self.clip),
            "AIEL_FAKE_LOG": str(self.log),
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
        }
        self.assertEqual(
            shutil.which("pbpaste", path=self.env["PATH"]), str(bin_dir / "pbpaste")
        )

    def tearDown(self) -> None:
        for path in [self.root, *self.root.rglob("*")]:
            if not path.is_symlink() and path.is_dir():
                path.chmod(0o755)
        shutil.rmtree(self.root)

    # --- helpers -----------------------------------------------------------------------

    def cli(
        self,
        *args: str,
        stdin: bytes | None = None,
        clipboard: bytes | None = None,
        **env: str,
    ) -> tuple[int, str, str]:
        if clipboard is not None:
            self.clip.write_bytes(clipboard)
        done = subprocess.run(
            [sys.executable, "-B", "scripts/create-task.py", *args],
            cwd=self.root,
            input=stdin if stdin is not None else b"",
            capture_output=True,
            check=False,
            env={**self.env, **env},
        )
        return done.returncode, done.stdout.decode(), done.stderr.decode()

    def calls(self) -> list[str]:
        return self.log.read_text().split()

    def tasks(self) -> list[str]:
        folder = self.root / ".local" / "tasks"
        return sorted(p.name for p in folder.iterdir()) if folder.exists() else []

    def check(self, raw: bytes | str) -> tuple[int, str, str]:
        data = raw.encode() if isinstance(raw, str) else raw
        return self.cli("--stdin", "--check", stdin=data)

    # --- creation --------------------------------------------------------------------------

    def test_valid_task_is_created_ignored_and_the_clipboard_gets_the_invocation(
        self,
    ) -> None:
        code, out, err = self.cli(clipboard=CANON.encode())
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.tasks(), ["OPT-11.md"])
        self.assertEqual((self.root / ".local/tasks/OPT-11.md").read_text(), CANON)
        self.assertEqual(
            self.clip.read_text(), "/aiel-standard Execute .local/tasks/OPT-11.md"
        )
        self.assertIn("TASK OPT-11 model standard created", out)
        self.assertIn("INVOKE /aiel-standard Execute .local/tasks/OPT-11.md", out)
        self.assertNotIn("Task objective", out)  # task text is never echoed
        self.assertEqual(self.calls(), ["pbpaste", "pbcopy"])
        mode = stat.S_IMODE((self.root / ".local/tasks/OPT-11.md").stat().st_mode)
        self.assertEqual(mode & 0o077, 0)

    def test_all_three_models_produce_their_commands(self) -> None:
        for model in ("simple", "standard", "complex"):
            task = CANON.replace("OPT-11", f"OPT-{model.upper()}").replace(
                "Model: standard", f"Model: {model}"
            )
            code, out, _ = self.cli("--stdin", stdin=task.encode())
            self.assertEqual(code, 0, model)
            self.assertIn(
                f"INVOKE /aiel-{model} Execute .local/tasks/OPT-{model.upper()}.md", out
            )

    def test_supported_and_unsupported_task_ids(self) -> None:
        good = [
            "OPT-07.4A",
            "OPT-10",
            "FIX-3.8-CONTRACT",
            "OPT-07.5-TEST-06",
            "AB1",
            "X",
        ]
        for task_id in good:
            code, out, err = self.check(CANON.replace("OPT-11", task_id, 1))
            self.assertEqual(code, 0, (task_id, err))
            self.assertIn(
                f"INVOKE /aiel-standard Execute .local/tasks/{task_id}.md", out
            )
        bad = [
            "opt-10", "OPT_10", "OPT-", "-OPT", "OPT..1", "OPT-1.", "OPT/1", "../X",
            "OPT 10", "1OPT", "OPT-ÄÖ", "A" * 65, "OPT-1 OPT-2",
        ]  # fmt: skip
        for task_id in bad:
            code, _, _ = self.check(CANON.replace("OPT-11", task_id, 1))
            self.assertEqual(code, 3, task_id)
        self.assertFalse((self.root / ".local").exists())

    def test_line_endings_are_normalized_and_nothing_else_changes(self) -> None:
        raw = CANON.replace("\n", "\r\n") + "\r\n\r\n\n"
        self.assertEqual(self.cli("--stdin", stdin=raw.encode())[0], 0)
        self.assertEqual((self.root / ".local/tasks/OPT-11.md").read_text(), CANON)

    def test_fenced_markdown_and_ordinary_markdown_are_handled(self) -> None:
        fenced = (
            "```\n## Delta\nModel: simple\n# Title\nEND OF TASK\n```\n"
            "````md\n```\n## Scope\n```\n````\n"
            "~~~python\nEND OF TASK\n~~~\n"
        )
        table = "| a | b |\n|---|---|\n| 1 | 2 |\n\n### Sub heading\n- item `code`\n"
        task = CANON.replace("Task objective.", fenced).replace(
            "Required changes.", table
        )
        self.assertEqual(self.cli("--stdin", stdin=task.encode())[0], 0)
        self.assertEqual((self.root / ".local/tasks/OPT-11.md").read_text(), task)
        in_validation = CANON.replace("OPT-11", "OPT-12").replace(
            "Required checks.", "```\nEND OF TASK\n```"
        )
        self.assertEqual(self.check(in_validation)[0], 0)

    def test_task_text_is_data_never_executed(self) -> None:
        text = CANON.replace(
            "Task objective.", "$(touch pwned) `touch pwned2` ; touch pwned3"
        )
        self.assertEqual(self.cli(clipboard=text.encode())[0], 0)
        for name in ("pwned", "pwned2", "pwned3"):
            self.assertFalse((self.root / name).exists())
        self.assertNotIn("claude", self.calls())

    # --- rejected tasks ------------------------------------------------------------------------

    def test_invalid_tasks_are_rejected_and_nothing_changes(self) -> None:
        def swap(text: str, first: str, second: str) -> str:
            return (
                text.replace(first, "@@").replace(second, first).replace("@@", second)
            )

        delta = "## Delta\nRequired changes.\n\n"
        scope = "## Scope\nAllowed scope.\n\n"
        cases: dict[str, bytes | str] = {
            "empty": b"",
            "whitespace": b"  \n\n",
            "oversized": CANON.replace("Task objective.", "x" * 70000),
            "invalid utf-8": CANON.encode().replace(b"Task objective.", b"\xff\xfe"),
            "NUL": CANON.replace("Task objective.", "a\x00b"),
            "bare CR": CANON.replace("Task objective.", "a\rb"),
            "no header": CANON.split("\n", 1)[1],
            "header not first": "\n" + CANON,
            "hyphen header": CANON.replace(" — ", " - ", 1),
            "second title": CANON.replace("Task objective.", "# Another\ntext"),
            "no model": CANON.replace("Model: standard\n", ""),
            "unknown model": CANON.replace("Model: standard", "Model: fast"),
            "capitalized model": CANON.replace("Model: standard", "Model: Standard"),
            "model trailing space": CANON.replace(
                "Model: standard", "Model: standard "
            ),
            "duplicate model": CANON.replace(
                "Model: standard\n", "Model: standard\nModel: simple\n"
            ),
            "model after a section": CANON.replace("Model: standard\n", "").replace(
                "Task objective.", "Task objective.\nModel: standard"
            ),
            "missing section": CANON.replace(delta, ""),
            "duplicate section": CANON.replace(delta, scope + delta),
            "reordered sections": swap(CANON, scope, delta),
            "extra section": CANON.replace(
                "## Validation", "## Notes\nx\n\n## Validation"
            ),
            "empty section": CANON.replace("Required changes.\n", ""),
            "no end marker": CANON.replace("END OF TASK\n", ""),
            "text after end marker": CANON + "\ntrailing\n",
            "lowercase end marker": CANON.replace("END OF TASK", "end of task"),
            "end marker with spaces": CANON.replace("END OF TASK", "END OF TASK "),
            "duplicate end marker": CANON.replace(
                "Task objective.", "x\nEND OF TASK\ny"
            ),
            "truncated": CANON[:120],
            "unclosed fence": CANON.replace("Task objective.", "```\ncode"),
            "unclosed tilde fence": CANON.replace("Task objective.", "~~~\ncode"),
            "mismatched fence": CANON.replace("Task objective.", "```\ncode\n~~~"),
            "end only inside fence": CANON.replace(
                "END OF TASK\n", "```\nEND OF TASK\n```\n"
            ),
        }
        for label, raw in cases.items():
            with self.subTest(label):
                before = self.clip.read_bytes()
                code, out, err = self.check(raw)
                self.assertEqual(code, 3, (out, err))
                self.assertTrue(err.startswith("error: "))
                self.assertNotIn("Task objective", err + out)
                self.assertEqual(self.clip.read_bytes(), before)
        self.assertFalse((self.root / ".local").exists())
        self.assertEqual(self.calls(), [])

    # --- OPT-10A regressions ---------------------------------------------------------

    VARIANTS: ClassVar[dict[str, str]] = {
        "one leading space": " ## Scope\n",
        "three leading spaces": "   ## Scope\n",
        "tab separator": "##\tScope\n",
        "space and tab separator": "## \tScope\n",
        "two spaces": "##  Scope\n",
        "closing sequence": "## Scope ##\n",
        "trailing space": "## Scope \n",
    }

    def test_regression_noncanonical_section_headings_are_rejected(self) -> None:
        for label, heading in self.VARIANTS.items():
            with self.subTest(label):
                code, out, err = self.check(CANON.replace("## Scope\n", heading))
                self.assertEqual((code, out), (3, ""), err)
                self.assertRegex(err, r"^error: line 7: (noncanonical|unexpected)")

    def test_regression_duplicate_section_headings_are_rejected(self) -> None:
        variants = {**self.VARIANTS, "exact": "## Scope\n"}
        for label, heading in variants.items():
            with self.subTest(label):
                task = CANON.replace("## Delta\n", f"{heading}Again.\n\n## Delta\n")
                code, _, err = self.check(task)
                self.assertEqual(code, 3, err)
                self.assertRegex(err, r"^error: line 10: ")
        exact = CANON.replace("## Delta\n", "## Scope\nAgain.\n\n## Delta\n")
        self.assertIn("duplicate section", self.check(exact)[2])

    def test_regression_second_titles_are_rejected_in_any_spelling(self) -> None:
        for title in ("# Another", "#\tAnother", " # Another", "   # Another", "#"):
            with self.subTest(title):
                code, _, err = self.check(CANON.replace("Task objective.", title))
                self.assertEqual(code, 3, err)
                self.assertIn("line 5: a second title is not allowed", err)
        for first in (" # OPT-11 — x", "#\tOPT-11 — x", "#OPT-11 — x"):
            self.assertEqual(
                self.check(CANON.replace(CANON.split("\n")[0], first))[0], 3
            )

    def test_regression_code_and_non_headings_remain_valid(self) -> None:
        fenced = "```\n  ## Scope\n##\tScope\n#\tTitle\n## Delta\n```"
        plain = "    ## Scope\n\n\t## Delta\n\n#hashtag\n\n### Sub\n\n#### Deeper"
        for body in (fenced, plain):
            code, _, err = self.check(CANON.replace("Task objective.", body))
            self.assertEqual(code, 0, err)

    def test_regression_validation_errors_never_echo_the_input(self) -> None:
        marker = "SYNTHETIC-MARKER-7e1c"
        cases = {
            "unexpected section": CANON.replace(
                "## Validation", f"## {marker}\nx\n\n## Validation"
            ),
            "replaced section": CANON.replace("## Delta\n", f"## {marker}\n"),
            "noncanonical heading": CANON.replace("## Scope", f"  ## {marker}"),
            "tab heading": CANON.replace("## Scope", f"##\t{marker}"),
            "second title": CANON.replace("Task objective.", f"# {marker}"),
            "tab title": CANON.replace("Task objective.", f"#\t{marker}"),
            "bad model": CANON.replace("Model: standard", f"Model: {marker}"),
            "duplicate model": CANON.replace(
                "Model: standard\n", f"Model: standard\nModel: {marker}\n"
            ),
            "bad header": CANON.replace(
                "# OPT-11 — Session Recovery Validation", f"# {marker}"
            ),
            "lowercase id": CANON.replace("OPT-11", marker, 1),
            "unclosed fence": CANON.replace("Task objective.", f"```{marker}\ncode"),
            "control character": CANON.replace("Task objective.", f"{marker}\x07"),
            "missing end marker": CANON.replace("END OF TASK\n", f"{marker}\n"),
            "text after end marker": CANON + f"{marker}\n",
        }
        for label, raw in cases.items():
            with self.subTest(label):
                code, out, err = self.check(raw)
                self.assertEqual(code, 3, err)
                self.assertTrue(err.startswith("error: "))
                self.assertNotIn(marker.lower(), (err + out).lower())

    def test_an_unclosed_fence_is_reported_as_a_truncated_task(self) -> None:
        for opener in ("```", "~~~", "````md"):
            code, _, err = self.check(
                CANON.replace("Task objective.", f"{opener}\ncode")
            )
            self.assertEqual(code, 3, opener)
            self.assertIn("code fence is never closed", err)
            self.assertIn("line 5", err)

    def test_validation_failure_preserves_the_clipboard_and_creates_nothing(
        self,
    ) -> None:
        bad = CANON.replace("## Delta\nRequired changes.\n\n", "")
        code, _, err = self.cli(clipboard=bad.encode())
        self.assertEqual(code, 3)
        self.assertIn("missing section: Delta", err)
        self.assertEqual(self.clip.read_bytes(), bad.encode())
        self.assertFalse((self.root / ".local").exists())
        self.assertEqual(self.calls(), ["pbpaste"])

    # --- modes ---------------------------------------------------------------------------------------

    def test_stdin_mode_never_touches_the_clipboard(self) -> None:
        before = self.clip.read_bytes()
        code, out, _ = self.cli("--stdin", stdin=CANON.encode())
        self.assertEqual(code, 0)
        self.assertIn("CLIPBOARD not used (--stdin)", out)
        self.assertEqual((self.clip.read_bytes(), self.calls()), (before, []))

    def test_check_mode_writes_nothing_and_reports_the_destination(self) -> None:
        code, out, _ = self.cli("--check", clipboard=CANON.encode())
        self.assertEqual(code, 0)
        self.assertIn("VALID OPT-11 model standard; destination new", out)
        self.assertIn("CHECK ONLY: nothing written, clipboard not changed", out)
        self.assertEqual(self.clip.read_bytes(), CANON.encode())
        self.assertEqual(self.calls(), ["pbpaste"])
        self.assertFalse((self.root / ".local").exists())
        self.assertEqual(self.cli("--stdin", stdin=CANON.encode())[0], 0)
        code, out, _ = self.check(CANON)
        self.assertIn("destination identical", out)
        code, _, err = self.check(CANON.replace("Task objective.", "different"))
        self.assertEqual(code, 4)
        self.assertIn("different content", err)
        self.assertEqual(self.tasks(), ["OPT-11.md"])

    def test_abbreviated_and_unknown_flags_are_usage_errors(self) -> None:
        for flag in ("--chec", "--std", "--stdi", "--c", "--bogus"):
            code, out, err = self.cli(flag, stdin=CANON.encode())
            self.assertEqual((code, out), (2, ""), flag)
            self.assertIn("unrecognized arguments", err)
        self.assertFalse((self.root / ".local").exists())
        self.assertEqual(self.calls(), [])

    # --- destination protection ------------------------------------------------------------------------

    def test_existing_files_are_reused_when_identical_and_never_overwritten(
        self,
    ) -> None:
        self.assertEqual(self.cli(clipboard=CANON.encode())[0], 0)
        path = self.root / ".local/tasks/OPT-11.md"
        original = path.read_bytes()
        code, out, _ = self.cli(clipboard=CANON.encode())
        self.assertEqual(code, 0)
        self.assertIn("TASK OPT-11 model standard reused", out)
        self.assertEqual(
            self.clip.read_text(), "/aiel-standard Execute .local/tasks/OPT-11.md"
        )
        changed = CANON.replace("Task objective.", "Edited objective.")
        code, _, err = self.cli(clipboard=changed.encode())
        self.assertEqual(code, 4)
        self.assertIn("different content (not overwritten)", err)
        self.assertEqual(
            (path.read_bytes(), self.clip.read_bytes()), (original, changed.encode())
        )
        self.assertEqual(self.tasks(), ["OPT-11.md"])

    def test_symlinks_and_other_unsafe_destinations_are_rejected(self) -> None:
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        target = elsewhere / "target.md"
        target.write_text("keep\n")
        (self.root / ".local/tasks").mkdir(parents=True)
        link = self.root / ".local/tasks/OPT-11.md"
        link.symlink_to(target)
        self.assertEqual(self.check(CANON)[0], 4)
        self.assertEqual(self.cli("--stdin", stdin=CANON.encode())[0], 4)
        self.assertEqual(target.read_text(), "keep\n")
        link.unlink()
        link.mkdir()
        self.assertEqual(self.cli("--stdin", stdin=CANON.encode())[0], 4)
        link.rmdir()
        shutil.rmtree(self.root / ".local/tasks")
        (self.root / ".local/tasks").symlink_to(elsewhere)
        self.assertEqual(self.cli("--stdin", stdin=CANON.encode())[0], 4)
        (self.root / ".local/tasks").unlink()
        shutil.rmtree(self.root / ".local")
        (self.root / ".local").symlink_to(elsewhere)
        self.assertEqual(self.cli("--stdin", stdin=CANON.encode())[0], 4)
        self.assertEqual(sorted(p.name for p in elsewhere.iterdir()), ["target.md"])

    def test_the_destination_must_be_ignored_by_git(self) -> None:
        (self.root / ".gitignore").write_text("/other/\n")
        code, _, err = self.cli(clipboard=CANON.encode())
        self.assertEqual(code, 4)
        self.assertIn("is not ignored by Git", err)
        self.assertEqual(self.clip.read_bytes(), CANON.encode())
        self.assertFalse((self.root / ".local").exists())
        self.assertEqual(self.check(CANON)[0], 4)

    # --- clipboard failures --------------------------------------------------------------------------------

    def test_clipboard_read_failures_create_nothing(self) -> None:
        code, _, err = self.cli(AIEL_FAKE_PBPASTE_FAIL="1")
        self.assertEqual(code, 5)
        self.assertIn("use --stdin", err)
        code, _, err = self.cli(PATH="/nonexistent")
        self.assertEqual(code, 5)
        self.assertIn("pbpaste is unavailable", err)
        self.assertFalse((self.root / ".local").exists())

    def test_clipboard_write_failure_keeps_the_task_and_prints_the_invocation(
        self,
    ) -> None:
        code, out, _ = self.cli(clipboard=CANON.encode(), AIEL_FAKE_PBCOPY_FAIL="1")
        self.assertEqual(code, 6)
        self.assertIn("CLIPBOARD WRITE FAILED: pbcopy failed (exit 1)", out)
        self.assertIn("INVOKE /aiel-standard Execute .local/tasks/OPT-11.md", out)
        self.assertEqual((self.root / ".local/tasks/OPT-11.md").read_text(), CANON)
        self.assertEqual(self.clip.read_bytes(), CANON.encode())
        code, out, _ = self.cli()  # the retry reuses the identical file
        self.assertEqual(code, 0)
        self.assertIn("reused", out)
        self.assertEqual(
            self.clip.read_text(), "/aiel-standard Execute .local/tasks/OPT-11.md"
        )

    # --- atomic publication ---------------------------------------------------------------------------------

    def load(self) -> Any:
        spec = importlib.util.spec_from_file_location(
            "create_task_fixture", self.root / "scripts" / "create-task.py"
        )
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def run_module(self, module: Any, raw: bytes) -> int:
        stdin = io.TextIOWrapper(io.BytesIO(raw))
        with (
            mock.patch.object(sys, "stdin", stdin),
            mock.patch("sys.stderr", io.StringIO()),
            mock.patch("sys.stdout", io.StringIO()),
        ):
            return int(module.main(["--stdin"]))

    def test_a_failed_publication_leaves_no_partial_file_or_temp(self) -> None:
        module = self.load()
        with mock.patch("os.link", side_effect=OSError(errno.EIO, "disk")):
            self.assertEqual(self.run_module(module, CANON.encode()), 4)
        self.assertEqual(self.tasks(), [])

    def test_a_concurrent_creation_is_reused_or_rejected_never_overwritten(
        self,
    ) -> None:
        module = self.load()
        real_link = os.link
        destination = self.root / ".local/tasks/OPT-11.md"

        def racing(content: str) -> Callable[[str, str], None]:
            def link(src: str, dst: str) -> None:
                Path(dst).write_text(content)
                real_link(src, dst)  # raises FileExistsError

            return link

        with mock.patch("os.link", side_effect=racing(CANON)):
            self.assertEqual(self.run_module(module, CANON.encode()), 0)
        destination.unlink()
        other = "someone else's content\n"
        with mock.patch("os.link", side_effect=racing(other)):
            self.assertEqual(self.run_module(module, CANON.encode()), 4)
        self.assertEqual(destination.read_text(), other)
        self.assertEqual(self.tasks(), ["OPT-11.md"])

    # --- the project template ----------------------------------------------------------------------------------

    def test_the_project_template_follows_the_canonical_structure(self) -> None:
        template = TEMPLATE.read_text()
        code, _, err = self.check(template)
        self.assertEqual(code, 3, "an unfilled template must not validate")
        self.assertIn("task ID", err)
        filled = template.replace(
            "# <ID> — <title>", "# OPT-90 — Filled template"
        ).replace("Model: <simple | standard | complex>", "Model: complex")
        code, out, err = self.check(filled)
        self.assertEqual(code, 0, err)
        self.assertIn("INVOKE /aiel-complex Execute .local/tasks/OPT-90.md", out)


if __name__ == "__main__":
    unittest.main(verbosity=1)
