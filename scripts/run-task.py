"""Controlled automatic task runner (docs/AI_ENGINEERING_WORKFLOW.md §4).

    python3 -B scripts/run-task.py --clipboard          run the task on the clipboard
    python3 -B scripts/run-task.py --task ID            run .local/tasks/ID.md
    python3 -B scripts/run-task.py --task ID --plan     show the policy; invoke nothing

The task is parsed and validated by create-task.py. The model class comes only
from its `Model:` line: simple = haiku (8 turns, 300 s), standard = sonnet (20,
900 s), complex = opus (30, 1500 s); no classification, fallback, escalation,
retry, Fable or subagents. Authorization is read only from literal lines inside
`## Scope` (outside code fences):

    Allow: <repository-relative file>     one or more; literal, not protected
    Profile: <validate.py profile>        exactly one
    Base: <full commit>                   required to execute; must equal HEAD

Lifecycle: parse, verify base and scope, exclusive lock, guard self-test and
plugin inventory, check-scope snapshot, one `claude -p` attempt, scope verify
(always, also after a failure), the validation profile, scope verify again,
review export and a compact report. The validated task body goes to Claude on
stdin; no command from the task text is ever executed here.

Claude runs with stream-json, the class's --max-turns, tools Read, Grep, Edit
and Write only, dontAsk, no MCP, no slash commands, project settings only,
external plugins disabled and scripts/ai-guard.py registered as a PreToolUse
hook through inline --settings (preventive: Edit and Write only for the
allowed files). The environment is minimal (no API credentials), the process
runs in its own group with bounded output; timeout or Ctrl+C sends TERM, then
KILL after a grace period. Success requires exit 0, one valid init and one
terminal result (subtype success, is_error false, no permission denials), only
the requested model family, a guard response for every tool call and exactly
one `**Status:** COMPLETED` line in the answer.

Artifacts (metadata only, never transcripts or tool output) go to the ignored
.local/runs/ID/ (created once: one attempt per task); the review is
.local/reviews/ID.diff. Nothing is staged, committed or pushed. Estimated cost
is an API-equivalent figure, not subscription billing; missing metrics are NOT
VERIFIED.

Exit status: 0 success, 1 run failed, 2 usage, 3 invalid or unauthorized task,
4 environment unavailable or refused, 5 scope violation, 6 validation failed,
7 export failed, 130 interrupted.
"""

import argparse
import hashlib
import importlib.util
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import IO, Any, Self

HERE = Path(__file__).resolve().parent
OK, RUN_FAILED, USAGE, INVALID, UNAVAILABLE, SCOPE, VALIDATION, EXPORT = range(8)
INTERRUPTED = 130
NV = "NOT VERIFIED"
CLASSES = {
    "simple": ("haiku", 8, 300),
    "standard": ("sonnet", 20, 900),
    "complex": ("opus", 30, 1500),
}
TOOLS = ("Edit", "Grep", "Read", "Write")
# Exact model identifiers accepted per alias (verified with Claude Code 2.1.353).
MODEL_IDS = {
    "haiku": frozenset({"haiku", "claude-haiku-5-5"}),
    "sonnet": frozenset({"sonnet", "claude-sonnet-5-5"}),
    "opus": frozenset({"opus", "claude-opus-5-5"}),
}
ENV_KEEP = ("PATH", "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "TMPDIR")
MAX_OUTPUT = 16 * 1024 * 1024
MAX_LINE = 4 * 1024 * 1024
GRACE = 5.0
_ALLOW = re.compile(r"Allow: (\S+)")
_PROFILE = re.compile(r"Profile: ([a-z]+)")
_BASE = re.compile(r"Base: ([0-9a-f]{40})")
_STATUS = re.compile(r"\s*(?:\*\*Status:\*\*|Status:)\s*(COMPLETED|BLOCKED)\s*")
_STATUS_ANY = re.compile(r"\s*(?:\*\*Status:\*\*|Status:)")


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        name.replace("-", "_"), HERE / f"{name}.py"
    )
    if not spec or not spec.loader:
        raise ImportError(name)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


CT = _load("create-task")
SC = _load("check-scope")
VA = _load("validate")
GUARD = _load("ai-guard")
ROOT: Path = CT.ROOT


