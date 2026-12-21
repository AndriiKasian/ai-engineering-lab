"""PreToolUse guard for controlled runner executions (docs/AI_ENGINEERING_WORKFLOW.md §4).

Registered only by scripts/run-task.py for one `claude -p` invocation, through
inline `--settings`. Claude Code passes the hook event as JSON on stdin; exit 0
lets the tool call continue to the normal permission rules, exit 2 blocks it
and the reason on stderr is shown to the model. Every error blocks.

The manifest (AIEL_GUARD_MANIFEST, an absolute path under .local/runs/) holds
exactly: schema 1, the canonical repository root, the task ID, the allowed
paths and allowProtected false. AIEL_GUARD_MODE must be `controlled`.

Rules: only Read, Grep, Edit and Write. Edit and Write only for an allowed path
that is not protected, ignored or a symlink. Read only a tracked regular file
or an allowed path. Grep only with an explicit `path` naming one such file, and
no glob or type filter. Paths must be absolute inside the root (or relative to
it), literal (no `..`, `.`, globs, `~`, backslashes or control characters) and
free of symlink ancestors; `.git`, `.local`, secrets and ignored files are
never readable. Unexpected tool arguments block.

    python3 -B scripts/ai-guard.py < event.json
"""

import importlib.util
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
ALLOW, BLOCK = 0, 2
SCHEMA = 1
MAX_EVENT = 4 * 1024 * 1024
TOOL_KEYS = {
    "Read": ({"file_path"}, {"offset", "limit"}),
    "Edit": ({"file_path", "old_string", "new_string"}, {"replace_all"}),
    "Write": ({"file_path", "content"}, set()),
    "Grep": (
        {"pattern", "path"},
        {
            "output_mode",
            "-i",
            "-n",
            "-A",
            "-B",
            "-C",
            "context",
            "head_limit",
            "offset",
            "multiline",
        },
    ),
}
MANIFEST_KEYS = {"schema", "root", "task", "allow", "allowProtected"}
# Never writable by a runner task: governance, runner controls, Git metadata,
# CI and benchmark configuration (in addition to check-scope.py's own list).
PROTECTED_FILES = {
    "CLAUDE.md",
    "AGENTS.md",
    ".gitignore",
    ".gitattributes",
    "scripts/ai-guard.py",
    "scripts/run-task.py",
    "scripts/check-scope.py",
    "scripts/validate.py",
    "scripts/create-task.py",
    "scripts/commit-reviewed.py",
    "scripts/context-state.py",
    "scripts/session-recovery.py",
    "scripts/check-docs.py",
}
PROTECTED_PREFIXES = (".git/", ".local/", ".claude/", ".github/", "docs/benchmarks/")
_UNSAFE = re.compile(r"[*?\[\]{}~\\]")


def _load_scope() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "check_scope", HERE / "check-scope.py"
    )
    if not spec or not spec.loader:
        raise Denied("check-scope.py unavailable")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Denied(Exception):
    pass


def protected(rel: str) -> bool:
    return (
        rel in PROTECTED_FILES
        or rel.startswith(PROTECTED_PREFIXES)
        or rel.split("/")[0] in (".git", ".local")
    )


def secret(rel: str, scope: ModuleType) -> bool:
    return any(scope._SECRET.search(part) for part in rel.split("/"))


