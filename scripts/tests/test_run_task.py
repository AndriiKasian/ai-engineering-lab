"""Tests for scripts/run-task.py with mocked Claude and tools. No AI call is made.

python3 -B scripts/tests/test_run_task.py
"""

import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "run-task.py"


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("run_task", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["run_task"] = module
    spec.loader.exec_module(module)
    return module


R = load()
HELP = " ".join(R.REQUIRED_FLAGS).encode()


def task_text(
    model: str = "standard",
    scope: str = "Allow: scripts/a.py\nProfile: tooling\n",
    task_id: str = "T-1",
) -> bytes:
    return (
        f"# {task_id} — Title\nModel: {model}\n\n## Objective\nx\n\n## Scope\n{scope}\n"
        "## Delta\nx\n\n## Constraints\nx\n\n## Acceptance Criteria\nx\n\n"
        "## Validation\nx\n\nEND OF TASK\n"
    ).encode()


def good_json(model: str = "claude-sonnet-5-5") -> bytes:
    return json.dumps(
        {
            "is_error": False,
            "subtype": "success",
            "permission_denials": [],
            "num_turns": 3,
            "total_cost_usd": 0.5,
            "usage": {
                "input_tokens": 10,
                "output_tokens": 20,
                "cache_read_input_tokens": 5,
                "cache_creation_input_tokens": 6,
            },
            "modelUsage": {model: {}},
            "result": "SECRET TRANSCRIPT\nTASK STATUS: COMPLETE",
        }
    ).encode()


class Harness:
    def __init__(self, test: unittest.TestCase, **codes: int) -> None:
        self.codes = {"snapshot": 0, "verify": 0, "validate": 0, "export": 0, **codes}
        self.calls: list[list[str]] = []
        self.claude_calls: list[tuple[list[str], str, int]] = []
        self.claude: tuple[int | None, bytes, bool] = (0, good_json(), False)
        self.help = HELP
        tmp = tempfile.TemporaryDirectory()
        test.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / ".local" / "tasks").mkdir(parents=True)
        (self.root / ".local" / "reviews").mkdir()
        self.stack = contextlib.ExitStack()
        test.addCleanup(self.stack.close)
        self.stack.enter_context(
            mock.patch.object(R, "WRITE_RESTRICTIONS_VERIFIED", True)
        )
        self.stack.enter_context(mock.patch.object(R, "ROOT", self.root))
        self.stack.enter_context(mock.patch.object(R.CT, "ROOT", self.root))
        self.stack.enter_context(mock.patch.object(R.CT, "git_ignored", lambda _: True))
        self.stack.enter_context(mock.patch.object(R, "tool", self.tool))
        self.stack.enter_context(mock.patch.object(R, "run_claude", self.run_claude))

    def put(self, raw: bytes, task_id: str = "T-1") -> None:
        (self.root / ".local" / "tasks" / f"{task_id}.md").write_bytes(raw)

    def tool(self, argv: Sequence[str], timeout: int = 0) -> tuple[int, bytes]:
        self.calls.append(list(argv))
        if argv[0] == "claude":
            return 0, self.help
        if argv[0] == "git":
            return 0, b"abc123\n" if argv[1] == "rev-parse" else b" M scripts/a.py\0"
        key = "validate" if argv[2].endswith("validate.py") else argv[3]
        if key == "export" and self.codes[key] == 0:
            (self.root / ".local" / "reviews" / "T-1.diff").write_bytes(b"diff\n")
        return self.codes[key], b"RAW TOOL OUTPUT"

    def run_claude(self, argv: Sequence[str], prompt: str, timeout: int) -> Any:
        self.claude_calls.append((list(argv), prompt, timeout))
        return self.claude

    def main(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = R.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def result(self) -> dict[str, Any]:
        data: dict[str, Any] = json.loads(
            (self.root / ".local" / "runs" / "T-1.json").read_text()
        )
        return data


class RunTaskTests(unittest.TestCase):
    def ready(self, raw: bytes | None = None, **codes: int) -> Harness:
        h = Harness(self, **codes)
        h.put(task_text() if raw is None else raw)
        return h

    def test_model_mapping(self) -> None:
        for model, alias in (
            ("simple", "haiku"),
            ("standard", "sonnet"),
            ("complex", "opus"),
        ):
            h = self.ready(task_text(model))
            h.claude = (0, good_json(f"claude-{alias}-5"), False)
            code, out, _ = h.main("--task", "T-1")
            self.assertEqual(code, 0, out)
            argv = h.claude_calls[0][0]
            self.assertEqual(argv[argv.index("--model") + 1], alias)
            self.assertNotIn("fable", " ".join(argv))

    def test_argv_policy_and_single_attempt(self) -> None:
        h = self.ready()
        self.assertEqual(h.main("--task", "T-1")[0], 0)
        argv, prompt, timeout = h.claude_calls[0]
        self.assertEqual(timeout, 900)
        for flag in (
            "dontAsk",
            "--strict-mcp-config",
            "--no-session-persistence",
            "json",
        ):
            self.assertIn(flag, argv)
        self.assertNotIn("--max-budget-usd", argv)
        self.assertNotIn("--max-turns", argv)
        self.assertFalse(any("bypass" in a.lower() or "Bash" in a for a in argv))
        self.assertIn("scripts/a.py", prompt)
        code, _, err = h.main("--task", "T-1")  # second attempt refused
        self.assertEqual(code, R.UNAVAILABLE)
        self.assertIn("already attempted", err)
        self.assertEqual(len(h.claude_calls), 1)

    def test_max_turns_only_when_supported(self) -> None:
        h = self.ready()
        h.help = HELP + b" --max-turns"
        h.main("--task", "T-1")
        self.assertIn("--max-turns", h.claude_calls[0][0])

    def test_timeout_option_bounds(self) -> None:
        h = self.ready()
        self.assertEqual(h.main("--task", "T-1", "--timeout", "0")[0], R.USAGE)
        self.assertEqual(h.main("--task", "T-1", "--timeout", "99999")[0], R.USAGE)
        self.assertEqual(h.main("--task", "T-1", "--timeout", "30")[0], 0)
        self.assertEqual(h.claude_calls[0][2], 30)

    def test_plan_invokes_nothing(self) -> None:
        h = self.ready()
        code, out, _ = h.main("--task", "T-1", "--plan")
        self.assertEqual(code, 0)
        self.assertEqual((h.calls, h.claude_calls), ([], []))
        for text in ("sonnet", "scripts/a.py", "tooling", "timeout 900", "dontAsk"):
            self.assertIn(text, out)
        self.assertFalse((h.root / ".local" / "runs").exists())

    def test_invalid_and_incomplete_tasks(self) -> None:
        for raw in (
            b"",
            b"# T-1 - x\n",
            task_text()[:-12],
            task_text().replace(b"Model: standard", b"Model: fable"),
        ):
            h = self.ready(raw)
            self.assertEqual(h.main("--task", "T-1")[0], R.INVALID, raw[:20])
            self.assertEqual(h.claude_calls, [])
        h = Harness(self)
        self.assertEqual(h.main("--task", "T-1")[0], R.INVALID)  # missing file
        self.assertEqual(h.main("--task", "t-1")[0], R.USAGE)  # lowercase ID

    def test_unauthorized_and_ambiguous_scope(self) -> None:
        bad_scopes = (
            "Free text only\n",
            "Allow: scripts/a.py\n",
            "Profile: tooling\n",
            "Allow: scripts/a.py\nProfile: tooling\nProfile: docs\n",
            "Allow: scripts/a.py\nProfile: nonsense\n",
            "Allow: scripts/*.py\nProfile: tooling\n",
            "Allow: ../x.py\nProfile: tooling\n",
            "Allow: CLAUDE.md\nProfile: tooling\n",
            "Allow: .env\nProfile: tooling\n",
            "Allow: scripts/a.py\nAllow: scripts/a.py\nProfile: tooling\n",
            "Allow:  scripts/a.py\nProfile: tooling\n",
            "```\nAllow: scripts/a.py\nProfile: tooling\n```\n",
        )
        for scope in bad_scopes:
            h = self.ready(task_text(scope=scope))
            self.assertEqual(h.main("--task", "T-1")[0], R.INVALID, scope)
            self.assertEqual((h.calls, h.claude_calls), ([], []), scope)

    def test_missing_cli_capability_blocks_before_snapshot(self) -> None:
        h = self.ready()
        h.help = b"nothing"
        self.assertEqual(h.main("--task", "T-1")[0], R.UNAVAILABLE)
        self.assertEqual(h.claude_calls, [])
        self.assertFalse(any("snapshot" in c for c in h.calls))

    def test_snapshot_refusal_stops(self) -> None:
        h = self.ready(snapshot=2)
        self.assertEqual(h.main("--task", "T-1")[0], R.UNAVAILABLE)
        self.assertEqual(h.claude_calls, [])

    def test_permission_denial_nonzero_timeout_and_error(self) -> None:
        denied = json.loads(good_json())
        denied["permission_denials"] = [{"tool_name": "Bash"}]
        cases: list[tuple[tuple[int | None, bytes, bool], str]] = [
            ((0, json.dumps(denied).encode(), False), "PERMISSION DENIED"),
            ((3, b"", False), "CLAUDE EXIT 3"),
            ((None, b"", True), "TIMEOUT"),
            ((None, b"", False), "CLAUDE NOT STARTED"),
            (
                (
                    0,
                    json.dumps({**json.loads(good_json()), "is_error": True}).encode(),
                    False,
                ),
                "NOT A SUCCESSFUL RESULT",
            ),
            ((0, good_json("claude-opus-5"), False), "MODEL MISMATCH"),
        ]
        for result, status in cases:
            h = self.ready()
            h.claude = result
            code, _, _ = h.main("--task", "T-1")
            self.assertEqual(code, R.RUN_FAILED, status)
            self.assertEqual(h.result()["status"], status)
            self.assertFalse(any("validate.py" in " ".join(c) for c in h.calls), status)
            self.assertFalse(any("export" in c for c in h.calls), status)

    def envelope(self, **changes: Any) -> bytes:
        data = json.loads(good_json())
        for key, value in changes.items():
            if value is KeyError:
                data.pop(key, None)
            else:
                data[key] = value
        return json.dumps(data).encode()

    def run_with(self, raw: bytes) -> tuple[int, Harness]:
        h = self.ready()
        h.claude = (0, raw, False)
        return h.main("--task", "T-1")[0], h

    def assert_rejected(self, raw: bytes, status: str) -> None:
        code, h = self.run_with(raw)
        self.assertEqual(code, R.RUN_FAILED, raw)
        self.assertEqual(h.result()["status"], status)
        flat = [" ".join(c) for c in h.calls]
        self.assertFalse(any("validate.py" in c or "export" in c for c in flat))
        self.assertTrue(any("verify" in c for c in flat))  # scope still verified

    def test_false_success_envelopes_are_rejected(self) -> None:
        for raw in (
            b"{}",
            b'{"is_error":false,"result":"Status: BLOCKED","permission_denials":[]}',
            b'{"subtype":"error_max_turns","is_error":false}',
        ):
            self.assert_rejected(raw, "NOT A SUCCESSFUL RESULT")
        for change in (
            {"is_error": KeyError},
            {"is_error": "false"},
            {"subtype": KeyError},
            {"subtype": "error_during_execution"},
            {"permission_denials": KeyError},
            {"result": KeyError},
            {"result": 5},
        ):
            self.assert_rejected(self.envelope(**change), "NOT A SUCCESSFUL RESULT")

    def test_agent_completion_contract(self) -> None:
        for text, status in (
            ("done", "NO COMPLETION STATUS"),
            ("", "NO COMPLETION STATUS"),
            ("TASK STATUS: COMPLETE\nmore text", "NO COMPLETION STATUS"),
            ("x\nTASK STATUS: BLOCKED", "AGENT BLOCKED"),
            ("TASK STATUS: BLOCKED\nTASK STATUS: COMPLETE", "AGENT BLOCKED"),
            ("Status: BLOCKED", "NO COMPLETION STATUS"),
        ):
            self.assert_rejected(self.envelope(result=text), status)
        code, _ = self.run_with(self.envelope(result="ok\n\nTASK STATUS: COMPLETE\n"))
        self.assertEqual(code, 0)

    def test_zero_metrics_are_measured_and_absent_are_unverified(self) -> None:
        zero = self.envelope(
            usage={
                "input_tokens": 0,
                "output_tokens": 0,
                "cache_read_input_tokens": 0,
            },
            num_turns=0,
            total_cost_usd=0,
        )
        code, h = self.run_with(zero)
        self.assertEqual(code, 0)
        m = h.result()["metrics"]
        self.assertEqual(
            (m["input_tokens"], m["output_tokens"], m["cache_read_tokens"]), (0, 0, 0)
        )
        self.assertEqual((m["turns"], m["est_api_cost_usd"]), (0, 0))
        self.assertEqual(m["cache_creation_tokens"], "NOT VERIFIED")
        code, h = self.run_with(self.envelope(usage=KeyError, modelUsage=KeyError))
        self.assertEqual(code, 0)
        self.assertEqual(h.result()["metrics"]["input_tokens"], "NOT VERIFIED")
        self.assertEqual(h.result()["metrics"]["actual_model"], "NOT VERIFIED")

    def test_invalid_counters_are_rejected(self) -> None:
        bad: tuple[dict[str, Any], ...] = (
            {"usage": {"input_tokens": -1}},
            {"usage": {"output_tokens": 1.5}},
            {"usage": {"cache_read_input_tokens": "3"}},
            {"usage": {"cache_creation_input_tokens": True}},
            {"usage": 5},
            {"num_turns": -2},
            {"num_turns": "x"},
            {"total_cost_usd": -0.1},
            {"total_cost_usd": "x"},
            {"modelUsage": []},
            {"permission_denials": "none"},
        )
        for change in bad:
            self.assert_rejected(self.envelope(**change), "MALFORMED METRICS")

    def test_writes_blocked_when_restrictions_unverified(self) -> None:
        h = self.ready()
        with mock.patch.object(R, "WRITE_RESTRICTIONS_VERIFIED", False):
            code, out, err = h.main("--task", "T-1")
            self.assertEqual(code, R.UNAVAILABLE)
            self.assertIn("blocked", err)
            self.assertEqual((h.calls, h.claude_calls), ([], []))
            self.assertFalse((h.root / ".local" / "runs").exists())
            code, out, _ = h.main("--task", "T-1", "--plan")
            self.assertEqual(code, 0)
            self.assertIn("WRITES BLOCKED", out)
        self.assertIn("\nWRITE_RESTRICTIONS_VERIFIED = False\n", SCRIPT.read_text())

    def test_grants_are_path_specific(self) -> None:
        h = self.ready()
        h.main("--task", "T-1")
        argv = h.claude_calls[0][0]
        grants = next(a for a in argv if a.startswith("--allowed-tools="))
        self.assertEqual(grants, "--allowed-tools=Read,Glob,Grep,Edit(/scripts/a.py)")
        self.assertNotIn(",Write", grants)
        self.assertNotIn(",Edit,", grants + ",")

    def test_result_publication_is_exclusive_and_symlink_safe(self) -> None:
        h = self.ready()
        h.main("--task", "T-1")
        runs = h.root / ".local" / "runs"
        self.assertEqual(sorted(p.name for p in runs.iterdir()), ["T-1.json"])
        target = h.root / "victim"
        for name in (".T-1.tmp",):  # a predictable name must not be followed
            (runs / name).symlink_to(target)
        R.write_result("T-1", {"a": 1}, first=False)
        self.assertFalse(target.exists())
        self.assertEqual(json.loads((runs / "T-1.json").read_text()), {"a": 1})
        real = os.open
        seen: list[int] = []

        def spy(path: Any, flags: int, mode: int = 0o777) -> int:
            seen.append(flags)
            return real(path, flags, mode)

        with mock.patch.object(R.os, "open", spy):
            R.write_result("T-1", {"b": 2}, first=False)
        self.assertTrue(seen[0] & os.O_EXCL and seen[0] & os.O_NOFOLLOW)
        self.assertEqual(
            [p.name for p in runs.iterdir() if p.name != ".T-1.tmp"], ["T-1.json"]
        )

    def test_scope_violation_skips_validation_and_export(self) -> None:
        h = self.ready(verify=1)
        code, _, _ = h.main("--task", "T-1")
        self.assertEqual(code, R.SCOPE)
        self.assertFalse(any("validate.py" in " ".join(c) for c in h.calls))
        self.assertFalse(any("export" in c for c in h.calls))

    def test_validation_failure(self) -> None:
        h = self.ready(validate=1)
        code, out, _ = h.main("--task", "T-1")
        self.assertEqual(code, R.VALIDATION)
        self.assertIn("FAIL", out)

    def test_export_failure(self) -> None:
        h = self.ready(export=6)
        self.assertEqual(h.main("--task", "T-1")[0], R.EXPORT)

    def test_success_report_and_no_raw_storage(self) -> None:
        h = self.ready()
        code, out, _ = h.main("--task", "T-1")
        self.assertEqual(code, 0)
        for text in (
            "requested sonnet",
            "in 10 out 20",
            "cache read 5",
            "not a subscription charge",
            "sha256",
            "scripts/a.py",
            "PASS",
        ):
            self.assertIn(text, out)
        stored = (h.root / ".local" / "runs" / "T-1.json").read_text()
        self.assertNotIn("SECRET TRANSCRIPT", stored)
        self.assertNotIn("RAW TOOL OUTPUT", stored + out)
        self.assertEqual(h.result()["exit"], 0)
        flat = [" ".join(c) for c in h.calls]
        self.assertFalse(any(w in c for c in flat for w in ("commit", "push", "add ")))

    def test_clipboard_source(self) -> None:
        h = Harness(self)
        with mock.patch.object(R.CT, "read_clipboard", lambda: task_text()):
            self.assertEqual(h.main("--clipboard")[0], 0)
        self.assertTrue((h.root / ".local" / "tasks" / "T-1.md").is_file())
        with mock.patch.object(R.CT, "read_clipboard", lambda: b"junk"):
            self.assertEqual(Harness(self).main("--clipboard", "--plan")[0], R.INVALID)

    def test_usage_errors(self) -> None:
        h = Harness(self)
        self.assertEqual(h.main()[0], R.USAGE)
        self.assertEqual(h.main("--task", "A", "--clipboard")[0], R.USAGE)


class ProcessTests(unittest.TestCase):
    def test_timeout_kills_process_group(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pidfile = Path(tmp) / "child.pid"
            code = (
                "import subprocess,sys,time;"
                "p=subprocess.Popen(['sleep','60']);"
                f"open({str(pidfile)!r},'w').write(str(p.pid));time.sleep(60)"
            )
            _, _, timed_out = R.run_claude([sys.executable, "-c", code], "x", 2)
            self.assertTrue(timed_out)
            pid = int(pidfile.read_text())
            time.sleep(0.3)
            with self.assertRaises(ProcessLookupError):
                os.kill(pid, 0)

    def test_paid_variables_removed_and_prompt_on_stdin(self) -> None:
        code = "import os,sys;print(os.environ.get('ANTHROPIC_API_KEY','none'),sys.stdin.read())"
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "k"}):
            status, out, timed_out = R.run_claude(
                [sys.executable, "-c", code], "hello", 20
            )
        self.assertEqual((status, timed_out), (0, False))
        self.assertEqual(out.decode().strip(), "none hello")

    def test_cli_runs_plan_without_side_effects(self) -> None:
        done = subprocess.run(
            [sys.executable, "-B", str(SCRIPT), "--task", "NOPE-0", "--plan"],
            capture_output=True,
            text=True,
            check=False,
            cwd=REPO,
        )
        self.assertEqual(done.returncode, R.INVALID)


if __name__ == "__main__":
    unittest.main()
