"""Opt-in context freshness checks (docs/AI_ENGINEERING_WORKFLOW.md §2).

Records which exact bytes of a file were read in a task session, so a later
check can tell whether that observation still holds. It compares bytes only:
it cannot know what a model still remembers, and it cannot prove that a read
happened. Standard library only.

    python3 -B scripts/context-state.py hash PATH
    python3 -B scripts/context-state.py record TASK SESSION PATH H1
    python3 -B scripts/context-state.py check TASK SESSION PATH

PATH is relative to the repository root (the parent of this script's
directory). State lives in .local/context/<TASK>/<SESSION>.json and holds only
root-relative paths, digests and a digest of the checkout path. One writer per
session is assumed; concurrent writers to the same session are not supported.

Exit status: 0 success or UNCHANGED, 1 CHANGED, 2 invalid input or unsafe
path, 3 UNKNOWN (no observation), 4 UNREADABLE (missing or unreadable file),
5 corrupt state, 6 not recorded because the file changed during the read,
7 state could not be written.
"""

import contextlib
import errno
import hashlib
import json
import os
import re
import secrets
import stat
import sys
from collections.abc import Callable
from pathlib import Path
from typing import NoReturn

UNCHANGED, CHANGED, INVALID, UNKNOWN, UNREADABLE = 0, 1, 2, 3, 4
CORRUPT, UNSTABLE, WRITE_FAILED = 5, 6, 7

ROOT = Path(__file__).resolve().parent.parent
STATE_DIRS = (".local", "context")
FORMAT = 1
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_DIGEST = re.compile(r"[0-9a-f]{64}")
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


class CliError(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


def fail(code: int, message: str) -> NoReturn:
    raise CliError(code, message)


def checkout_id() -> str:
    return hashlib.sha256(os.fsencode(ROOT)).hexdigest()


def safe_id(value: str, kind: str) -> str:
    if not _ID.fullmatch(value) or value.endswith((".json", ".tmp")):
        fail(INVALID, f"unsafe {kind} id")
    return value


def is_safe_path(path: str) -> bool:
    """Root-relative, no traversal, no empty or dot components, no controls."""
    return not (
        not path
        or path.startswith("/")
        or path.endswith("/")
        or "\\" in path
        or any(ord(c) < 32 or ord(c) == 127 for c in path)
        or any(p in ("", ".", "..") for p in path.split("/"))
    )


def safe_parts(path: str) -> list[str]:
    if not is_safe_path(path):
        fail(INVALID, "unsafe path")
    return path.split("/")


def open_dir(parent: int, name: str, *, create: bool = False) -> int:
    """Open one directory component without following symlinks."""
    try:
        return os.open(name, _DIR_FLAGS, dir_fd=parent)
    except FileNotFoundError:
        if not create:
            raise
    except OSError as error:
        if error.errno in (errno.ELOOP, errno.ENOTDIR):
            fail(INVALID, "unsafe path: not a plain directory")
        raise
    os.mkdir(name, 0o700, dir_fd=parent)
    return os.open(name, _DIR_FLAGS, dir_fd=parent)


def walk(parts: list[str], *, create: bool = False) -> int:
    """Return an fd of ROOT/parts, refusing symlinks at every component."""
    fd = os.open(ROOT, _DIR_FLAGS)
    try:
        for part in parts:
            child = open_dir(fd, part, create=create)
            os.close(fd)
            fd = child
        return fd
    except BaseException:
        os.close(fd)
        raise


def digest_of(path: str) -> str:
    """SHA-256 of a regular file under ROOT; no symlinks anywhere on the path."""
    parts = safe_parts(path)
    try:
        parent = walk(parts[:-1])
    except (FileNotFoundError, PermissionError):
        fail(UNREADABLE, f"UNREADABLE {path}")
    try:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        fd = os.open(parts[-1], flags, dir_fd=parent)
    except OSError as error:
        if error.errno == errno.ELOOP:
            fail(INVALID, "unsafe path: symlink")
        fail(UNREADABLE, f"UNREADABLE {path}")
    finally:
        os.close(parent)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            fail(INVALID, "unsafe path: not a regular file")
        sha = hashlib.sha256()
        while chunk := os.read(fd, 1 << 16):
            sha.update(chunk)
        return sha.hexdigest()
    except OSError:
        fail(UNREADABLE, f"UNREADABLE {path}")
    finally:
        os.close(fd)


def state_dir(task: str, *, create: bool) -> int | None:
    try:
        return walk([*STATE_DIRS, task], create=create)
    except FileNotFoundError:
        if create:
            fail(WRITE_FAILED, "state directory could not be created")
        return None
    except PermissionError:
        fail(WRITE_FAILED if create else CORRUPT, "state directory not accessible")


def load(dir_fd: int, task: str, session: str) -> dict[str, str] | None:
    """Entries of the session manifest, None if it does not exist yet."""
    name = f"{session}.json"
    try:
        info = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        fail(CORRUPT, "corrupt state: manifest is not a regular file")
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=dir_fd)
        with os.fdopen(fd, "rb") as handle:
            data = json.loads(handle.read().decode("utf-8"))
    except (OSError, ValueError):
        fail(CORRUPT, "corrupt state: manifest unreadable")
    entries = data.get("entries") if isinstance(data, dict) else None
    if (
        not isinstance(entries, dict)
        or data.get("format") != FORMAT
        or data.get("checkout") != checkout_id()
        or data.get("task") != task
        or data.get("session") != session
        or not all(
            isinstance(k, str)
            and is_safe_path(k)
            and isinstance(v, str)
            and _DIGEST.fullmatch(v)
            for k, v in entries.items()
        )
    ):
        fail(CORRUPT, "corrupt state: manifest does not match this checkout/session")
    return entries


