"""Minimal deterministic task runner (docs/AI_ENGINEERING_WORKFLOW.md §4).

    python3 -B scripts/run-task.py --task ID            run .local/tasks/ID.md once
    python3 -B scripts/run-task.py --clipboard          same, task read from the clipboard
    python3 -B scripts/run-task.py --task ID --plan     show the policy; invoke nothing

The task is parsed and validated by create-task.py. The model comes only from its
`Model:` line (simple = haiku, standard = sonnet, complex = opus); there is no
classification, escalation, fallback or retry. Write authorization is read only
from literal lines inside the `## Scope` section (outside code fences):

    Allow: <repository-relative file>     one or more; literal paths, no globs
    Profile: <validate.py profile>        exactly one

Without them the task is refused (exit 3). Order of a run: preflight, scope
snapshot, one `claude -p` attempt (explicit model, JSON output, tools limited to
Read, Glob, Grep, Edit and Write, `dontAsk` so nothing prompts, no MCP, no
session saved, wall-clock timeout that kills the whole process group), scope
verification, the validation profile, review export. Nothing is staged,
committed or pushed. Paid API variables (ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN)
are removed from the child's environment; credentials are never read.

Results (metadata only, no transcripts or tool output) go to .local/runs/ID.json,
which also marks the single attempt. Metrics the CLI did not report are NOT
VERIFIED; token counts and estimated API-equivalent cost are not subscription
charges. Edit and Write are not limited to the allowed paths while Claude runs:
scope is detected afterwards (check-scope.py), not prevented.

Exit status: 0 success, 1 run failed (nonzero exit, timeout, permission denial,
model mismatch, unreadable result), 2 usage, 3 invalid task or unauthorized
scope, 4 policy or environment unavailable, 5 scope violation, 6 validation
failed, 7 export failed.
"""

import argparse
import hashlib
import importlib.util
import json
import os
import re
import secrets
import signal
import subprocess
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any

HERE = Path(__file__).resolve().parent
OK, RUN_FAILED, USAGE, INVALID, UNAVAILABLE, SCOPE, VALIDATION, EXPORT = range(8)
NV = "NOT VERIFIED"
MODELS = {"simple": "haiku", "standard": "sonnet", "complex": "opus"}
TOOLS = "Read,Glob,Grep,Edit,Write"  # availability only; grants are built per path
READ_GRANTS = "Read,Glob,Grep"
# Path-specific Edit rules and the effect of inherited settings are not verified
# for the installed CLI (no live run is allowed to establish it), so autonomous
# writes stay blocked until a smoke test shows enforcement and this is set.
WRITE_RESTRICTIONS_VERIFIED = False
COMPLETE = "TASK STATUS: COMPLETE"
BLOCKED_LINE = "TASK STATUS: BLOCKED"
DEFAULT_TIMEOUT = 900
MAX_TIMEOUT = 3600
REQUIRED_FLAGS = (
    "--print",
    "--model",
    "--output-format",
    "--permission-mode",
    "--permission-prompts",
    "--allowed-tools",
    "--tools",
    "--strict-mcp-config",
    "--no-session-persistence",
)
PAID_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
MAX_OUTPUT = 8 * 1024 * 1024
_ALLOW = re.compile(r"Allow: (\S+)")
_PROFILE = re.compile(r"Profile: ([a-z]+)")


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        name.replace("-", "_"), HERE / f"{name}.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


CT = _load("create-task")
SC = _load("check-scope")
VA = _load("validate")
ROOT: Path = CT.ROOT