class Refused(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Plan:
    task_id: str
    model_class: str
    requested: str
    max_turns: int
    timeout: int
    allow: tuple[str, ...]
    profile: str
    base: str | None
    prompt: str


@dataclass
class Outcome:
    status: str = "NOT RUN"
    metrics: dict[str, Any] = field(default_factory=dict)


# --- task and authorization ----------------------------------------------------------------


def scope_metadata(text: str) -> tuple[tuple[str, ...], str, str | None]:
    """Allowed paths, validation profile and pinned base from Scope; fail closed."""
    lines = text.split("\n")[:-1]
    skip = CT.code_lines(lines)
    start = next(
        (n for n, line in enumerate(lines, 1) if line == "## Scope" and n not in skip),
        0,
    )
    stop = next(
        (
            n
            for n, line in enumerate(lines, 1)
            if n > start and line.startswith("## ") and n not in skip
        ),
        len(lines) + 1,
    )
    found: dict[str, list[str]] = {"Allow": [], "Profile": [], "Base": []}
    patterns = {"Allow": _ALLOW, "Profile": _PROFILE, "Base": _BASE}
    for n in range(start + 1, stop):
        line = lines[n - 1]
        if n in skip:
            continue
        for key, pattern in patterns.items():
            if line.startswith(f"{key}:"):
                match = pattern.fullmatch(line)
                if not match:
                    raise Refused(INVALID, f"line {n}: malformed {key} line")
                found[key].append(match.group(1))
    allow, profiles, bases = found["Allow"], found["Profile"], found["Base"]
    if not allow:
        raise Refused(INVALID, "no `Allow:` path in Scope: writes are not authorized")
    if len(set(allow)) != len(allow):
        raise Refused(INVALID, "duplicate Allow path")
    if len(profiles) != 1:
        raise Refused(INVALID, "exactly one `Profile:` line is required in Scope")
    if profiles[0] not in VA.PROFILES:
        raise Refused(INVALID, f"unknown validation profile: {profiles[0]}")
    if len(bases) > 1:
        raise Refused(INVALID, "more than one `Base:` line")
    for path in allow:
        try:
            SC.check_allowed_syntax(path)
        except SC.ScopeError as error:
            raise Refused(INVALID, str(error)) from None
        if GUARD.protected(path):
            raise Refused(INVALID, f"protected path is owner-controlled: {path}")
    return tuple(allow), profiles[0], bases[0] if bases else None


def load_task(args: argparse.Namespace) -> Any:
    try:
        if args.clipboard:
            task = CT.parse(CT.read_clipboard())
            if args.plan:
                CT.destination_state(task, create=False)
            else:
                CT.publish(task)  # reuses an identical file; never overwrites
            return task
        if not re.fullmatch(r"[A-Z][A-Z0-9]*(?:[-.][A-Z0-9]+)*", args.task):
            raise Refused(USAGE, "invalid task ID")
        CT.check_folders()
        raw = CT.read_existing(ROOT / ".local" / "tasks" / f"{args.task}.md")
        if raw is None:
            raise Refused(INVALID, f".local/tasks/{args.task}.md does not exist")
        task = CT.parse(raw)
        if task.task_id != args.task:
            raise Refused(INVALID, "task ID does not match the file name")
        if not CT.git_ignored(task.relative):
            raise Refused(UNAVAILABLE, f"{task.relative} is not ignored by Git")
        return task
    except CT.Stop as stop:
        raise Refused(
            INVALID if stop.code == CT.INVALID else UNAVAILABLE, str(stop)
        ) from None


def build_plan(task: Any, timeout: int | None = None) -> Plan:
    allow, profile, base = scope_metadata(task.text)
    model, turns, limit = CLASSES[task.model]
    prompt = (
        "You are running non-interactively under the AI Engineering Lab task "
        "runner. Follow CLAUDE.md; read only the sections of "
        "docs/AI_ENGINEERING_WORKFLOW.md and other files that the task needs. "
        "Tools: Read, Grep (one explicit file), Edit and Write; there is no shell. "
        f"Write only these files: {', '.join(allow)}. The runner verifies scope, "
        f"runs the `{profile}` validation profile and exports the diff after you "
        "finish; do not claim results of checks you did not run. Report per "
        "docs/templates/REPORT.md with exactly one status line, "
        "`**Status:** COMPLETED` or `**Status:** BLOCKED`.\n\n"
        f"<task>\n{task.text}</task>\n"
    )
    return Plan(
        task.task_id,
        task.model,
        model,
        turns,
        min(timeout or limit, limit),
        allow,
        profile,
        base,
        prompt,
    )


def guard_settings(external: Sequence[str]) -> str:
    command = shlex.join([sys.executable, "-B", str(HERE / "ai-guard.py")])
    return json.dumps(
        {
            "enabledPlugins": {plugin: False for plugin in external},
            "hooks": {
                "PreToolUse": [
                    {"matcher": "*", "hooks": [{"type": "command", "command": command}]}
                ]
            },
        },
        sort_keys=True,
    )


def claude_argv(plan: Plan, settings: str) -> list[str]:
    tools = ",".join(sorted(TOOLS))
    return [
        "claude",
        "-p",
        "--model",
        plan.requested,
        "--max-turns",
        str(plan.max_turns),
        "--output-format",
        "stream-json",
        "--verbose",
        "--include-hook-events",
        "--no-session-persistence",
        "--tools",
        tools,
        "--allowedTools",
        tools,
        "--permission-mode",
        "dontAsk",
        "--strict-mcp-config",
        "--disable-slash-commands",
        "--setting-sources",
        "project",
        "--settings",
        settings,
    ]


def show_plan(plan: Plan) -> None:
    print(f"PLAN {plan.task_id} (nothing invoked)")
    print(
        f"MODEL {plan.model_class} -> {plan.requested}; max turns {plan.max_turns}; "
        f"timeout {plan.timeout}s; one attempt; no fallback, escalation, retry or Fable"
    )
    print(
        "TOOLS Read, Grep, Edit, Write; dontAsk; PreToolUse guard; no Bash, MCP, "
        "slash commands or external plugins; project settings only"
    )
    print(f"SCOPE {' '.join(plan.allow)}")
    print(f"VALIDATION profile {plan.profile}")
    print(f"BASE {plan.base or 'MISSING (required to execute)'}")


# --- subprocesses -------------------------------------------------------------------------------


def tool(argv: Sequence[str], timeout: int = 3600) -> tuple[int, bytes]:
    """Run a repository tool without a shell; output is returned, never stored."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        done = subprocess.run(
            list(argv),
            cwd=ROOT,
            capture_output=True,
            stdin=subprocess.DEVNULL,
            check=False,
            timeout=timeout,
            env=env,
        )
    except (OSError, subprocess.TimeoutExpired):
        return 127, b""
    return done.returncode, done.stdout


def child_env(manifest: Path) -> dict[str, str]:
    env = {k: os.environ[k] for k in ENV_KEEP if k in os.environ}
    env["AIEL_GUARD_MODE"] = "controlled"
    env["AIEL_GUARD_MANIFEST"] = str(manifest)
    return env


def _stop_group(proc: "subprocess.Popen[bytes]") -> None:
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(proc.pid, sig)
        except (ProcessLookupError, PermissionError):
            return
        try:
            proc.wait(timeout=GRACE)
            if sig == signal.SIGTERM:
                try:  # descendants may outlive the leader
                    os.killpg(proc.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
            return
        except subprocess.TimeoutExpired:
            continue


def run_claude(
    argv: Sequence[str], prompt: str, timeout: int, env: dict[str, str]
) -> tuple[int | None, list[bytes], str | None]:
    """(exit status, stdout lines, failure). Bounded; the process group is cleaned up."""
    try:
        proc = subprocess.Popen(
            list(argv),
            cwd=ROOT,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError:
        return None, [], "CLAUDE NOT STARTED"
    lines: list[bytes] = []
    overflow: list[str] = []

    def read(stream: IO[bytes]) -> None:
        total = 0
        for line in iter(lambda: stream.readline(MAX_LINE + 1), b""):
            total += len(line)
            if len(line) > MAX_LINE or total > MAX_OUTPUT:
                overflow.append("OUTPUT LIMIT")
                _stop_group(proc)
                break
            lines.append(line)

    assert proc.stdin is not None and proc.stdout is not None
    reader = threading.Thread(target=read, args=(proc.stdout,), daemon=True)
    reader.start()
    failure: str | None = None
    try:
        try:
            proc.stdin.write(prompt.encode())
            proc.stdin.close()
        except BrokenPipeError:
            pass
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            failure = "TIMEOUT"
            _stop_group(proc)
    except KeyboardInterrupt:
        failure = "INTERRUPTED"
        _stop_group(proc)
    reader.join(timeout=GRACE)
    try:  # descendants that kept the group alive after the leader exited
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    return proc.returncode, lines, failure or (overflow[0] if overflow else None)


# --- stream verification ----------------------------------------------------------------------


class Malformed(Exception):
    pass


def _count(source: dict[str, Any], key: str) -> int | str:
    """A measured count (zero is valid), NOT VERIFIED if absent; bad values raise."""
    if key not in source or source[key] is None:
        return NV
    value = source[key]
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise Malformed(key)
    return value


def completion(text: str) -> str:
    """Exactly one Lab report status line (docs/templates/REPORT.md)."""
    lines = text.splitlines()
    statuses = [m.group(1) for m in map(_STATUS.fullmatch, lines) if m]
    if len(statuses) != sum(1 for line in lines if _STATUS_ANY.match(line)):
        return "CONFLICTING STATUS"
    if not statuses:
        return "NO COMPLETION STATUS"
    if len(statuses) > 1:
        return "CONFLICTING STATUS"
    return "OK" if statuses[0] == "COMPLETED" else "AGENT BLOCKED"


def model_matches(model: Any, requested: str) -> bool:
    """Exact alias or canonical ID of the requested family; no substring matching."""
    return isinstance(model, str) and model in MODEL_IDS.get(requested, frozenset())


def check_init(event: dict[str, Any], requested: str) -> None:
    model = event.get("model")
    plugins = event.get("plugins")
    tools = event.get("tools")
    if not model_matches(model, requested):
        raise Malformed("init model is not the requested family")
    if (
        not isinstance(tools, list)
        or not all(isinstance(t, str) for t in tools)
        or sorted(tools) != sorted(TOOLS)
    ):
        raise Malformed("init tools are not exactly the permitted tools")
    if event.get("permissionMode") != "dontAsk":
        raise Malformed("init permission mode is not dontAsk")
    if event.get("mcp_servers") or event.get("slash_commands") or event.get("skills"):
        raise Malformed("init has MCP servers, slash commands or skills")
    if not isinstance(plugins, list) or not all(
        isinstance(p, dict) and str(p.get("source", "")).endswith("@builtin")
        for p in plugins
    ):
        raise Malformed("init has external plugins")


def parse_stream(lines: Sequence[bytes], requested: str) -> Outcome:
    """Verify the whole newline-delimited stream; anything unexpected fails closed."""
    init = 0
    results: list[dict[str, Any]] = []
    message_ids: set[str] = set()
    models: set[str] = set()
    tool_uses = guard_calls = guard_blocks = tool_errors = 0
    try:
        for raw in lines:
            if not raw.strip():
                continue
            try:
                event = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                raise Malformed("stream line is not JSON") from None
            if not isinstance(event, dict) or not isinstance(event.get("type"), str):
                raise Malformed("stream event without type")
            if results:
                raise Malformed("event after the terminal result")
            kind, subtype = event["type"], event.get("subtype")
            if kind == "system" and subtype == "init":
                init += 1
                if init > 1:
                    raise Malformed("more than one init event")
                check_init(event, requested)
            elif not init:
                raise Malformed("event before init")
            elif kind == "system" and subtype == "hook_response":
                if event.get("hook_event") == "PreToolUse":
                    guard_calls += 1
                    guard_blocks += event.get("exit_code") not in (0, "0") or (
                        event.get("outcome", "success") != "success"
                    )
            elif kind == "assistant":
                message = event.get("message")
                if not isinstance(message, dict) or not isinstance(
                    message.get("content"), list
                ):
                    raise Malformed("assistant event without message content")
                if isinstance(message.get("id"), str):
                    message_ids.add(message["id"])
                if isinstance(message.get("model"), str):
                    models.add(message["model"])
                tool_uses += sum(
                    1
                    for c in message["content"]
                    if isinstance(c, dict) and c.get("type") == "tool_use"
                )
            elif kind == "user":
                message = event.get("message")
                content = message.get("content") if isinstance(message, dict) else None
                if isinstance(content, list):
                    tool_errors += sum(
                        1
                        for c in content
                        if isinstance(c, dict)
                        and c.get("type") == "tool_result"
                        and c.get("is_error") is True
                    )
            elif kind == "result":
                results.append(event)
        if not init:
            raise Malformed("no init event")
        if len(results) != 1:
            raise Malformed("no terminal result")
        result = results[0]
        usage = result.get("usage", {})
        if not isinstance(usage, dict):
            raise Malformed("usage")
        usage_models = result.get("modelUsage")
        if usage_models is not None and not isinstance(usage_models, dict):
            raise Malformed("modelUsage")
        cost = result.get("total_cost_usd")
        if cost is not None and (
            isinstance(cost, bool)
            or not isinstance(cost, (int, float))
            or not 0 <= cost < float("inf")
        ):
            raise Malformed("total_cost_usd")
        denials = result.get("permission_denials")
        if not isinstance(denials, list):
            raise Malformed("permission_denials")
        models |= set(usage_models or {})
        metrics: dict[str, Any] = {
            "requested_model": requested,
            "actual_models": sorted(models) or NV,
            "assistant_messages": len(message_ids),
            "reported_turns": _count(result, "num_turns"),
            "tool_calls": tool_uses,
            "tool_errors": tool_errors,
            "guard_responses": guard_calls,
            "guard_blocks": guard_blocks,
            "permission_denials": len(denials),
            "input_tokens": _count(usage, "input_tokens"),
            "output_tokens": _count(usage, "output_tokens"),
            "cache_read_tokens": _count(usage, "cache_read_input_tokens"),
            "cache_creation_tokens": _count(usage, "cache_creation_input_tokens"),
            "est_api_cost_usd": NV if cost is None else cost,
        }
    except Malformed as error:
        return Outcome(f"MALFORMED STREAM ({error})")
    if result.get("subtype") == "error_max_turns":
        return Outcome("TURN LIMIT REACHED", metrics)
    if result.get("subtype") != "success" or result.get("is_error") is not False:
        return Outcome("NOT A SUCCESSFUL RESULT", metrics)
    if denials:
        return Outcome("PERMISSION DENIED", metrics)
    if guard_blocks:
        return Outcome("GUARD BLOCKED", metrics)
    if not models or not all(model_matches(m, requested) for m in models):
        return Outcome("UNEXPECTED MODEL", metrics)
    if guard_calls != tool_uses:
        return Outcome("GUARD NOT OBSERVED FOR EVERY TOOL CALL", metrics)
    if not isinstance(result.get("result"), str):
        return Outcome("NOT A SUCCESSFUL RESULT", metrics)
    return Outcome(completion(result["result"]), metrics)


# --- lifecycle --------------------------------------------------------------------------------


def write_new(path: Path, data: dict[str, Any]) -> None:
    """Exclusive, no-follow creation; previous evidence is never overwritten."""
    payload = (json.dumps(data, indent=2, sort_keys=True) + "\n").encode()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())


def runs_root(task_id: str) -> Path:
    runs = ROOT / ".local" / "runs"
    for part in (ROOT / ".local", runs):
        if part.is_symlink() or (part.exists() and not part.is_dir()):
            raise Refused(UNAVAILABLE, "runs folder path is unsafe")
    runs.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not CT.git_ignored(f".local/runs/{task_id}/result.json"):
        raise Refused(UNAVAILABLE, "runs folder is not ignored by Git")
    return runs


def new_run_dir(runs: Path, task_id: str) -> Path:
    folder = runs / task_id
    try:
        folder.mkdir(mode=0o700)
    except FileExistsError:
        raise Refused(
            UNAVAILABLE, f"{task_id} was already attempted (one attempt only)"
        ) from None
    return folder


class Lock:
    """Exclusive runner lock: one controlled execution per checkout."""

    def __init__(self) -> None:
        self.path = ROOT / ".local" / "runs" / ".runner.lock"

    def __enter__(self) -> Self:
        try:
            fd = os.open(
                self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600
            )
        except FileExistsError:
            raise Refused(
                UNAVAILABLE,
                "another run holds .local/runs/.runner.lock "
                "(remove it only if no run is active)",
            ) from None
        with os.fdopen(fd, "w") as handle:
            handle.write(f"{os.getpid()}\n")
        return self

    def __exit__(self, *_: object) -> None:
        self.path.unlink(missing_ok=True)


def external_plugins() -> list[str]:
    code, out = tool(["claude", "plugin", "list", "--json"], 60)
    try:
        plugins = json.loads(out.decode("utf-8")) if code == 0 else None
    except (UnicodeDecodeError, ValueError):
        plugins = None
    if not isinstance(plugins, list) or not all(
        isinstance(p, dict) and isinstance(p.get("id"), str) for p in plugins
    ):
        raise Refused(UNAVAILABLE, "plugin inventory unavailable")
    return sorted(
        p["id"]
        for p in plugins
        if not p["id"].endswith("@builtin") and p.get("enabled") is not False
    )


def guard_self_test(env: dict[str, str], allowed: str) -> None:
    """The registered guard must block a prohibited tool (exit 2) and allow a write."""

    def probe(tool_name: str, tool_input: dict[str, Any]) -> int:
        event = {
            "hook_event_name": "PreToolUse",
            "cwd": str(ROOT),
            "tool_name": tool_name,
            "tool_input": tool_input,
        }
        try:
            done = subprocess.run(
                [sys.executable, "-B", str(HERE / "ai-guard.py")],
                input=json.dumps(event).encode(),
                capture_output=True,
                env=env,
                cwd=ROOT,
                timeout=30,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return -1
        return done.returncode

    write = {"file_path": str(ROOT / allowed), "content": ""}
    checks = (
        (probe("Bash", {"command": "true"}), 2),
        (probe("Write", {**write, "file_path": str(ROOT / "CLAUDE.md")}), 2),
        (probe("Write", write), 0),
    )
    if any(actual != expected for actual, expected in checks):
        raise Refused(UNAVAILABLE, "guard self-test failed")


def scope(command: str, task_id: str, *extra: str) -> int:
    return tool(
        [sys.executable, "-B", "scripts/check-scope.py", command, task_id, *extra]
    )[0]


def changed_paths(allow: Sequence[str]) -> list[str]:
    code, out = tool(["git", "status", "--porcelain=v1", "-z", "--", *allow], 60)
    if code != 0:
        return []
    return sorted(
        e[3:] for e in out.decode("utf-8", "replace").split("\0") if len(e) > 3
    )


def execute(task: Any, plan: Plan, run: Callable[..., Any] | None = None) -> int:
    run = run or run_claude
    started = time.monotonic()
    head = tool(["git", "rev-parse", "HEAD"], 30)[1].decode().strip()
    if plan.base is None:
        raise Refused(INVALID, "a `Base:` line in Scope is required to execute")
    if head != plan.base:
        raise Refused(UNAVAILABLE, f"stale base: HEAD is {head or 'unknown'}")
    runs = runs_root(task.task_id)
    with Lock():
        folder = new_run_dir(runs, task.task_id)
        manifest = folder / "manifest.json"
        write_new(
            manifest,
            {
                "schema": GUARD.SCHEMA,
                "root": str(ROOT),
                "task": task.task_id,
                "allow": list(plan.allow),
                "allowProtected": False,
            },
        )
        env = child_env(manifest)
        guard_self_test(env, plan.allow[0])
        settings = guard_settings(external_plugins())
        snap = scope(
            "snapshot", task.task_id, *(x for p in plan.allow for x in ("--allow", p))
        )
        if snap != 0:
            raise Refused(
                SCOPE if snap == 1 else UNAVAILABLE, f"snapshot refused (exit {snap})"
            )
        t0 = time.monotonic()
        code, lines, failure = run(
            claude_argv(plan, settings), plan.prompt, plan.timeout, env
        )
        run_seconds = round(time.monotonic() - t0, 1)
        if failure:
            outcome = parse_stream(lines, plan.requested)
            outcome.status = failure
        else:
            outcome = parse_stream(lines, plan.requested)
            if code != 0 and outcome.status in ("OK", "NO COMPLETION STATUS"):
                outcome.status = f"CLAUDE EXIT {code}"
        del lines
        ok_run = outcome.status == "OK" and code == 0
        final = (
            OK if ok_run else (INTERRUPTED if failure == "INTERRUPTED" else RUN_FAILED)
        )
        validation, validation_seconds, review = "NOT RUN", NV, "NOT EXPORTED"
        verify = scope("verify", task.task_id)
        scope_state = "OK" if verify == 0 else f"VIOLATION (exit {verify})"
        if verify != 0:
            final = final or SCOPE
        elif ok_run:
            v0 = time.monotonic()
            vcode = tool([sys.executable, "-B", "scripts/validate.py", plan.profile])[0]
            validation_seconds = str(round(time.monotonic() - v0, 1))
            validation = "PASS" if vcode == 0 else f"FAIL (exit {vcode})"
            if vcode != 0:
                final = VALIDATION
            verify = scope("verify", task.task_id)
            if verify != 0:
                scope_state = f"VIOLATION AFTER VALIDATION (exit {verify})"
                final = SCOPE
            else:
                ecode = scope("export", task.task_id)
                diff = ROOT / ".local" / "reviews" / f"{task.task_id}.diff"
                if ecode == 0 and diff.is_file():
                    digest = hashlib.sha256(diff.read_bytes()).hexdigest()
                    review = f".local/reviews/{task.task_id}.diff sha256 {digest}"
                else:
                    review = f"EXPORT FAILED (exit {ecode})"
                    final = final or EXPORT
        record = {
            "task": task.task_id,
            "base": head,
            "model_class": plan.model_class,
            "max_turns": plan.max_turns,
            "timeout": plan.timeout,
            "status": outcome.status,
            "claude_exit": code,
            "metrics": outcome.metrics,
            "execution_seconds": run_seconds,
            "validation_seconds": validation_seconds,
            "scope": scope_state,
            "validation": f"{plan.profile} {validation}",
            "changed_paths": changed_paths(plan.allow),
            "review": review,
            "total_seconds": round(time.monotonic() - started, 1),
            "exit": final,
        }
        write_new(folder / "result.json", record)
    report(record, plan)
    return final


def report(record: dict[str, Any], plan: Plan) -> None:
    m = record["metrics"]
    models = m.get("actual_models", NV)
    print(f"RUN {record['task']} {record['status']}; exit {record['exit']}")
    print(
        f"MODEL requested {plan.requested}; actual "
        f"{' '.join(models) if isinstance(models, list) else models}; turns "
        f"{m.get('reported_turns', NV)} of {plan.max_turns}; messages "
        f"{m.get('assistant_messages', NV)}; tools {m.get('tool_calls', NV)} "
        f"(guard blocks {m.get('guard_blocks', NV)}, denials {m.get('permission_denials', NV)})"
    )
    print(
        f"TOKENS in {m.get('input_tokens', NV)} out {m.get('output_tokens', NV)} "
        f"cache read {m.get('cache_read_tokens', NV)} created "
        f"{m.get('cache_creation_tokens', NV)}; estimated API-equivalent cost USD "
        f"{m.get('est_api_cost_usd', NV)} (not subscription billing)"
    )
    print(
        f"TIME execution {record['execution_seconds']}s; validation "
        f"{record['validation_seconds']}s; total {record['total_seconds']}s"
    )
    print(f"SCOPE {record['scope']}; VALIDATION {record['validation']}")
    print(f"CHANGED {' '.join(record['changed_paths']) or 'none'}")
    print(f"REVIEW {record['review']}")
    print(f"RESULT .local/runs/{record['task']}/result.json")


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(prog="run-task.py", allow_abbrev=False)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--task", metavar="ID")
    source.add_argument("--clipboard", action="store_true")
    parser.add_argument("--plan", action="store_true", help="show the policy only")
    parser.add_argument(
        "--timeout", type=int, metavar="SECONDS", help="lower the class timeout"
    )
    try:
        args = parser.parse_args(argv)
    except SystemExit as exit_:
        return OK if exit_.code == 0 else USAGE
    if args.timeout is not None and args.timeout < 1:
        print("error: --timeout must be positive", file=sys.stderr)
        return USAGE
    try:
        task = load_task(args)
        plan = build_plan(task, args.timeout)
        if args.plan:
            show_plan(plan)
            return OK
        return execute(task, plan)
    except Refused as refused:
        print(f"BLOCKED: {refused}", file=sys.stderr)
        return refused.code
    except OSError:
        print("BLOCKED: file system error", file=sys.stderr)
        return UNAVAILABLE


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
