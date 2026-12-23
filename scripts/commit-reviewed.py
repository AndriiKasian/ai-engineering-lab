"""Deterministic local commit of an approved review export (docs/AI_ENGINEERING_WORKFLOW.md §4).

    python3 -B scripts/commit-reviewed.py --review ID --base FULL_HEAD \\
        --sha256 REVIEW_DIGEST --message "Commit message" [--commit]

Default mode is a preview: it verifies everything and changes neither the index
nor the working tree. Only --commit makes a local commit; nothing is ever pushed.
Running --commit presumes the Owner approved this review and this message.

The review is .local/reviews/ID.diff (as written by check-scope.py export). Its
SHA-256 must be supplied separately and match its bytes. The expected result is
built from HEAD and the review in a disposable index; every reviewed path must
equal that result in the working tree (bytes and executable bit), so extra edits
inside or outside the reviewed hunks block the run. Only text additions and
modifications of regular files, and deletions of regular files, are supported. Then exactly the reviewed paths are
staged, the staged tree is compared with the expected tree, `git commit` runs
with the repository's own hooks and signing configuration, and the new commit's
parent, tree and index are checked. Unrelated tracked and untracked changes are
fingerprinted before and after and are never touched.

Refused: wrong HEAD or digest, detached HEAD, an ongoing merge, rebase,
cherry-pick, revert or bisect, staged changes or index entries marked
skip-worktree or assume-unchanged, core.fileMode=false, sparse checkout, split
index, renames and copies written as such in the review (rename or copy
headers), type changes, symlinks, submodules, binary or
non-UTF-8 files, new paths ignored by Git, filter, ident or encoding attributes, and CLAUDE.md,
docs/benchmarks, .git, .local and secret-bearing paths. If the commit fails
(hook, signing, identity) and nothing else touched the index, the script
restores its own staging; otherwise it leaves the index as found and says so. It
never retries and never reverts a commit that may have completed (exit 7).

Limits: a move written as an independent deletion and addition (no rename
header) is not detected as a rename; it is checked and committed as those two
reviewed changes. Another process that changes the repository between the final check and
the commit is detected only afterwards; a commit hook can still change what is
committed, which is reported, not undone; the object database gains
unreachable blobs and trees from verification.

Exit status: 0 verified (and committed with --commit), 2 invalid input or unsafe
review, 3 blocked (HEAD, digest, staged changes, extra edits, ongoing operation),
4 unsupported change or configuration, 5 Git failure, 6 commit failed (the report
says what happened to the index), 7 outcome uncertain or not as reviewed.
"""

import argparse
import contextlib
import hashlib
import hmac
import importlib.util
import os
import re
import stat
import subprocess
import sys
import tempfile
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
OK, INVALID, BLOCKED, UNSUPPORTED, GIT_FAILED, COMMIT_FAILED, UNCERTAIN = (
    0,
    2,
    3,
    4,
    5,
    6,
    7,
)
MAX_REVIEW = 1 << 20
MAX_BLOB = 1 << 20
MAX_PATHS = 50
MAX_MESSAGE = 4000
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_DIGEST = re.compile(r"[0-9a-f]{64}")
_COMMIT = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
_REGULAR = ("100644", "100755")
_OPERATIONS = (
    "MERGE_HEAD",
    "CHERRY_PICK_HEAD",
    "REVERT_HEAD",
    "REBASE_HEAD",
    "BISECT_LOG",
    "sequencer",
    "rebase-merge",
    "rebase-apply",
    "index.lock",
)
_REDIRECT = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_COMMON_DIR",
    "GIT_NAMESPACE",
    "GIT_PREFIX",
)
_GIT = (
    "git",
    "--no-optional-locks",
    "-c",
    "core.quotePath=false",
    "-c",
    "color.ui=false",
)


