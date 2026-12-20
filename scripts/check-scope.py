"""Scope verification and review export (docs/AI_ENGINEERING_WORKFLOW.md §4).

    python3 -B scripts/check-scope.py snapshot TASK --allow PATH [--allow PATH ...]
    python3 -B scripts/check-scope.py verify TASK
    python3 -B scripts/check-scope.py export TASK [--name FILE.diff]

snapshot (before any edit) records the checkout, branch, HEAD, index and every
nonignored path that differs from HEAD (tracked changes, deletions and
untracked files) as mode plus SHA-256, never content, in
.local/scope/TASK/snapshot.json. It is created once and never overwritten.
Allowed paths are literal repository-relative files that must be clean or
absent, unstaged, nonignored and unprotected when the snapshot is taken.

verify fails when anything outside the allowlist differs from the snapshot
(added, edited, removed, renamed or mode-changed paths, including a second
same-length edit of an already dirty file), when the index changed (staging,
also of allowed paths), or when the branch or HEAD moved.

export verifies, then writes a patch of the allowed paths against the recorded
HEAD (new text files included) to .local/reviews/TASK.diff or --name. It
checks the exact path set, whitespace and `git apply --reverse --check`,
verifies again, and publishes only a complete patch; an existing export is
never replaced. To retry, use --name with a new file name or a fresh task ID;
the original snapshot is never rebased.

Repositories with core.fileMode=false are refused (Git would hide
executable-bit changes), as are submodules and skip-worktree or
assume-unchanged index entries. Snapshot and export destinations must be
ignored by Git; a snapshot is fully validated before every verify or export.

Detection limits: ignored files are not inventoried; a change made and
reverted between two checks is invisible; changes inside an allowed file are
not judged; this is detection, not a sandbox.

Exit status: 0 success, 1 unexpected changes or drift, 2 invalid or
unsupported input, 3 missing snapshot, 4 corrupt snapshot, 5 Git failure,
6 export refused (empty, unsafe, collision or failed validation).
"""

import argparse
import hashlib
import json
import os
import re
import secrets
import stat
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

OK, DRIFT, INVALID, MISSING, CORRUPT, GIT_FAILED, EXPORT_FAILED = range(7)
ROOT = Path(__file__).resolve().parent.parent
FORMAT = 1
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}\.diff")
_GLOB = re.compile(r"[*?\[\]]")
_HEX64 = re.compile(r"[0-9a-f]{64}")
_HEAD = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
_FINGERPRINT = re.compile(r"absent|other 0o[0-7]+|(?:symlink|644|755) [0-9a-f]{64}")
_SECRET = re.compile(r"(^\.env(\..*)?$|\.(pem|key|p12|pfx)$|^id_(rsa|ed25519|ecdsa))")
_PROTECTED_FIRST = {".git", ".local"}
_PROTECTED_PREFIXES = ("docs/benchmarks/",)
_PROTECTED_FILES = {"CLAUDE.md"}
_GIT = (
    "git",
    "--no-optional-locks",
    "-c",
    "core.quotePath=false",
    "-c",
    "core.fsmonitor=false",
    "-c",
    "core.hooksPath=/dev/null",
    "-c",
    "diff.external=",
    "-c",
    "color.ui=false",
)