class Refused(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Plan:
    task_id: str
    requested: str
    allow: tuple[str, ...]
    profile: str
    timeout: int
    argv: tuple[str, ...]
    prompt: str


@dataclass
class Outcome:
    status: str = "NOT RUN"
    exit_code: int | None = None
    metrics: dict[str, Any] = field(default_factory=dict)


# --- task and authorization ----------------------------------------------------------------


def scope_metadata(text: str) -> tuple[tuple[str, ...], str]:
    """Allowed paths and validation profile from the Scope section; fail closed."""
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
    allow: list[str] = []
    profiles: list[str] = []
    for n in range(start + 1, stop):
        line = lines[n - 1]
        if n in skip:
            continue
        if line.startswith("Allow:"):
            found = _ALLOW.fullmatch(line)
            if not found:
                raise Refused(INVALID, f"line {n}: malformed Allow line")
            allow.append(found.group(1))
        elif line.startswith("Profile:"):
            found = _PROFILE.fullmatch(line)
            if not found:
                raise Refused(INVALID, f"line {n}: malformed Profile line")
            profiles.append(found.group(1))
    if not allow:
        raise Refused(INVALID, "no `Allow:` path in Scope: writes are not authorized")
    if len(set(allow)) != len(allow):
        raise Refused(INVALID, "duplicate Allow path")
    if len(profiles) != 1:
        raise Refused(INVALID, "exactly one `Profile:` line is required in Scope")
    if profiles[0] not in VA.PROFILES:
        raise Refused(INVALID, f"unknown validation profile: {profiles[0]}")
    for path in allow:
        try:
            SC.check_allowed_syntax(path)
        except SC.ScopeError as error:
            raise Refused(INVALID, str(error)) from None
    return tuple(allow), profiles[0]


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


def build_plan(task: Any, timeout: int, max_turns_supported: bool = False) -> Plan:
    allow, profile = scope_metadata(task.text)
    model = MODELS[task.model]
    grants = ",".join([READ_GRANTS, *(f"Edit(/{path})" for path in allow)])
    argv = [
        "claude",
        "--print",
        "--model",
        model,
        "--output-format",
        "json",
        "--permission-mode",
        "dontAsk",
        "--permission-prompts",
        "none",
        f"--tools={TOOLS}",
        f"--allowed-tools={grants}",
        "--strict-mcp-config",
        "--no-session-persistence",
    ]
    if max_turns_supported:
        argv += ["--max-turns", "40"]
    prompt = (
        "Follow CLAUDE.md and docs/AI_ENGINEERING_WORKFLOW.md. Execute only the task "
        f"in {task.relative}. Write only these files: {', '.join(allow)}. Do not run "
        "Git, stage, commit or push. Report in at most 150 words and end with exactly "
        f"one final line: `{COMPLETE}` when finished, or `{BLOCKED_LINE}` otherwise.\n"
    )
    return Plan(task.task_id, model, allow, profile, timeout, tuple(argv), prompt)


def show_plan(plan: Plan, *, preflight: str) -> None:
    print(f"PLAN {plan.task_id} (nothing invoked)")
    print(f"MODEL {plan.requested}; no fallback, escalation, retry or Fable")
    print("TOOLS Read, Glob, Grep plus Edit limited to the SCOPE paths; dontAsk")
    print("NO Bash, MCP or prompts; no unrestricted Edit or Write grant")
    if not WRITE_RESTRICTIONS_VERIFIED:
        print("WRITES BLOCKED: path-specific permissions not verified; plan only")
    print(f"LIMITS timeout {plan.timeout}s (process group killed); attempts 1")
    print(f"SCOPE {' '.join(plan.allow)}")
    print(f"VALIDATION profile {plan.profile}")
    print(f"PREFLIGHT {preflight}")


# --- execution --------------------------------------------------------------------------------


def tool(argv: Sequence[str], timeout: int = 3600) -> tuple[int, bytes]:
    """Run a repository tool without a shell; output is returned, never stored."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        done = subprocess.run(
            list(argv),
            cwd=ROOT,
            capture_output=True,
            check=False,
            timeout=timeout,
            env=env,
        )
    except (OSError, subprocess.TimeoutExpired):
        return 127, b""
    return done.returncode, done.stdout


def run_claude(
    argv: Sequence[str], prompt: str, timeout: int
) -> tuple[int | None, bytes, bool]:
    """(exit status, stdout, timed out). The whole process group dies on timeout."""
    env = {k: v for k, v in os.environ.items() if k not in PAID_ENV}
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
        return None, b"", False
    try:
        out, _ = proc.communicate(prompt.encode(), timeout=timeout)
        timed_out = False
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        out, _ = proc.communicate()
    return proc.returncode, out[:MAX_OUTPUT], timed_out


def preflight_claude() -> bool:
    """Whether the installed CLI offers --max-turns; refuses if a needed flag is absent."""
    code, out = tool(["claude", "--help"], 30)
    text = out.decode("utf-8", "replace")
    if code != 0 or any(flag not in text for flag in REQUIRED_FLAGS):
        raise Refused(
            UNAVAILABLE, "claude CLI or a required safety option is unavailable"
        )
    return "--max-turns" in text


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
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if BLOCKED_LINE in lines:
        return "AGENT BLOCKED"
    if lines and lines[-1] == COMPLETE:
        return "OK"
    return "NO COMPLETION STATUS"


def parse_result(out: bytes, requested: str) -> Outcome:
    """A successful result envelope to metrics; anything else fails closed."""
    try:
        data = json.loads(out.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return Outcome("UNREADABLE RESULT")
    if not isinstance(data, dict):
        return Outcome("UNREADABLE RESULT")
    try:
        usage = data.get("usage", {})
        if not isinstance(usage, dict):
            raise Malformed("usage")
        models = data.get("modelUsage")
        if models is not None and (not isinstance(models, dict) or not models):
            raise Malformed("modelUsage")
        cost = data.get("total_cost_usd")
        if cost is not None and (
            isinstance(cost, bool)
            or not isinstance(cost, (int, float))
            or not 0 <= cost < float("inf")
        ):
            raise Malformed("total_cost_usd")
        denials = data.get("permission_denials")
        if denials is not None and not isinstance(denials, list):
            raise Malformed("permission_denials")
        metrics: dict[str, Any] = {
            "requested_model": requested,
            "actual_model": sorted(models) if models else NV,
            "input_tokens": _count(usage, "input_tokens"),
            "output_tokens": _count(usage, "output_tokens"),
            "cache_read_tokens": _count(usage, "cache_read_input_tokens"),
            "cache_creation_tokens": _count(usage, "cache_creation_input_tokens"),
            "turns": _count(data, "num_turns"),
            "est_api_cost_usd": NV if cost is None else cost,
            "permission_denials": NV if denials is None else len(denials),
        }
    except Malformed:
        return Outcome("MALFORMED METRICS")
    if denials:
        return Outcome("PERMISSION DENIED", None, metrics)
    if (
        data.get("is_error") is not False
        or data.get("subtype") != "success"
        or denials is None
        or not isinstance(data.get("result"), str)
    ):
        return Outcome("NOT A SUCCESSFUL RESULT", None, metrics)
    names = metrics["actual_model"]
    if isinstance(names, list) and not all(requested in n.lower() for n in names):
        return Outcome("MODEL MISMATCH", None, metrics)
    return Outcome(completion(data["result"]), None, metrics)


def changed_paths(allow: Sequence[str]) -> list[str]:
    code, out = tool(["git", "status", "--porcelain=v1", "-z", "--", *allow], 60)
    if code != 0:
        return []
    return sorted(
        e[3:] for e in out.decode("utf-8", "replace").split("\0") if len(e) > 3
    )


def write_result(task_id: str, data: dict[str, Any], *, first: bool) -> None:
    folder = ROOT / ".local" / "runs"
    target = folder / f"{task_id}.json"
    payload = (json.dumps(data, indent=2, sort_keys=True) + "\n").encode()
    if first:
        for part in (ROOT / ".local", folder):
            if part.is_symlink():
                raise Refused(UNAVAILABLE, "runs folder path is a symlink")
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not CT.git_ignored(f".local/runs/{task_id}.json"):
            raise Refused(UNAVAILABLE, "result path is not ignored by Git")
        try:
            fd = os.open(
                target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600
            )
        except FileExistsError:
            raise Refused(
                UNAVAILABLE, f"{task_id} was already attempted (one attempt only)"
            ) from None
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
        return
    temp = folder / f".{task_id}.{secrets.token_hex(8)}.tmp"
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)


def execute(task: Any, plan: Plan, max_turns: bool) -> int:
    started = time.monotonic()
    head = tool(["git", "rev-parse", "HEAD"], 30)[1].decode().strip()
    record: dict[str, Any] = {"task": task.task_id, "head": head, "status": "started"}
    write_result(task.task_id, record, first=True)
    snap = tool(
        [sys.executable, "-B", "scripts/check-scope.py", "snapshot", task.task_id]
        + [x for p in plan.allow for x in ("--allow", p)]
    )
    if snap[0] != 0:
        record["status"] = f"SNAPSHOT REFUSED (exit {snap[0]})"
        write_result(task.task_id, record, first=False)
        print(f"BLOCKED {record['status']}")
        return SCOPE if snap[0] == 1 else UNAVAILABLE
    argv = plan.argv + (
        ("--max-turns", "40") if max_turns and "--max-turns" not in plan.argv else ()
    )
    t0 = time.monotonic()
    code, out, timed_out = run_claude(argv, plan.prompt, plan.timeout)
    run_seconds = round(time.monotonic() - t0, 1)
    if timed_out:
        outcome = Outcome("TIMEOUT")
    elif code is None:
        outcome = Outcome("CLAUDE NOT STARTED")
    elif code != 0:
        outcome = Outcome(f"CLAUDE EXIT {code}")
    else:
        outcome = parse_result(out, plan.requested)
    ok_run = outcome.status == "OK"
    final = OK if ok_run else RUN_FAILED
    verify = tool(
        [sys.executable, "-B", "scripts/check-scope.py", "verify", task.task_id]
    )[0]
    validation = "NOT RUN"
    validation_seconds: float | str = NV
    review = "NOT RUN"
    if verify != 0:
        final = final or SCOPE
        scope = f"VIOLATION (exit {verify})"
    else:
        scope = "OK"
        if ok_run:
            v0 = time.monotonic()
            vcode = tool([sys.executable, "-B", "scripts/validate.py", plan.profile])[0]
            validation_seconds = round(time.monotonic() - v0, 1)
            validation = "PASS" if vcode == 0 else f"FAIL (exit {vcode})"
            if vcode != 0:
                final = final or VALIDATION
            ecode = tool(
                [sys.executable, "-B", "scripts/check-scope.py", "export", task.task_id]
            )[0]
            diff = ROOT / ".local" / "reviews" / f"{task.task_id}.diff"
            if ecode == 0 and diff.is_file():
                review = f".local/reviews/{task.task_id}.diff sha256 {hashlib.sha256(diff.read_bytes()).hexdigest()}"
            else:
                review = f"EXPORT FAILED (exit {ecode})"
                final = final or EXPORT
    record.update(
        {
            "status": outcome.status,
            "claude_exit": code if not timed_out else "timeout",
            "metrics": outcome.metrics,
            "execution_seconds": run_seconds,
            "validation_seconds": validation_seconds,
            "scope": scope,
            "validation": validation,
            "changed_paths": changed_paths(plan.allow),
            "review": review,
            "total_seconds": round(time.monotonic() - started, 1),
            "exit": final,
        }
    )
    write_result(task.task_id, record, first=False)
    m = outcome.metrics
    print(
        f"RUN {task.task_id} {outcome.status}; exit {final}; claude exit {record['claude_exit']}"
    )
    print(f"MODEL requested {plan.requested}; actual {m.get('actual_model', NV)}")
    print(
        f"TOKENS in {m.get('input_tokens', NV)} out {m.get('output_tokens', NV)} "
        f"cache read {m.get('cache_read_tokens', NV)} created {m.get('cache_creation_tokens', NV)}; "
        f"est API-equivalent cost USD {m.get('est_api_cost_usd', NV)} (not a subscription charge)"
    )
    print(f"TIME execution {run_seconds}s; validation {validation_seconds}s")
    print(f"SCOPE {scope}; VALIDATION {plan.profile} {validation}")
    print(f"CHANGED {' '.join(record['changed_paths']) or 'none'}")
    print(f"REVIEW {review}")
    print(f"RESULT .local/runs/{task.task_id}.json")
    return final


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(prog="run-task.py", allow_abbrev=False)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--task", metavar="ID")
    source.add_argument("--clipboard", action="store_true")
    parser.add_argument("--plan", action="store_true", help="show the policy only")
    parser.add_argument(
        "--timeout", type=int, default=DEFAULT_TIMEOUT, metavar="SECONDS"
    )
    try:
        args = parser.parse_args(argv)
    except SystemExit as exit_:
        return OK if exit_.code == 0 else USAGE
    if not 1 <= args.timeout <= MAX_TIMEOUT:
        print(f"error: --timeout must be 1..{MAX_TIMEOUT}", file=sys.stderr)
        return USAGE
    try:
        task = load_task(args)
        plan = build_plan(task, args.timeout)
        if args.plan:
            show_plan(plan, preflight="claude CLI not inspected in plan mode")
            return OK
        if not WRITE_RESTRICTIONS_VERIFIED:
            raise Refused(
                UNAVAILABLE,
                "autonomous writes are blocked: path-specific permissions are not "
                "verified; use --plan or the interactive skills",
            )
        max_turns = preflight_claude()
        return execute(task, plan, max_turns)
    except Refused as refused:
        print(f"BLOCKED: {refused}", file=sys.stderr)
        return refused.code
    except OSError:
        print("BLOCKED: file system error", file=sys.stderr)
        return UNAVAILABLE


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