def git(
    scope: ModuleType, *args: str, literal: bool = True
) -> subprocess.CompletedProcess[bytes]:
    """Hardened Git; pathspecs are literal (check-ignore takes plain paths)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    if literal:
        env["GIT_LITERAL_PATHSPECS"] = "1"
    return subprocess.run(
        [*scope._GIT, *args],
        cwd=ROOT,
        capture_output=True,
        check=False,
        timeout=20,
        env=env,
    )


def load_manifest(scope: ModuleType) -> dict[str, Any]:
    if os.environ.get("AIEL_GUARD_MODE") != "controlled":
        raise Denied("guard is not in controlled mode")
    name = os.environ.get("AIEL_GUARD_MANIFEST", "")
    path = Path(name)
    runs = ROOT / ".local" / "runs"
    if not path.is_absolute() or runs not in path.parents or ".." in path.parts:
        raise Denied("manifest path is not under .local/runs")
    chain = [ROOT / ".local", runs, *(p for p in path.parents if runs in p.parents)]
    if any(part.is_symlink() for part in [*chain, path]):
        raise Denied("manifest path has a symlink")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                raise Denied("manifest is not a regular file")
            data = json.loads(handle.read(65536).decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        raise Denied("manifest unreadable") from None
    if not isinstance(data, dict) or set(data) != MANIFEST_KEYS:
        raise Denied("manifest keys invalid")
    allow = data["allow"]
    if (
        data["schema"] != SCHEMA
        or data["root"] != str(ROOT)
        or os.path.realpath(data["root"]) != str(ROOT)
        or data["allowProtected"] is not False
        or not isinstance(data["task"], str)
        or not scope._ID.fullmatch(data["task"])
        or not isinstance(allow, list)
        or not allow
        or len(set(allow)) != len(allow)
        or not all(isinstance(p, str) and scope.safe_relative(p) for p in allow)
        or any(protected(p) or secret(p, scope) for p in allow)
    ):
        raise Denied("manifest invalid")
    return data


def relative(raw: Any, scope: ModuleType) -> str:
    """Repository-relative literal path; refuses unsafe forms before normalizing."""
    if not isinstance(raw, str) or not raw or len(raw) > 4096:
        raise Denied("path missing or invalid")
    if _UNSAFE.search(raw) or any(ord(c) < 32 or ord(c) == 127 for c in raw):
        raise Denied("path has wildcard or unsafe characters")
    parts = raw.split("/")
    if any(p in (".", "..") for p in parts) or "//" in raw or raw.endswith("/"):
        raise Denied("path has traversal or empty components")
    prefix = str(ROOT) + "/"
    if raw.startswith("/"):
        if not raw.startswith(prefix):
            raise Denied("path is outside the repository")
        raw = raw[len(prefix) :]
    if not scope.safe_relative(raw):
        raise Denied("path is not a literal repository path")
    current = ROOT
    for part in raw.split("/")[:-1]:
        current = current / part
        if current.is_symlink() or (current.exists() and not current.is_dir()):
            raise Denied("path has a symlink or non-directory ancestor")
    return str(raw)


def tracked(scope: ModuleType, rel: str) -> bool:
    done = git(scope, "ls-files", "-z", "--error-unmatch", "--", rel)
    return done.returncode == 0 and done.stdout == rel.encode() + b"\0"


def ignored(scope: ModuleType, rel: str) -> bool:
    done = git(scope, "check-ignore", "-q", "--no-index", "--", rel, literal=False)
    if done.returncode not in (0, 1):
        raise Denied("git check-ignore failed")
    return done.returncode == 0


def kind(rel: str) -> str:
    try:
        info = (ROOT / rel).lstat()
    except FileNotFoundError:
        return "absent"
    if stat.S_ISLNK(info.st_mode):
        return "symlink"
    return "file" if stat.S_ISREG(info.st_mode) else "other"


def decide(event: Any, scope: ModuleType) -> None:
    manifest = load_manifest(scope)
    if not isinstance(event, dict) or event.get("hook_event_name") != "PreToolUse":
        raise Denied("not a PreToolUse event")
    cwd = event.get("cwd")
    if not isinstance(cwd, str) or os.path.realpath(cwd) != str(ROOT):
        raise Denied("session is not at the repository root")
    tool, args = event.get("tool_name"), event.get("tool_input")
    if tool not in TOOL_KEYS or not isinstance(args, dict):
        raise Denied(f"tool not permitted: {tool}")
    required, optional = TOOL_KEYS[tool]
    if not required <= set(args) or set(args) - required - optional:
        raise Denied(f"unexpected or missing arguments for {tool}")
    rel = relative(args["path" if tool == "Grep" else "file_path"], scope)
    if secret(rel, scope) or rel.split("/")[0] in (".git", ".local"):
        raise Denied("private or secret path")
    found = kind(rel)
    allowed = rel in manifest["allow"]
    if tool in ("Edit", "Write"):
        if not allowed or protected(rel):
            raise Denied(f"write not authorized: {rel}")
        if found not in ("file", "absent") or ignored(scope, rel):
            raise Denied(f"write target unsafe: {rel}")
        if tool == "Edit" and found != "file":
            raise Denied(f"edit target missing: {rel}")
        return
    if found != "file":
        raise Denied(f"not a regular file: {rel}")
    if allowed:
        if ignored(scope, rel):
            raise Denied(f"ignored path: {rel}")
        return
    if not tracked(scope, rel):
        raise Denied(f"untracked file not authorized: {rel}")


def main() -> int:
    try:
        raw = sys.stdin.buffer.read(MAX_EVENT + 1)
        if len(raw) > MAX_EVENT:
            raise Denied("event too large")
        try:
            event = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise Denied("malformed event") from None
        decide(event, _load_scope())
    except Denied as denied:
        print(f"AIEL guard: blocked ({denied})", file=sys.stderr)
        return BLOCK
    except Exception:  # noqa: BLE001 - fail closed on anything unexpected
        print("AIEL guard: blocked (internal error)", file=sys.stderr)
        return BLOCK
    return ALLOW


if __name__ == "__main__":
    sys.exit(main())