class ScopeError(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


# --- Git and files ----------------------------------------------------------------


def run_git(*args: str) -> subprocess.CompletedProcess[bytes]:
    try:
        return subprocess.run(
            [*_GIT, *args], cwd=ROOT, capture_output=True, check=False
        )
    except OSError as error:
        raise ScopeError(GIT_FAILED, "git could not be run") from error


def git(*args: str, ok: Sequence[int] = (0,)) -> bytes:
    done = run_git(*args)
    if done.returncode not in ok:
        raise ScopeError(GIT_FAILED, f"git {args[0]} failed (exit {done.returncode})")
    return done.stdout


def nul_list(data: bytes) -> list[str]:
    return [os.fsdecode(p) for p in data.split(b"\0") if p]


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def no_symlink_parents(path: str) -> None:
    current = ROOT
    for part in path.split("/")[:-1]:
        current = current / part
        if current.is_symlink():
            raise ScopeError(INVALID, f"symlinked parent: {path}")


def fingerprint(path: str) -> str:
    """Mode and SHA-256 of the working-tree entry, never following symlinks."""
    no_symlink_parents(path)
    full = ROOT / path
    try:
        info = full.lstat()
    except FileNotFoundError:
        return "absent"
    if stat.S_ISLNK(info.st_mode):
        return f"symlink {sha256(os.fsencode(os.readlink(full)))}"
    if not stat.S_ISREG(info.st_mode):
        return f"other {oct(info.st_mode)}"
    executable = "755" if info.st_mode & stat.S_IXUSR else "644"
    fd = os.open(full, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as handle:
        return f"{executable} {sha256(handle.read())}"


def checkout_id() -> str:
    git_dir = git("rev-parse", "--absolute-git-dir").strip()
    return sha256(os.fsencode(ROOT) + b"\0" + git_dir)


def state() -> dict[str, Any]:
    """Current checkout, branch, HEAD, index and nonignored changed paths."""
    file_mode = git("config", "--bool", "--get", "core.fileMode", ok=(0, 1)).strip()
    if file_mode == b"false":  # Git would hide executable-bit changes
        raise ScopeError(INVALID, "core.fileMode=false is not supported")
    index = git("ls-files", "-s", "-v", "-z")
    for entry in index.split(b"\0"):
        if not entry:
            continue
        tag, mode = entry[:1], entry.split(b" ")[1]
        if tag == b"S" or tag.islower():
            raise ScopeError(
                INVALID, "index has skip-worktree or assume-unchanged entries"
            )
        if mode == b"160000":
            raise ScopeError(INVALID, "submodules are not supported")
    head = git("rev-parse", "--verify", "-q", "HEAD").strip().decode()
    branch = git("symbolic-ref", "-q", "HEAD", ok=(0, 1)).strip().decode()
    changed = set(nul_list(git("diff", "--name-only", "--no-renames", "-z", "HEAD")))
    untracked = set(nul_list(git("ls-files", "-o", "--exclude-standard", "-z")))
    return {
        "checkout": checkout_id(),
        "branch": branch or "DETACHED",
        "head": head,
        "index": sha256(index),
        "paths": {p: fingerprint(p) for p in sorted(changed | untracked)},
    }


# --- inputs and state files ------------------------------------------------------


def safe_id(task: str) -> str:
    if not _ID.fullmatch(task):
        raise ScopeError(INVALID, "unsafe task id")
    return task


def safe_relative(path: str) -> bool:
    """Literal repository-relative path: no traversal, globs or control chars."""
    return not (
        not path
        or path.startswith("/")
        or path.endswith("/")
        or "\\" in path
        or _GLOB.search(path)
        or any(ord(c) < 32 or ord(c) == 127 for c in path)
        or any(p in ("", ".", "..") for p in path.split("/"))
    )


def check_allowed_syntax(path: str) -> None:
    if not safe_relative(path):
        raise ScopeError(INVALID, f"unsafe path: {path!r}")
    parts = path.split("/")
    if (
        parts[0] in _PROTECTED_FIRST
        or path in _PROTECTED_FILES
        or path.startswith(_PROTECTED_PREFIXES)
        or any(_SECRET.search(p) for p in parts)
    ):
        raise ScopeError(INVALID, f"protected path: {path}")


def ignored(path: str) -> bool:
    code = run_git("check-ignore", "-q", "--", path).returncode
    if code not in (0, 1):
        raise ScopeError(GIT_FAILED, "git check-ignore failed")
    return code == 0


def check_allowed(path: str) -> None:
    check_allowed_syntax(path)
    no_symlink_parents(path)
    full = ROOT / path
    if full.is_symlink() or (full.exists() and not full.is_file()):
        raise ScopeError(INVALID, f"not a regular file: {path}")
    if ignored(path):
        raise ScopeError(INVALID, f"ignored path: {path}")


def plain_dirs(*parts: str) -> None:
    """Refuse symlinks or non-directories among the existing components."""
    current = ROOT
    for part in parts:
        current = current / part
        if current.is_symlink() or (current.exists() and not current.is_dir()):
            raise ScopeError(INVALID, f"unsafe state path: {current.name}")


def state_dir(task: str, *, create: bool) -> Path:
    directory = ROOT / ".local" / "scope" / task
    current = ROOT
    for part in (".local", "scope", task):
        current = current / part
        if current.is_symlink():
            raise ScopeError(INVALID, f"symlinked state path: {current.name}")
        if not current.exists():
            if not create:
                raise ScopeError(MISSING, "no snapshot for this task")
            current.mkdir(mode=0o700)
        elif not current.is_dir():
            raise ScopeError(INVALID, "state path is not a directory")
    return directory


def write_new(directory: Path, name: str, payload: bytes) -> None:
    """Publish a complete file under name; fail if it already exists."""
    temp = directory / f".{name}.{secrets.token_hex(8)}.tmp"
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.link(temp, directory / name)  # no-clobber publish
    except FileExistsError:
        raise ScopeError(EXPORT_FAILED, f"refusing to overwrite {name}") from None
    finally:
        temp.unlink(missing_ok=True)


def load(task: str) -> dict[str, Any]:
    """The task's snapshot, fully validated before any use."""
    path = state_dir(task, create=False) / "snapshot.json"
    if path.is_symlink() or not path.is_file():
        raise ScopeError(MISSING if not path.exists() else CORRUPT, "no snapshot")
    try:
        data = json.loads(path.read_bytes())
    except (OSError, ValueError):
        raise ScopeError(CORRUPT, "snapshot unreadable") from None
    keys = {"format", "task", "allow", "checkout", "branch", "head", "index", "paths"}
    if not isinstance(data, dict) or set(data) != keys:
        raise ScopeError(CORRUPT, "snapshot malformed")
    allow, paths, branch = data["allow"], data["paths"], data["branch"]
    valid = (
        type(data["format"]) is int
        and data["format"] == FORMAT
        and data["task"] == task
        and isinstance(data["checkout"], str)
        and _HEX64.fullmatch(data["checkout"])
        and isinstance(data["index"], str)
        and _HEX64.fullmatch(data["index"])
        and isinstance(data["head"], str)
        and _HEAD.fullmatch(data["head"])
        and isinstance(branch, str)
        and (branch == "DETACHED" or branch.startswith("refs/heads/"))
        and isinstance(allow, list)
        and allow
        and all(isinstance(p, str) for p in allow)
        and len(set(allow)) == len(allow)
        and isinstance(paths, dict)
        and all(
            isinstance(k, str)
            and safe_relative(k)
            and isinstance(v, str)
            and _FINGERPRINT.fullmatch(v)
            for k, v in paths.items()
        )
    )
    if not valid:
        raise ScopeError(CORRUPT, "snapshot malformed")
    if set(allow) & set(paths):
        raise ScopeError(
            CORRUPT, "snapshot inconsistent: allowed path was already dirty"
        )
    try:
        for allowed in allow:
            check_allowed_syntax(allowed)
    except ScopeError:
        raise ScopeError(CORRUPT, "snapshot allowlist invalid") from None
    return data


# --- commands -------------------------------------------------------------------


def cmd_snapshot(task: str, allow: list[str]) -> int:
    safe_id(task)
    if not allow or len(set(allow)) != len(allow):
        raise ScopeError(INVALID, "give each allowed path once with --allow")
    for path in allow:
        check_allowed(path)
    current = state()
    staged = set(nul_list(git("diff", "--cached", "--name-only", "--no-renames", "-z")))
    for path in allow:
        if path in current["paths"] or path in staged:
            raise ScopeError(INVALID, f"allowed path already changed: {path}")
    body = {"format": FORMAT, "task": task, "allow": sorted(allow), **current}
    plain_dirs(".local", "scope", task)
    plain_dirs(".local", "reviews")
    for probe in (f".local/scope/{task}/snapshot.json", f".local/reviews/{task}.diff"):
        if not ignored(probe):
            raise ScopeError(INVALID, f"state path is not ignored by Git: {probe}")
    directory = state_dir(task, create=True)
    try:
        write_new(directory, "snapshot.json", json.dumps(body, indent=1).encode())
    except ScopeError:
        raise ScopeError(
            INVALID, "snapshot already exists; use a fresh task id"
        ) from None
    print(f"SNAPSHOT {task}: {len(current['paths'])} changed paths recorded")
    return OK


def differences(snapshot: dict[str, Any]) -> tuple[list[str], list[str]]:
    """(unexpected problems, changed allowed paths)."""
    current = state()
    problems = [
        f"{key} changed"
        for key in ("checkout", "branch", "head", "index")
        if current[key] != snapshot[key]
    ]
    allow = set(snapshot["allow"])
    before: dict[str, str] = snapshot["paths"]
    after: dict[str, str] = current["paths"]
    for path in sorted(set(before) | set(after)):
        if path in allow or before.get(path) == after.get(path):
            continue
        if path not in before:
            kind = "deleted" if after[path] == "absent" else "changed (was clean)"
        elif path not in after:
            kind = "removed or reverted"
        else:
            kind = "edited, restored or mode changed"
        problems.append(f"{kind}: {path}")
    return problems, [p for p in sorted(allow) if p in after]


def cmd_verify(task: str) -> int:
    problems, changed = differences(load(safe_id(task)))
    for line in problems:
        print(f"UNEXPECTED {line}")
    print(
        f"{'FAIL' if problems else 'OK'} {task}: {len(changed)} allowed paths changed"
    )
    return DRIFT if problems else OK


def patch_for(path: str, head: str, untracked: bool) -> bytes:
    common = ("--no-ext-diff", "--no-textconv", "--no-color", "--no-renames")
    if untracked:
        data = git("diff", "--no-index", *common, "--", "/dev/null", path, ok=(1,))
        check = git(
            "diff", "--no-index", "--check", "--", "/dev/null", path, ok=(0, 1, 2, 3)
        )
    else:
        data = git("diff", *common, "--full-index", head, "--", path)
        check = git("diff", "--check", head, "--", path, ok=(0, 1, 2, 3))
    if b"\nBinary files " in data or data.startswith(b"Binary files "):
        raise ScopeError(EXPORT_FAILED, f"unsupported binary change: {path}")
    if check.strip():  # --check exits nonzero for differences too; judge output
        raise ScopeError(EXPORT_FAILED, f"whitespace errors: {path}")
    if not data:
        raise ScopeError(EXPORT_FAILED, f"empty diff: {path}")
    return data


def patch_paths(patch: bytes) -> set[str]:
    """Paths from "diff --git a/P b/P" headers (renames are never produced)."""
    paths: set[str] = set()
    for line in patch.decode("utf-8", "replace").splitlines():
        if line.startswith("diff --git a/"):
            rest = line[len("diff --git a/") :]
            half = (len(rest) - 3) // 2
            if rest[half : half + 3] != " b/" or rest[:half] != rest[half + 3 :]:
                raise ScopeError(EXPORT_FAILED, "unexpected patch header")
            paths.add(rest[:half])
    return paths


def cmd_export(task: str, name: str | None) -> int:
    snapshot = load(safe_id(task))
    output = name or f"{task}.diff"
    if not _NAME.fullmatch(output):
        raise ScopeError(INVALID, "unsafe export name")
    reviews = ROOT / ".local" / "reviews"
    for directory in (ROOT / ".local", reviews):
        if directory.is_symlink() or (directory.exists() and not directory.is_dir()):
            raise ScopeError(EXPORT_FAILED, "unsafe review directory")
    if not ignored(f".local/reviews/{output}"):
        raise ScopeError(EXPORT_FAILED, f"export destination is not ignored: {output}")
    problems, changed = differences(snapshot)
    if problems:
        for line in problems:
            print(f"UNEXPECTED {line}")
        raise ScopeError(DRIFT, "verify failed; nothing exported")
    if not changed:
        raise ScopeError(EXPORT_FAILED, "no allowed changes to export")
    for directory in (ROOT / ".local", reviews):
        if directory.is_symlink():
            raise ScopeError(EXPORT_FAILED, "unsafe review directory")
        directory.mkdir(mode=0o700, exist_ok=True)
    if (reviews / output).exists() or (reviews / output).is_symlink():
        raise ScopeError(EXPORT_FAILED, f"refusing to overwrite {output}")
    before = {p: fingerprint(p) for p in changed}
    unsupported = [p for p, f in before.items() if f.startswith(("symlink", "other"))]
    if unsupported:
        raise ScopeError(EXPORT_FAILED, f"not a regular file: {unsupported[0]}")
    head = str(snapshot["head"])
    tracked = set(
        nul_list(git("ls-tree", "-r", "--name-only", "-z", head, "--", *changed))
    )
    patch = b"".join(patch_for(p, head, p not in tracked) for p in changed)
    if patch_paths(patch) != set(changed):
        raise ScopeError(EXPORT_FAILED, "patch path set does not match the changes")
    temp = reviews / f".{output}.{secrets.token_hex(8)}.check"
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(patch)
        git("apply", "--reverse", "--check", "--", str(temp.relative_to(ROOT)))
    except ScopeError:
        raise ScopeError(
            EXPORT_FAILED, "patch failed git apply --reverse --check"
        ) from None
    finally:
        temp.unlink(missing_ok=True)
    problems, again = differences(snapshot)
    if problems or again != changed or before != {p: fingerprint(p) for p in changed}:
        raise ScopeError(EXPORT_FAILED, "files changed during export; nothing exported")
    write_new(reviews, output, patch)
    print(f"EXPORTED {task}: {len(changed)} paths to .local/reviews/{output}")
    return OK


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="check-scope.py", add_help=True)
    commands = parser.add_subparsers(dest="command", required=True)
    snap = commands.add_parser("snapshot")
    snap.add_argument("task")
    snap.add_argument("--allow", action="append", default=[], metavar="PATH")
    commands.add_parser("verify").add_argument("task")
    export = commands.add_parser("export")
    export.add_argument("task")
    export.add_argument("--name")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exit_:
        return OK if exit_.code == 0 else INVALID
    try:
        if args.command == "snapshot":
            return cmd_snapshot(args.task, args.allow)
        if args.command == "verify":
            return cmd_verify(args.task)
        return cmd_export(args.task, args.name)
    except ScopeError as error:
        print(f"error: {error}", file=sys.stderr)
        return error.code
    except OSError:
        print("error: unexpected I/O failure", file=sys.stderr)
        return EXPORT_FAILED


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