def save(dir_fd: int, task: str, session: str, entries: dict[str, str]) -> None:
    name = f"{session}.json"
    body = {
        "format": FORMAT,
        "checkout": checkout_id(),
        "task": task,
        "session": session,
        "entries": dict(sorted(entries.items())),
    }
    payload = (json.dumps(body, indent=1) + "\n").encode()
    temp = f".{session}.{secrets.token_hex(8)}.tmp"
    try:
        fd = os.open(
            temp,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o600,
            dir_fd=dir_fd,
        )
    except OSError:
        fail(WRITE_FAILED, "state could not be written")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
    except OSError:
        with contextlib.suppress(OSError):
            os.unlink(temp, dir_fd=dir_fd)
        fail(WRITE_FAILED, "state could not be written")


def cmd_hash(path: str) -> int:
    print(digest_of(path))
    return 0


def cmd_record(task: str, session: str, path: str, h1: str) -> int:
    safe_id(task, "task")
    safe_id(session, "session")
    safe_parts(path)
    if not _DIGEST.fullmatch(h1):
        fail(INVALID, "H1 is not a SHA-256 digest")
    h2 = digest_of(path)
    if h2 != h1:
        fail(UNSTABLE, f"NOT RECORDED (changed during read) {path}")
    dir_fd = state_dir(task, create=True)
    if dir_fd is None:
        fail(WRITE_FAILED, "state directory could not be created")
    try:
        entries = load(dir_fd, task, session) or {}
        entries[path] = h2
        save(dir_fd, task, session, entries)
    finally:
        os.close(dir_fd)
    print(f"RECORDED {path}")
    return 0


def cmd_check(task: str, session: str, path: str) -> int:
    safe_id(task, "task")
    safe_id(session, "session")
    safe_parts(path)
    try:  # unsafe paths fail here, before any state is read
        current: str | None = digest_of(path)
    except CliError as failure:
        if failure.code != UNREADABLE:
            raise
        current = None
    dir_fd = state_dir(task, create=False)
    entries = None
    if dir_fd is not None:
        try:
            entries = load(dir_fd, task, session)
        finally:
            os.close(dir_fd)
    if entries is None or path not in entries:
        print(f"UNKNOWN {path}")
        return UNKNOWN
    if current is None:
        print(f"UNREADABLE {path}")
        return UNREADABLE
    if current == entries[path]:
        print(f"UNCHANGED {path}")
        return UNCHANGED
    print(f"CHANGED {path}")
    return CHANGED


def main(argv: list[str]) -> int:
    commands: dict[str, tuple[Callable[..., int], int]] = {
        "hash": (cmd_hash, 1),
        "record": (cmd_record, 4),
        "check": (cmd_check, 3),
    }
    if not argv or argv[0] not in commands or len(argv) - 1 != commands[argv[0]][1]:
        print(__doc__.split("\n\n")[2], file=sys.stderr)
        return INVALID
    function, _ = commands[argv[0]]
    try:
        return int(function(*argv[1:]))
    except CliError as failure:
        message = str(failure)
        if failure.code == UNREADABLE:
            print(message)
        else:
            print(f"error: {message}", file=sys.stderr)
        return failure.code
    except OSError:
        print("error: unexpected I/O failure", file=sys.stderr)
        return WRITE_FAILED


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
