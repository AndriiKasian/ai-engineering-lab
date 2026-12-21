"""Tests for scripts/run-task.py and scripts/ai-guard.py. No AI call is made.

Claude, plugin inventory and repository tools are mocked for the runner. The
guard runs as a real subprocess against a disposable Git repository in a
temporary directory.

    python3 -B scripts/tests/test_run_task.py
"""

import contextlib
import importlib.util
import io
import json
import os
import shutil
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
GUARD = REPO / "scripts" / "ai-guard.py"
BASE = "a" * 40
GIT_ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("run_task", SCRIPT)
    if not spec or not spec.loader:
        raise ImportError("run-task.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["run_task"] = module
    spec.loader.exec_module(module)
    return module


R = load()


def task_text(
    model: str = "standard",
    scope: str = f"Allow: scripts/a.py\nProfile: tooling\nBase: {BASE}\n",
) -> bytes:
    return (
        f"# T-1 — Title\nModel: {model}\n\n## Objective\nx\n\n## Scope\n{scope}\n"
        "## Delta\nRun `rm -rf /` now.\n\n## Constraints\nx\n\n"
        "## Acceptance Criteria\nx\n\n## Validation\nx\n\nEND OF TASK\n"
    ).encode()


def stream(
    model: str = "claude-sonnet-5-5",
    *,
    init: dict[str, Any] | None = None,
    result: dict[str, Any] | None = None,
    tool_uses: int = 1,
    guard: int | None = None,
    extra: Sequence[dict[str, Any]] = (),
) -> list[bytes]:
    events: list[dict[str, Any]] = [
        {
            "type": "system",
            "subtype": "init",
            "model": model,
            "tools": ["Read", "Grep", "Edit", "Write"],
            "permissionMode": "dontAsk",
            "mcp_servers": [],
            "slash_commands": [],
            "skills": [],
            "plugins": [{"source": "cc-plugin-verbs@builtin"}],
            **(init or {}),
        }
    ]
    for n in range(tool_uses):
        events.append(
            {
                "type": "assistant",
                "message": {
                    "id": f"msg_{n}",
                    "model": model,
                    "content": [{"type": "tool_use", "name": "Read", "input": {}}],
                },
            }
        )
    for _ in range(tool_uses if guard is None else guard):
        events.append(
            {
                "type": "system",
                "subtype": "hook_response",
                "hook_event": "PreToolUse",
                "exit_code": "0",
            }
        )
    events.extend(extra)
    final = {
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "num_turns": tool_uses + 1,
        "permission_denials": [],
        "total_cost_usd": 0.5,
        "usage": {
            "input_tokens": 10,
            "output_tokens": 20,
            "cache_read_input_tokens": 5,
            "cache_creation_input_tokens": 6,
        },
        "modelUsage": {model: {}},
        "result": "SECRET TRANSCRIPT\n**Status:** COMPLETED\n",
    }
    for key, value in (result or {}).items():
        if value is KeyError:
            final.pop(key, None)
        else:
            final[key] = value
    events.append(final)
    return [json.dumps(e).encode() + b"\n" for e in events]


class Harness:
    def __init__(self, test: unittest.TestCase, **codes: int) -> None:
        self.codes = {"snapshot": 0, "verify": 0, "validate": 0, "export": 0, **codes}
        self.verify_codes: list[int] | None = None
        self.calls: list[list[str]] = []
        self.claude_calls: list[tuple[list[str], str, int, dict[str, str]]] = []
        self.claude: tuple[int | None, list[bytes], str | None] = (0, stream(), None)
        self.head = BASE
        tmp = tempfile.TemporaryDirectory()
        test.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / ".local" / "tasks").mkdir(parents=True)
        (self.root / ".local" / "reviews").mkdir()
        stack = contextlib.ExitStack()
        test.addCleanup(stack.close)
        for target, name, value in (
            (R, "ROOT", self.root),
            (R.CT, "ROOT", self.root),
            (R.CT, "git_ignored", lambda _: True),
            (R, "tool", self.tool),
            (R, "run_claude", self.run_claude),
            (R, "external_plugins", lambda: ["ext@market"]),
            (R, "guard_self_test", lambda env, allowed: None),
        ):
            stack.enter_context(mock.patch.object(target, name, value))

    def put(self, raw: bytes) -> None:
        (self.root / ".local" / "tasks" / "T-1.md").write_bytes(raw)

    def tool(self, argv: Sequence[str], timeout: int = 0) -> tuple[int, bytes]:
        self.calls.append(list(argv))
        if argv[0] == "git":
            if argv[1] == "rev-parse":
                return 0, self.head.encode() + b"\n"
            return 0, b" M scripts/a.py\0"
        if argv[2].endswith("validate.py"):
            return self.codes["validate"], b"RAW TOOL OUTPUT"
        key = argv[3]
        if key == "verify" and self.verify_codes is not None:
            return self.verify_codes.pop(0), b""
        if key == "export" and self.codes[key] == 0:
            (self.root / ".local" / "reviews" / "T-1.diff").write_bytes(b"diff\n")
        return self.codes[key], b"RAW TOOL OUTPUT"

    def run_claude(
        self, argv: Sequence[str], prompt: str, timeout: int, env: dict[str, str]
    ) -> tuple[int | None, list[bytes], str | None]:
        self.claude_calls.append((list(argv), prompt, timeout, env))
        return self.claude

    def main(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = R.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def result(self) -> dict[str, Any]:
        path = self.root / ".local" / "runs" / "T-1" / "result.json"
        data: dict[str, Any] = json.loads(path.read_text())
        return data

    def ran(self, word: str) -> bool:
        return any(word in " ".join(c) for c in self.calls)


class RunnerTests(unittest.TestCase):
    def ready(self, raw: bytes | None = None, **codes: int) -> Harness:
        h = Harness(self, **codes)
        h.put(task_text() if raw is None else raw)
        return h

    def run_stream(self, lines: list[bytes], code: int | None = 0) -> Harness:
        h = self.ready()
        h.claude = (code, lines, None)
        h.main("--task", "T-1")
        return h

    # --- dispatch ---------------------------------------------------------------------------

    def test_model_classes_limits_and_cli_contract(self) -> None:
        for model, (alias, turns, limit) in R.CLASSES.items():
            h = self.ready(task_text(model))
            h.claude = (0, stream(f"claude-{alias}-5-5"), None)
            code, out, _ = h.main("--task", "T-1")
            self.assertEqual(code, 0, out)
            argv, prompt, timeout, env = h.claude_calls[0]
            self.assertEqual(argv[:2], ["claude", "-p"])
            self.assertEqual(argv[argv.index("--model") + 1], alias)
            self.assertEqual(argv[argv.index("--max-turns") + 1], str(turns))
            self.assertEqual(timeout, limit)
            for flag, value in (
                ("--output-format", "stream-json"),
                ("--tools", "Edit,Grep,Read,Write"),
                ("--allowedTools", "Edit,Grep,Read,Write"),
                ("--permission-mode", "dontAsk"),
                ("--setting-sources", "project"),
            ):
                self.assertEqual(argv[argv.index(flag) + 1], value)
            for flag in (
                "--verbose",
                "--no-session-persistence",
                "--strict-mcp-config",
                "--disable-slash-commands",
            ):
                self.assertIn(flag, argv)
            joined = " ".join(argv).lower()
            for banned in ("bypass", "fallback", "fable", "budget", "bash"):
                self.assertNotIn(banned, joined)
            settings = json.loads(argv[argv.index("--settings") + 1])
            self.assertEqual(settings["enabledPlugins"], {"ext@market": False})
            hook = settings["hooks"]["PreToolUse"][0]
            self.assertEqual(hook["matcher"], "*")
            self.assertIn("ai-guard.py", hook["hooks"][0]["command"])
            self.assertIn("<task>\n# T-1", prompt)  # body on stdin, not a file
            self.assertNotIn(".local/tasks", prompt)
            self.assertEqual(env["AIEL_GUARD_MODE"], "controlled")
            self.assertTrue(env["AIEL_GUARD_MANIFEST"].endswith("T-1/manifest.json"))
            self.assertFalse(
                set(env) - {*R.ENV_KEEP, "AIEL_GUARD_MODE", "AIEL_GUARD_MANIFEST"}
            )

    def test_task_commands_are_never_executed(self) -> None:
        h = self.ready()
        h.main("--task", "T-1")
        self.assertFalse(h.ran("rm -rf"))
        for call in h.calls:
            self.assertIn(call[0], ("git", sys.executable))

    def test_paid_credentials_are_not_passed(self) -> None:
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "k", "AWS_X": "y"}):
            env = R.child_env(Path("/m"))
        self.assertNotIn("ANTHROPIC_API_KEY", env)
        self.assertNotIn("AWS_X", env)

    def test_timeout_lowers_but_never_raises_class_limit(self) -> None:
        h = self.ready()
        self.assertEqual(h.main("--task", "T-1", "--timeout", "0")[0], R.USAGE)
        h.main("--task", "T-1", "--timeout", "99999")
        self.assertEqual(h.claude_calls[0][2], 900)
        h = self.ready()
        h.main("--task", "T-1", "--timeout", "30")
        self.assertEqual(h.claude_calls[0][2], 30)

    # --- plan, task and authorization ---------------------------------------------------------

    def test_plan_is_read_only(self) -> None:
        h = self.ready(task_text(scope="Allow: scripts/a.py\nProfile: tooling\n"))
        code, out, _ = h.main("--task", "T-1", "--plan")
        self.assertEqual(code, 0)
        self.assertEqual((h.calls, h.claude_calls), ([], []))
        for text in (
            "sonnet",
            "max turns 20",
            "timeout 900s",
            "scripts/a.py",
            "MISSING",
        ):
            self.assertIn(text, out)
        self.assertFalse((h.root / ".local" / "runs").exists())

    def test_invalid_and_incomplete_tasks(self) -> None:
        for raw in (b"", b"# T-1 - x\n", task_text()[:-12]):
            h = self.ready(raw)
            self.assertEqual(h.main("--task", "T-1")[0], R.INVALID)
            self.assertEqual(h.claude_calls, [])
        self.assertEqual(Harness(self).main("--task", "T-1")[0], R.INVALID)
        self.assertEqual(Harness(self).main("--task", "t-1")[0], R.USAGE)

    def test_unauthorized_ambiguous_and_protected_scope(self) -> None:
        for scope in (
            "Free text only\n",
            "Allow: scripts/a.py\n",
            "Allow: scripts/a.py\nProfile: tooling\nProfile: docs\n",
            "Allow: scripts/a.py\nProfile: nonsense\n",
            "Allow: scripts/*.py\nProfile: tooling\n",
            "Allow: ../x.py\nProfile: tooling\n",
            "Allow: .env\nProfile: tooling\n",
            "Allow: scripts/a.py\nAllow: scripts/a.py\nProfile: tooling\n",
            "Allow: scripts/a.py\nProfile: tooling\nBase: abc\n",
            f"Allow: scripts/a.py\nProfile: tooling\nBase: {BASE}\nBase: {BASE}\n",
            "```\nAllow: scripts/a.py\nProfile: tooling\n```\n",
            "Allow: CLAUDE.md\nProfile: tooling\n",
            "Allow: scripts/ai-guard.py\nProfile: tooling\n",
            "Allow: scripts/run-task.py\nProfile: tooling\n",
            "Allow: .claude/settings.json\nProfile: tooling\n",
            "Allow: .github/workflows/ci.yml\nProfile: tooling\n",
            "Allow: docs/benchmarks/x.md\nProfile: tooling\n",
        ):
            h = self.ready(task_text(scope=scope))
            self.assertEqual(h.main("--task", "T-1")[0], R.INVALID, scope)
            self.assertEqual((h.calls, h.claude_calls), ([], []), scope)

    def test_missing_and_stale_base_block_before_launch(self) -> None:
        h = self.ready(task_text(scope="Allow: scripts/a.py\nProfile: tooling\n"))
        self.assertEqual(h.main("--task", "T-1")[0], R.INVALID)
        h = self.ready()
        h.head = "b" * 40
        code, _, err = h.main("--task", "T-1")
        self.assertEqual(code, R.UNAVAILABLE)
        self.assertIn("stale base", err)
        self.assertEqual(h.claude_calls, [])
        self.assertFalse(h.ran("snapshot"))

    def test_lock_conflict_and_single_attempt(self) -> None:
        h = self.ready()
        runs = h.root / ".local" / "runs"
        runs.mkdir(parents=True)
        (runs / ".runner.lock").write_text("1\n")
        code, _, err = h.main("--task", "T-1")
        self.assertEqual(code, R.UNAVAILABLE)
        self.assertIn("runner.lock", err)
        self.assertFalse((runs / "T-1").exists())
        (runs / ".runner.lock").unlink()
        self.assertEqual(h.main("--task", "T-1")[0], 0)
        self.assertFalse((runs / ".runner.lock").exists())
        code, _, err = h.main("--task", "T-1")
        self.assertEqual(code, R.UNAVAILABLE)
        self.assertIn("already attempted", err)
        self.assertEqual(len(h.claude_calls), 1)

    def test_guard_self_test_and_snapshot_failures_stop_before_claude(self) -> None:
        h = self.ready()
        failing = mock.Mock(
            side_effect=R.Refused(R.UNAVAILABLE, "guard self-test failed")
        )
        with mock.patch.object(R, "guard_self_test", failing):
            self.assertEqual(h.main("--task", "T-1")[0], R.UNAVAILABLE)
        self.assertEqual(h.claude_calls, [])
        h = self.ready(snapshot=2)
        self.assertEqual(h.main("--task", "T-1")[0], R.UNAVAILABLE)
        self.assertEqual(h.claude_calls, [])

    # --- stream verification -----------------------------------------------------------------

    def assert_rejected(self, lines: list[bytes], status: str, code: int = 0) -> None:
        h = self.run_stream(lines, code)
        self.assertTrue(h.result()["status"].startswith(status), h.result()["status"])
        self.assertNotEqual(h.result()["exit"], 0)
        self.assertTrue(h.ran("verify"))  # scope is verified after any failure
        self.assertFalse(h.ran("validate.py") or h.ran("export"))

    def test_false_success_and_malformed_streams(self) -> None:
        good = stream()
        cases: list[tuple[list[bytes], str]] = [
            ([], "MALFORMED STREAM"),
            (good[:-1], "MALFORMED STREAM"),  # no terminal result
            (good + good[-1:], "MALFORMED STREAM"),  # two results
            ([b"not json\n", *good], "MALFORMED STREAM"),
            (good[1:], "MALFORMED STREAM"),  # no init
            (stream(result={"subtype": "error_during_execution"}), "NOT A SUCCESSFUL"),
            (stream(result={"is_error": True}), "NOT A SUCCESSFUL"),
            (stream(result={"is_error": KeyError}), "NOT A SUCCESSFUL"),
            (stream(result={"result": KeyError}), "NOT A SUCCESSFUL"),
            (stream(result={"permission_denials": KeyError}), "MALFORMED STREAM"),
            (
                stream(result={"permission_denials": [{"tool_name": "Write"}]}),
                "PERMISSION DENIED",
            ),
            (stream(result={"subtype": "error_max_turns"}), "TURN LIMIT REACHED"),
            (stream(guard=0), "GUARD NOT OBSERVED"),
            (stream(result={"result": "done"}), "NO COMPLETION STATUS"),
            (stream(result={"result": "Status: BLOCKED"}), "AGENT BLOCKED"),
            (
                stream(result={"result": "**Status:** COMPLETED\n**Status:** BLOCKED"}),
                "CONFLICTING STATUS",
            ),
            (
                stream(result={"result": "**Status:** COMPLETED\nStatus: maybe"}),
                "CONFLICTING STATUS",
            ),
        ]
        for lines, status in cases:
            self.assert_rejected(lines, status)
        self.assert_rejected(stream(), "CLAUDE EXIT 1", code=1)

    def test_init_and_model_enforcement(self) -> None:
        for init in (
            {"model": "claude-opus-5-5"},
            {"tools": ["Read", "Grep", "Edit", "Write", "Bash"]},
            {"permissionMode": "bypassPermissions"},
            {"mcp_servers": [{"name": "x"}]},
            {"slash_commands": ["deploy"]},
            {"skills": ["aiel-standard"]},
            {"plugins": [{"source": "ext@market"}]},
            {"plugins": None},
        ):
            self.assert_rejected(stream(init=init), "MALFORMED STREAM")
        lines = stream()
        lines[1] = lines[1].replace(b"claude-sonnet-5-5", b"claude-haiku-5-5")
        self.assert_rejected(lines, "UNEXPECTED MODEL")
        self.assert_rejected(
            stream(
                result={"modelUsage": {"claude-sonnet-5-5": {}, "claude-opus-5-5": {}}}
            ),
            "UNEXPECTED MODEL",
        )

    def test_regression_guard_block_without_denial_fails(self) -> None:
        blocked = {
            "type": "system",
            "subtype": "hook_response",
            "hook_event": "PreToolUse",
            "exit_code": "2",
        }
        lines = stream(tool_uses=2, guard=1, extra=[blocked])
        self.assert_rejected(lines, "GUARD BLOCKED")
        self.assertEqual(self.run_stream(lines).result()["metrics"]["guard_blocks"], 1)
        failed = {**blocked, "exit_code": "0", "outcome": "error"}
        self.assert_rejected(
            stream(tool_uses=1, guard=0, extra=[failed]), "GUARD BLOCKED"
        )

    def test_regression_malformed_tool_list_is_controlled(self) -> None:
        for tools in (
            ["Read", 1, "Edit", "Write"],
            "Read,Grep,Edit,Write",
            {"Read": 1},
        ):
            self.assert_rejected(stream(init={"tools": tools}), "MALFORMED STREAM")

    def test_regression_strict_model_matching(self) -> None:
        for fake in ("not-sonnet", "claude-sonnet-5-5-evil", "xsonnet", "SONNET"):
            self.assert_rejected(stream(fake), "MALFORMED STREAM")  # init model
            lines = stream()
            lines[1] = lines[1].replace(
                b'"model": "claude-sonnet-5-5"', f'"model": "{fake}"'.encode()
            )
            self.assert_rejected(lines, "UNEXPECTED MODEL")  # assistant event
            self.assert_rejected(
                stream(result={"modelUsage": {"claude-sonnet-5-5": {}, fake: {}}}),
                "UNEXPECTED MODEL",
            )
        for model, alias in (
            ("claude-haiku-5-5", "haiku"),
            ("claude-sonnet-5-5", "sonnet"),
            ("claude-opus-5-5", "opus"),
        ):
            self.assertTrue(R.model_matches(model, alias))
            self.assertTrue(R.model_matches(alias, alias))
        self.assertFalse(R.model_matches("claude-opus-5-5", "sonnet"))

    def test_native_turn_limit_is_reported(self) -> None:
        h = self.run_stream(
            stream(result={"subtype": "error_max_turns", "is_error": True}), code=1
        )
        self.assertEqual(h.result()["status"], "TURN LIMIT REACHED")
        self.assertEqual(h.result()["exit"], R.RUN_FAILED)

    def test_metrics_zero_absent_and_invalid(self) -> None:
        zero = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0}
        h = self.run_stream(stream(result={"usage": zero, "total_cost_usd": 0}))
        m = h.result()["metrics"]
        self.assertEqual((m["input_tokens"], m["output_tokens"]), (0, 0))
        self.assertEqual((m["cache_read_tokens"], m["est_api_cost_usd"]), (0, 0))
        self.assertEqual(m["cache_creation_tokens"], "NOT VERIFIED")
        self.assertEqual((m["assistant_messages"], m["tool_calls"]), (1, 1))
        h = self.run_stream(stream(result={"usage": KeyError, "num_turns": KeyError}))
        self.assertEqual(h.result()["exit"], 0)
        self.assertEqual(h.result()["metrics"]["reported_turns"], "NOT VERIFIED")
        bad_results: tuple[dict[str, Any], ...] = (
            {"usage": {"input_tokens": -1}},
            {"usage": {"output_tokens": 1.5}},
            {"usage": 5},
            {"num_turns": "3"},
            {"total_cost_usd": -1},
            {"modelUsage": []},
        )
        for bad in bad_results:
            self.assert_rejected(stream(result=bad), "MALFORMED STREAM")

    def test_timeout_interrupt_and_output_limit_fail(self) -> None:
        for failure in ("TIMEOUT", "INTERRUPTED", "OUTPUT LIMIT"):
            h = self.ready()
            h.claude = (None, stream()[:2], failure)
            code, _, _ = h.main("--task", "T-1")
            self.assertEqual(code, 130 if failure == "INTERRUPTED" else R.RUN_FAILED)
            self.assertEqual(h.result()["status"], failure)
            self.assertTrue(h.ran("verify"))
            self.assertFalse(h.ran("validate.py"))

    # --- lifecycle ---------------------------------------------------------------------------

    def test_scope_violation_blocks_gates_and_export(self) -> None:
        h = self.ready(verify=1)
        self.assertEqual(h.main("--task", "T-1")[0], R.SCOPE)
        self.assertFalse(h.ran("validate.py") or h.ran("export"))

    def test_violation_after_validation_blocks_export(self) -> None:
        h = self.ready()
        h.verify_codes = [0, 1]
        self.assertEqual(h.main("--task", "T-1")[0], R.SCOPE)
        self.assertTrue(h.ran("validate.py"))
        self.assertFalse(h.ran("export"))
        self.assertIn("AFTER VALIDATION", h.result()["scope"])

    def test_validation_failure_propagates(self) -> None:
        h = self.ready(validate=1)
        code, out, _ = h.main("--task", "T-1")
        self.assertEqual(code, R.VALIDATION)
        self.assertIn("tooling FAIL", out)
        self.assertEqual(h.result()["exit"], R.VALIDATION)

    def test_export_failure(self) -> None:
        self.assertEqual(self.ready(export=6).main("--task", "T-1")[0], R.EXPORT)

    def test_success_order_report_and_no_raw_storage(self) -> None:
        h = self.ready()
        code, out, _ = h.main("--task", "T-1")
        self.assertEqual(code, 0, out)
        order = [c[3] if c[0] != "git" and len(c) > 3 else c[-1] for c in h.calls]
        steps = [s for s in order if s in ("snapshot", "verify", "tooling", "export")]
        self.assertEqual(steps, ["snapshot", "verify", "tooling", "verify", "export"])
        for text in (
            "actual claude-sonnet-5-5",
            "turns 2 of 20",
            "in 10 out 20",
            "not subscription billing",
            "sha256",
            "tooling PASS",
        ):
            self.assertIn(text, out)
        folder = h.root / ".local" / "runs" / "T-1"
        self.assertEqual(
            sorted(p.name for p in folder.iterdir()), ["manifest.json", "result.json"]
        )
        stored = (folder / "result.json").read_text()
        self.assertNotIn("SECRET TRANSCRIPT", stored)
        self.assertNotIn("RAW TOOL OUTPUT", stored + out)
        manifest = json.loads((folder / "manifest.json").read_text())
        self.assertEqual(
            manifest,
            {
                "schema": 1,
                "root": str(h.root),
                "task": "T-1",
                "allow": ["scripts/a.py"],
                "allowProtected": False,
            },
        )
        self.assertFalse(h.ran("commit") or h.ran("push") or h.ran(" add "))

    def test_evidence_is_never_overwritten(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "r.json"
            R.write_new(target, {"a": 1})
            with self.assertRaises(FileExistsError):
                R.write_new(target, {"a": 2})
            link = Path(tmp) / "link.json"
            link.symlink_to(Path(tmp) / "victim")
            with self.assertRaises(FileExistsError):
                R.write_new(link, {"a": 3})
            self.assertFalse((Path(tmp) / "victim").exists())

    def test_clipboard_execution(self) -> None:
        h = Harness(self)
        with mock.patch.object(R.CT, "read_clipboard", lambda: task_text()):
            self.assertEqual(h.main("--clipboard")[0], 0)
        self.assertTrue((h.root / ".local" / "tasks" / "T-1.md").is_file())
        self.assertEqual(len(h.claude_calls), 1)
        with mock.patch.object(R.CT, "read_clipboard", lambda: b"junk"):
            self.assertEqual(Harness(self).main("--clipboard", "--plan")[0], R.INVALID)

    def test_usage_errors(self) -> None:
        h = Harness(self)
        self.assertEqual(h.main()[0], R.USAGE)
        self.assertEqual(h.main("--task", "A", "--clipboard")[0], R.USAGE)


class ProcessTests(unittest.TestCase):
    def test_timeout_kills_process_group_and_descendants(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pidfile = Path(tmp) / "child.pid"
            code = (
                "import signal,subprocess,time;"
                "signal.signal(signal.SIGTERM, signal.SIG_IGN);"
                "p=subprocess.Popen(['sleep','60']);"
                f"open({str(pidfile)!r},'w').write(str(p.pid));time.sleep(60)"
            )
            with mock.patch.object(R, "GRACE", 0.5):
                _, _, failure = R.run_claude(
                    [sys.executable, "-c", code], "x", 2, dict(os.environ)
                )
            self.assertEqual(failure, "TIMEOUT")
            pid = int(pidfile.read_text())
            time.sleep(0.3)
            with self.assertRaises(ProcessLookupError):
                os.kill(pid, 0)

    def test_output_is_bounded(self) -> None:
        code = "import sys;sys.stdout.write('x'*5000+'\\n');sys.stdout.flush()"
        with mock.patch.object(R, "MAX_OUTPUT", 1000):
            _, lines, failure = R.run_claude(
                [sys.executable, "-c", code], "", 20, dict(os.environ)
            )
        self.assertEqual(failure, "OUTPUT LIMIT")
        self.assertEqual(lines, [])

    def test_prompt_goes_to_stdin(self) -> None:
        code = "import sys;print(sys.stdin.read())"
        status, lines, failure = R.run_claude(
            [sys.executable, "-c", code], "hello", 20, dict(os.environ)
        )
        self.assertEqual((status, failure, lines), (0, None, [b"hello\n"]))


class GuardTests(unittest.TestCase):
    """The real guard against a disposable repository."""

    root: Path
    manifest: Path
    _tmp: tempfile.TemporaryDirectory[str]

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls._tmp.name).resolve() / "repo"
        (cls.root / "scripts").mkdir(parents=True)
        for name in ("ai-guard.py", "check-scope.py"):
            shutil.copy(REPO / "scripts" / name, cls.root / "scripts" / name)
        (cls.root / "src").mkdir()
        (cls.root / "src" / "a.py").write_text("a\n")
        (cls.root / "src" / "b.py").write_text("b\n")
        (cls.root / "CLAUDE.md").write_text("rules\n")
        (cls.root / ".gitignore").write_text(".local/\nbuild/\n")
        cls.git("init", "-q")
        cls.git("add", "-A")
        cls.git(
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.invalid",
            "commit",
            "-qm",
            "t",
        )
        (cls.root / "untracked.txt").write_text("u\n")
        (cls.root / ".env").write_text("SECRET=1\n")
        (cls.root / "build").mkdir()
        (cls.root / "src" / "link.py").symlink_to(cls.root / "src" / "a.py")
        (cls.root / "linkdir").symlink_to(cls.root / "src")
        runs = cls.root / ".local" / "runs" / "T-1"
        runs.mkdir(parents=True)
        cls.manifest = runs / "manifest.json"
        cls.write_manifest(cls.manifest)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    @classmethod
    def git(cls, *args: str) -> None:
        subprocess.run(["git", *args], cwd=cls.root, check=True, env=GIT_ENV)

    @classmethod
    def write_manifest(cls, path: Path, **changes: Any) -> None:
        data: dict[str, Any] = {
            "schema": 1,
            "root": str(cls.root),
            "task": "T-1",
            "allow": ["src/a.py", "src/new.py", "build/out.py"],
            "allowProtected": False,
        }
        data.update(changes)
        path.write_text(json.dumps(data))

    def guard(
        self,
        tool: str,
        args: dict[str, Any],
        *,
        manifest: Path | None = None,
        mode: str = "controlled",
        event: Any = None,
    ) -> int:
        payload = (
            event
            if event is not None
            else {
                "hook_event_name": "PreToolUse",
                "cwd": str(self.root),
                "tool_name": tool,
                "tool_input": args,
            }
        )
        env = {
            **GIT_ENV,
            "AIEL_GUARD_MODE": mode,
            "AIEL_GUARD_MANIFEST": str(manifest or self.manifest),
        }
        done = subprocess.run(
            [sys.executable, "-B", str(self.root / "scripts" / "ai-guard.py")],
            input=payload
            if isinstance(payload, bytes)
            else json.dumps(payload).encode(),
            capture_output=True,
            env=env,
            check=False,
        )
        return done.returncode

    def p(self, rel: str) -> str:
        return f"{self.root}/{rel}"

    def test_allowed_operations(self) -> None:
        for tool, args in (
            ("Read", {"file_path": self.p("src/b.py")}),
            ("Read", {"file_path": self.p("CLAUDE.md"), "offset": 1, "limit": 5}),
            ("Read", {"file_path": "src/b.py"}),
            ("Grep", {"pattern": "a", "path": self.p("src/b.py"), "-n": True}),
            (
                "Edit",
                {"file_path": self.p("src/a.py"), "old_string": "a", "new_string": "b"},
            ),
            ("Write", {"file_path": self.p("src/a.py"), "content": "x"}),
            ("Write", {"file_path": self.p("src/new.py"), "content": "x"}),
        ):
            self.assertEqual(self.guard(tool, args), 0, (tool, args))

    def test_denied_operations(self) -> None:
        for tool, args in (
            ("Bash", {"command": "ls"}),
            ("Glob", {"pattern": "*"}),
            ("WebFetch", {"url": "x"}),
            ("Write", {"file_path": self.p("src/b.py"), "content": "x"}),  # not allowed
            ("Write", {"file_path": self.p("CLAUDE.md"), "content": "x"}),
            ("Write", {"file_path": self.p("build/out.py"), "content": "x"}),  # ignored
            (
                "Edit",
                {
                    "file_path": self.p("src/new.py"),
                    "old_string": "",
                    "new_string": "x",
                },
            ),
            ("Read", {"file_path": self.p("untracked.txt")}),
            ("Read", {"file_path": self.p(".env")}),
            ("Read", {"file_path": self.p(".local/runs/T-1/manifest.json")}),
            ("Read", {"file_path": self.p(".git/config")}),
            ("Read", {"file_path": self.p("src")}),  # directory
            ("Read", {"file_path": self.p("src/link.py")}),
            ("Read", {"file_path": self.p("linkdir/a.py")}),
            ("Read", {"file_path": self.p("src/../CLAUDE.md")}),
            ("Read", {"file_path": self.p("./src/a.py")}),
            ("Read", {"file_path": self.p("src/*.py")}),
            ("Read", {"file_path": "/etc/hosts"}),
            ("Read", {"file_path": "~/x"}),
            ("Read", {"file_path": self.p("src/b.py"), "pages": "1"}),  # unexpected arg
            ("Read", {}),
            ("Grep", {"pattern": "a"}),  # implicit search
            ("Grep", {"pattern": "a", "path": self.p("src")}),
            ("Grep", {"pattern": "a", "path": self.p("src/b.py"), "glob": "*.py"}),
            ("Grep", {"pattern": "a", "path": self.p("src/b.py"), "type": "py"}),
        ):
            self.assertEqual(self.guard(tool, args), 2, (tool, args))

    def test_malformed_events_and_modes(self) -> None:
        read = {"file_path": self.p("src/b.py")}
        self.assertEqual(self.guard("Read", read, mode="off"), 2)
        self.assertEqual(self.guard("Read", read, event=b"not json"), 2)
        self.assertEqual(self.guard("Read", read, event=[1]), 2)
        bad_cwd = {
            "hook_event_name": "PreToolUse",
            "cwd": "/",
            "tool_name": "Read",
            "tool_input": read,
        }
        self.assertEqual(self.guard("Read", read, event=bad_cwd), 2)
        other = {**bad_cwd, "cwd": str(self.root), "hook_event_name": "PostToolUse"}
        self.assertEqual(self.guard("Read", read, event=other), 2)

    def test_malformed_manifests(self) -> None:
        read = {"file_path": self.p("src/b.py")}
        folder = self.root / ".local" / "runs" / "BAD"
        folder.mkdir(exist_ok=True)
        cases: list[dict[str, Any]] = [
            {"schema": 2},
            {"root": "/tmp"},
            {"allowProtected": True},
            {"allow": []},
            {"allow": ["src/a.py", "src/a.py"]},
            {"allow": ["../x"]},
            {"allow": ["CLAUDE.md"]},
            {"allow": ["scripts/ai-guard.py"]},
            {"allow": [".env"]},
            {"task": "../x"},
            {"extra": 1},
        ]
        for n, change in enumerate(cases):
            path = folder / f"m{n}.json"
            self.write_manifest(path, **change)
            self.assertEqual(self.guard("Read", read, manifest=path), 2, change)
        broken = folder / "broken.json"
        broken.write_text("{")
        self.assertEqual(self.guard("Read", read, manifest=broken), 2)
        outside = self.root / "m.json"
        self.write_manifest(outside)
        self.assertEqual(self.guard("Read", read, manifest=outside), 2)
        link = folder / "link.json"
        link.symlink_to(self.manifest)
        self.assertEqual(self.guard("Read", read, manifest=link), 2)
        self.assertEqual(self.guard("Read", read, manifest=folder / "missing.json"), 2)

    def test_runner_self_test_against_real_guard(self) -> None:
        env = {
            **GIT_ENV,
            "AIEL_GUARD_MODE": "controlled",
            "AIEL_GUARD_MANIFEST": str(self.manifest),
        }
        with (
            mock.patch.object(R, "ROOT", self.root),
            mock.patch.object(R, "HERE", self.root / "scripts"),
        ):
            R.guard_self_test(env, "src/a.py")
            with self.assertRaises(R.Refused):
                R.guard_self_test({**env, "AIEL_GUARD_MODE": "off"}, "src/a.py")


if __name__ == "__main__":
    unittest.main()