class Stop(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


# --- Git ----------------------------------------------------------------------------


def run_git(
    *args: str, data: bytes | None = None, index: Path | None = None
) -> subprocess.CompletedProcess[bytes]:
    env = {k: v for k, v in os.environ.items() if k not in _REDIRECT}
    if index is not None:
        env["GIT_INDEX_FILE"] = str(index)
    try:
        return subprocess.run(
            [*_GIT, *args],
            cwd=ROOT,
            input=data,
            capture_output=True,
            check=False,
            env=env,
        )
    except OSError as error:
        raise Stop(GIT_FAILED, "git could not be run") from error


def git(
    *args: str,
    ok: Sequence[int] = (0,),
    data: bytes | None = None,
    index: Path | None = None,
) -> bytes:
    done = run_git(*args, data=data, index=index)
    if done.returncode not in ok:
        raise Stop(GIT_FAILED, f"git {args[0]} failed (exit {done.returncode})")
    return done.stdout


def nul_list(data: bytes) -> list[bytes]:
    return [p for p in data.split(b"\0") if p]


def load_scope() -> Any:
    """check-scope.py, for its path rules (unsafe syntax, protected and secret paths)."""
    path = Path(__file__).resolve().parent / "check-scope.py"
    spec = importlib.util.spec_from_file_location("check_scope", path)
    if spec is None or spec.loader is None or not path.is_file():
        raise Stop(GIT_FAILED, "scripts/check-scope.py not found")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --- inputs ---------------------------------------------------------------------------


def read_review(review_id: str) -> bytes:
    if not _ID.fullmatch(review_id):
        raise Stop(INVALID, "unsafe review id")
    current = ROOT
    for part in (".local", "reviews"):
        current = current / part
        if current.is_symlink() or not current.is_dir():
            raise Stop(INVALID, "unsafe or missing .local/reviews")
    try:
        fd = os.open(
            current / f"{review_id}.diff", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        )
    except OSError:
        raise Stop(INVALID, "review not found or unsafe") from None
    with os.fdopen(fd, "rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise Stop(INVALID, "review is not a regular file")
        data = handle.read(MAX_REVIEW + 1)
    if not data or len(data) > MAX_REVIEW:
        raise Stop(INVALID, "review is empty or larger than 1 MiB")
    return data


def valid_message(message: str) -> str:
    if (
        not message.strip()
        or len(message) > MAX_MESSAGE
        or any(ord(c) < 32 and c not in "\n\t" or ord(c) == 127 for c in message)
    ):
        raise Stop(INVALID, "message is empty, too long or has control characters")
    return message


# --- repository state -----------------------------------------------------------------


def index_equals_head() -> bool:
    staged = set()
    for entry in nul_list(git("ls-files", "-s", "-z")):
        meta, _, path = entry.partition(b"\t")
        mode, oid, stage = meta.split(b" ")
        staged.add((mode, oid, stage, path))
    tree = set()
    for entry in nul_list(git("ls-tree", "-r", "-z", "--full-tree", "HEAD")):
        meta, _, path = entry.partition(b"\t")
        mode, _kind, oid = meta.split(b" ")
        tree.add((mode, oid, b"0", path))
    return staged == tree


def check_state(base: str) -> str:
    """Verify HEAD, branch, operations, configuration and index; return the branch."""
    head = run_git("rev-parse", "--verify", "-q", "HEAD")
    if head.returncode != 0:
        raise Stop(BLOCKED, "HEAD does not exist")
    actual = head.stdout.decode().strip()
    if actual != base:
        raise Stop(BLOCKED, f"HEAD is {actual}, expected {base}")
    branch = git("symbolic-ref", "-q", "HEAD", ok=(0, 1)).decode().strip()
    if not branch:
        raise Stop(BLOCKED, "detached HEAD is not supported")
    for name in _OPERATIONS:
        location = git("rev-parse", "--git-path", name).decode().strip()
        if (ROOT / location).exists():
            raise Stop(BLOCKED, f"ongoing Git operation or lock: {name}")
    if git("config", "--bool", "--get", "core.fileMode", ok=(0, 1)).strip() == b"false":
        raise Stop(UNSUPPORTED, "core.fileMode=false is not supported")
    for key in ("core.sparseCheckout", "core.splitIndex"):
        if git("config", "--bool", "--get", key, ok=(0, 1)).strip() == b"true":
            raise Stop(UNSUPPORTED, f"{key} is not supported")
    for entry in nul_list(git("ls-files", "-v", "-z")):
        tag = entry[:1]
        if tag == b"M":
            raise Stop(BLOCKED, "unmerged index entries")
        if tag != b"H":
            raise Stop(UNSUPPORTED, "index entries with skip-worktree or similar flags")
    if not index_equals_head():
        raise Stop(BLOCKED, "the index differs from HEAD (staged changes)")
    return branch


# --- expected result -------------------------------------------------------------------


@dataclass(frozen=True)
class Change:
    status: str
    mode: str
    oid: str
    path: str


@dataclass(frozen=True)
class Plan:
    base: str
    branch: str
    tree: str
    changes: tuple[Change, ...]
    unrelated: dict[str, str]


@contextlib.contextmanager
def disposable_index() -> Iterator[Path]:
    gitdir = Path(git("rev-parse", "--absolute-git-dir").decode().strip())
    folder = Path(tempfile.mkdtemp(prefix="aiel-commit-reviewed-", dir=gitdir))
    try:
        yield folder / "index"
    finally:
        for leftover in folder.iterdir():
            leftover.unlink(missing_ok=True)
        with contextlib.suppress(OSError):
            folder.rmdir()


def parse_changes(raw: bytes, scope: Any) -> list[Change]:
    tokens = raw.split(b"\0")
    changes = []
    for position in range(0, len(tokens) - 1, 2):
        old_mode, new_mode, _old, oid, status = tokens[position][1:].decode().split(" ")
        path = os.fsdecode(tokens[position + 1])
        try:
            scope.check_allowed_syntax(path)
        except scope.ScopeError:
            raise Stop(UNSUPPORTED, f"unsafe or protected path: {path!r}") from None
        if status not in ("A", "M", "D"):
            raise Stop(UNSUPPORTED, f"unsupported change {status}: {path}")
        if status == "D":
            # A deletion removes a regular file: it had a regular mode, has none now.
            supported = old_mode in _REGULAR and new_mode == "000000"
        else:
            supported = new_mode in _REGULAR and old_mode in (*_REGULAR, "000000")
        if not supported:
            raise Stop(
                UNSUPPORTED, f"not a regular file ({old_mode} -> {new_mode}): {path}"
            )
        changes.append(Change(status, new_mode, oid, path))
    if not changes:
        raise Stop(UNSUPPORTED, "the review changes nothing")
    if len(changes) > MAX_PATHS:
        raise Stop(UNSUPPORTED, f"more than {MAX_PATHS} reviewed paths")
    return sorted(changes, key=lambda c: c.path)


def expected_result(review: bytes, scope: Any) -> tuple[str, list[Change]]:
    with disposable_index() as index:
        git("read-tree", "HEAD", index=index)
        applied = run_git(
            "apply", "--cached", "--whitespace=nowarn", "-", data=review, index=index
        )
        if applied.returncode != 0:
            raise Stop(BLOCKED, "the review does not apply to HEAD")
        raw = git(
            "diff-index",
            "--cached",
            "--raw",
            "-z",
            "--no-abbrev",
            "--no-renames",
            "HEAD",
            index=index,
        )
        tree = git("write-tree", index=index).decode().strip()
    # The comparison above uses --no-renames, so an explicit rename or copy in the
    # review would look like a deletion plus an addition. Explicit rename and copy
    # headers are refused here (git apply --summary reads, never applies). A move
    # written as an independent deletion and addition has no such header and is
    # not detected: it is reviewed and committed as those two changes.
    summary = git("apply", "--summary", "-", data=review).decode(errors="replace")
    if any(line.startswith((" rename ", " copy ")) for line in summary.splitlines()):
        raise Stop(UNSUPPORTED, "renames and copies are not supported")
    changes = parse_changes(raw, scope)
    for change in changes:
        if change.status == "A":
            # check-scope.py refuses ignored allowed paths only when its snapshot is
            # taken; a review made another way could still add one, and staging by
            # object id would bypass .gitignore. Tracked paths are not affected.
            ignored = run_git("check-ignore", "-q", "--", change.path).returncode
            if ignored not in (0, 1):
                raise Stop(GIT_FAILED, "git check-ignore failed")
            if ignored == 0:
                raise Stop(UNSUPPORTED, f"new path is ignored by Git: {change.path}")
    for change in changes:
        if change.status == "D":
            continue  # nothing to read: the path is removed
        blob = git("cat-file", "blob", change.oid)
        if len(blob) > MAX_BLOB or b"\0" in blob:
            raise Stop(UNSUPPORTED, f"binary or oversized file: {change.path}")
        try:
            blob.decode("utf-8")
        except UnicodeDecodeError:
            raise Stop(UNSUPPORTED, f"not UTF-8 text: {change.path}") from None
    return tree, changes


# --- working tree ------------------------------------------------------------------------


def no_symlink_parents(path: str) -> None:
    current = ROOT
    for part in path.split("/")[:-1]:
        current = current / part
        if current.is_symlink():
            raise Stop(BLOCKED, f"symlink in path: {path}")


def fingerprint(path: str) -> str:
    """Mode and SHA-256 of a working-tree entry; symlinks are never followed."""
    try:
        no_symlink_parents(path)
    except Stop:
        return "unsafe"
    full = ROOT / path
    try:
        info = full.lstat()
    except FileNotFoundError:
        return "absent"
    if stat.S_ISLNK(info.st_mode):
        return "symlink " + hashlib.sha256(os.fsencode(os.readlink(full))).hexdigest()
    if not stat.S_ISREG(info.st_mode):
        return f"other {oct(info.st_mode)}"
    fd = os.open(full, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as handle:
        digest = hashlib.sha256(handle.read()).hexdigest()
    return f"{'755' if info.st_mode & stat.S_IXUSR else '644'} {digest}"


def check_worktree(changes: Sequence[Change]) -> None:
    attributes = nul_list(
        git(
            "check-attr",
            "-z",
            "filter",
            "ident",
            "working-tree-encoding",
            "--",
            *[c.path for c in changes],
        )
    )
    for position in range(0, len(attributes) - 2, 3):
        path, name, value = (
            part.decode(errors="replace")
            for part in attributes[position : position + 3]
        )
        if value != "unspecified":
            raise Stop(UNSUPPORTED, f"{path} uses the Git attribute {name}")
    for change in changes:
        no_symlink_parents(change.path)
        full = ROOT / change.path
        if change.status == "D":
            # lstat never follows a link, so a file, a directory, a symlink and a
            # dangling symlink at the deleted path are all found and refused.
            try:
                full.lstat()
            except FileNotFoundError:
                continue
            raise Stop(
                BLOCKED,
                f"reviewed deletion but the path exists in the working tree: {change.path}",
            )
        try:
            fd = os.open(full, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except OSError:
            raise Stop(
                BLOCKED,
                f"reviewed path is missing or not a regular file: {change.path}",
            ) from None
        with os.fdopen(fd, "rb") as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BLOB:
                raise Stop(
                    BLOCKED, f"reviewed path is not a regular text file: {change.path}"
                )
            data = handle.read()
        actual = (
            git("hash-object", "--no-filters", "--stdin", data=data).decode().strip()
        )
        mode = "100755" if info.st_mode & stat.S_IXUSR else "100644"
        if actual != change.oid or mode != change.mode:
            raise Stop(
                BLOCKED, f"working tree differs from the reviewed result: {change.path}"
            )


def unrelated_state(reviewed: set[str]) -> dict[str, str]:
    state = {}
    for entry in git("status", "--porcelain=v1", "-z", "--untracked-files=all").split(
        b"\0"
    ):
        if len(entry) > 3 and entry[2:3] == b" ":
            path = os.fsdecode(entry[3:])
            if path not in reviewed:
                state[path] = f"{entry[:2].decode()} {fingerprint(path)}"
    return state


def verify(review: bytes, base: str, scope: Any) -> Plan:
    branch = check_state(base)
    tree, changes = expected_result(review, scope)
    check_worktree(changes)
    return Plan(
        base, branch, tree, tuple(changes), unrelated_state({c.path for c in changes})
    )


# --- commit --------------------------------------------------------------------------------


def restore(plan: Plan) -> str:
    """Undo only this script's own staging, and only if nothing else touched the index."""
    if git("rev-parse", "HEAD").decode().strip() != plan.base:
        return "HEAD moved; index left as found"
    current = git("write-tree").decode().strip()
    head_tree = git("rev-parse", "HEAD^{tree}").decode().strip()
    if current == head_tree:
        return "index unchanged"
    if current != plan.tree:
        return "index changed by another process; left untouched"
    done = run_git(
        "--literal-pathspecs",
        "reset",
        "-q",
        "HEAD",
        "--",
        *[c.path for c in plan.changes],
    )
    if done.returncode != 0 or not index_equals_head():
        return "restoring the index failed; inspect it with git status"
    return "index restored"


def tail(output: bytes, lines: int = 8) -> str:
    text = output.decode(errors="replace").strip().splitlines()[-lines:]
    return "\n".join(f"  | {line[:160]}" for line in text)


def commit(plan: Plan, review: bytes, message: str, scope: Any) -> int:
    again = verify(review, plan.base, scope)
    if again != plan:
        raise Stop(BLOCKED, "the repository changed during verification")
    entries = b"".join(
        f"{c.mode} {c.oid}\t".encode() + os.fsencode(c.path) + b"\0"
        for c in plan.changes
    )
    staged = run_git("update-index", "-z", "--index-info", data=entries)
    if staged.returncode != 0 or git("write-tree").decode().strip() != plan.tree:
        print(
            f"COMMIT FAILED: staging did not produce the reviewed tree; {restore(plan)}"
        )
        return COMMIT_FAILED
    try:
        done = run_git("commit", f"--message={message}")
        code: int | None = done.returncode
        output = done.stdout + done.stderr
    except KeyboardInterrupt:
        code, output = None, b""
    head = run_git("rev-parse", "--verify", "-q", "HEAD").stdout.decode().strip()
    if head == plan.base:
        if code == 0:
            print(
                "UNCERTAIN: git commit reported success but HEAD did not move; nothing retried"
            )
            return UNCERTAIN
        if code is None:
            print(
                "UNCERTAIN: interrupted before the commit completed; inspect and do not retry blindly"
            )
            return UNCERTAIN
        print(f"COMMIT FAILED: git commit exited {code}; {restore(plan)}")
        if output.strip():
            print(tail(output))
        return COMMIT_FAILED
    return verify_commit(plan, head, code)


def verify_commit(plan: Plan, head: str, code: int | None) -> int:
    parents = git("rev-list", "--parents", "-n", "1", head).decode().split()
    problems = []
    if code != 0:
        problems.append(f"git commit exited {code} but HEAD moved")
    if parents[1:] != [plan.base]:
        problems.append(
            "the new commit does not have the reviewed base as its only parent"
        )
    if git("rev-parse", f"{head}^{{tree}}").decode().strip() != plan.tree:
        problems.append("the committed tree differs from the reviewed tree")
    if git("write-tree").decode().strip() != plan.tree:
        problems.append("the index differs from the committed tree")
    if git("symbolic-ref", "-q", "HEAD", ok=(0, 1)).decode().strip() != plan.branch:
        problems.append("the branch changed")
    if unrelated_state({c.path for c in plan.changes}) != plan.unrelated:
        problems.append("unrelated changes differ from before")
    if problems:
        print(
            f"UNCERTAIN: a commit {head} exists but: "
            + "; ".join(problems)
            + "; not undone, not retried"
        )
        return UNCERTAIN
    print(
        f"COMMITTED {head} parent {plan.base} tree {plan.tree} paths {len(plan.changes)}"
    )
    return OK


# --- command line ------------------------------------------------------------------------------


def report(plan: Plan, review_id: str, digest: str) -> None:
    print(f"REVIEW {review_id} sha256 {digest}")
    print(f"BASE {plan.base} branch {plan.branch.removeprefix('refs/heads/')}")
    for change in plan.changes:
        print(f"  {change.status} {change.mode} {change.path}")
    print(f"TREE {plan.tree}")
    print(f"UNRELATED {len(plan.unrelated)} changed paths, left untouched")


def main(argv: Sequence[str]) -> int:
    # Exact option names only: an abbreviation such as --comm must never commit.
    parser = argparse.ArgumentParser(prog="commit-reviewed.py", allow_abbrev=False)
    parser.add_argument("--review", required=True)
    parser.add_argument("--base", required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--message", required=True)
    parser.add_argument("--commit", action="store_true")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exit_:
        return OK if exit_.code == 0 else INVALID
    try:
        if not _COMMIT.fullmatch(args.base) or not _DIGEST.fullmatch(args.sha256):
            raise Stop(
                INVALID,
                "--base must be a full commit id and --sha256 64 lowercase hex digits",
            )
        message = valid_message(args.message)
        review = read_review(args.review)
        if not hmac.compare_digest(hashlib.sha256(review).hexdigest(), args.sha256):
            raise Stop(BLOCKED, "review digest mismatch")
        scope = load_scope()
        plan = verify(review, args.base, scope)
        report(plan, args.review, args.sha256)
        if not args.commit:
            print("PREVIEW OK: nothing staged or committed; add --commit to commit")
            return OK
        return commit(plan, review, message, scope)
    except Stop as stop:
        print(f"error: {stop}", file=sys.stderr)
        return stop.code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
