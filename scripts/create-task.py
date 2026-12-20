"""Create a local task file from a Markdown task and prepare its invocation.

    python3 -B scripts/create-task.py            read the clipboard (pbpaste), write
                                                 .local/tasks/<ID>.md, copy the invocation
    python3 -B scripts/create-task.py --stdin    read standard input; the clipboard is not used
    python3 -B scripts/create-task.py --check    validate only: nothing is written and the
                                                 clipboard is not changed (combine with --stdin)

Expected input (docs/templates/TASK.md): line 1 `# <ID> — <title>`, one
`Model: simple|standard|complex` line before the first section, then the six
sections Objective, Scope, Delta, Constraints, Acceptance Criteria and
Validation, each non-empty and in that order, and `END OF TASK` as the last
non-blank line. Headings, the model line and the end marker count only outside
fenced code blocks; an unclosed fence is an error. Extra `##` sections, a second
`# ` title, a second model line and a second end marker are errors. The ID is an
uppercase allowlist (`OPT-07.4A`, `FIX-3.8-CONTRACT`); the model is always
chosen by the author, never inferred.

The text is stored as given, apart from CRLF to LF and exactly one final
newline. The file is `.local/tasks/<ID>.md`, which must be ignored by Git, with no
symlink on the path. It is published atomically and never overwritten: identical
content already there is reused, different content is a conflict. Only after
success (new file or confirmed reuse) is the clipboard replaced with
`/aiel-<model> Execute .local/tasks/<ID>.md`; if that write fails the file is kept
and the invocation is printed. Clipboard text is only parsed, never executed or
logged; no Claude or AI service is called.

Exit status: 0 success, 2 usage error, 3 invalid task, 4 destination unsafe or
conflicting, 5 input could not be read, 6 clipboard write failed (file kept).
"""

import argparse
import hashlib
import os
import re
import secrets
import stat
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OK, USAGE, INVALID, UNSAFE, INPUT_FAILED, CLIPBOARD_FAILED = 0, 2, 3, 4, 5, 6
MAX_BYTES = 64 * 1024
SECTIONS = (
    "Objective",
    "Scope",
    "Delta",
    "Constraints",
    "Acceptance Criteria",
    "Validation",
)
MODELS = ("simple", "standard", "complex")
END = "END OF TASK"
_HEADER = re.compile(r"# ([A-Z][A-Z0-9]*(?:[-.][A-Z0-9]+)*) — (\S.*)")
_ATX = re.compile(r" {0,3}(#{1,6})(?=[ \t]|$)")
_FENCE_OPEN = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_FENCE_CLOSE = re.compile(r"^ {0,3}(`{3,}|~{3,})[ \t]*$")
_REDIRECT = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR")


class Stop(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Task:
    task_id: str
    model: str
    text: str  # normalized: LF line endings, one final newline

    @property
    def relative(self) -> str:
        return f".local/tasks/{self.task_id}.md"

    @property
    def invocation(self) -> str:
        return f"/aiel-{self.model} Execute {self.relative}"


# --- parsing ----------------------------------------------------------------------------


def normalize(raw: bytes) -> str:
    if not raw.strip():
        raise Stop(INVALID, "input is empty")
    if len(raw) > MAX_BYTES:
        raise Stop(INVALID, f"input is larger than {MAX_BYTES} bytes")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise Stop(INVALID, "input is not valid UTF-8") from None
    text = text.replace("\r\n", "\n").rstrip("\n") + "\n"
    if any(c < " " and c not in "\n\t" or c == "\x7f" for c in text):
        raise Stop(INVALID, "input has control characters (or a bare carriage return)")
    return text


def code_lines(lines: Sequence[str]) -> set[int]:
    """1-based numbers of lines inside or delimiting fenced code blocks."""
    inside: set[int] = set()
    fence: tuple[str, int, int] | None = None  # character, length, opening line
    for number, line in enumerate(lines, 1):
        if fence is None:
            opened = _FENCE_OPEN.match(line)
            if opened and not (opened.group(1)[0] == "`" and "`" in opened.group(2)):
                fence = (opened.group(1)[0], len(opened.group(1)), number)
                inside.add(number)
        else:
            inside.add(number)
            closed = _FENCE_CLOSE.match(line)
            if (
                closed
                and closed.group(1)[0] == fence[0]
                and len(closed.group(1)) >= fence[1]
            ):
                fence = None
    if fence is not None:
        raise Stop(
            INVALID, f"line {fence[2]}: code fence is never closed (truncated task?)"
        )
    return inside


def scan_headings(plain: Sequence[tuple[int, str]]) -> list[tuple[int, str]]:
    """The canonical `## <Section>` headings outside code, in order.

    ATX headings may be indented by up to three spaces and separated from their
    text by spaces or tabs, so those forms are recognised; only the exact form
    `## <Section>` is accepted. Any other level 1 or 2 heading, a duplicate, or an
    unknown section is an error. Messages carry the line number and fixed text,
    never the input. Setext (underlined) headings are not recognised.
    """
    found: list[tuple[int, str]] = []
    for number, line in plain:
        atx = _ATX.match(line)
        if number == 1 or atx is None:
            continue
        level = len(atx.group(1))
        if level == 1:
            raise Stop(INVALID, f"line {number}: a second title is not allowed")
        if level != 2:
            continue
        name = line[3:] if line.startswith("## ") else ""
        if name in SECTIONS:
            if any(known == name for _, known in found):
                raise Stop(INVALID, f"line {number}: duplicate section")
            found.append((number, name))
        elif re.fullmatch(r"## \S(.*\S)?", line):
            raise Stop(INVALID, f"line {number}: unexpected section")
        else:
            raise Stop(
                INVALID,
                f"line {number}: noncanonical section heading (use exactly `## <Name>`)",
            )
    return found


def parse(raw: bytes) -> Task:
    text = normalize(raw)
    lines = text.split("\n")[:-1]
    header = _HEADER.fullmatch(lines[0])
    if not header or len(header.group(1)) > 64:
        raise Stop(
            INVALID, "line 1 must be `# <ID> — <title>` with an uppercase task ID"
        )
    task_id = header.group(1)
    fenced = code_lines(lines)
    plain = [(n, line) for n, line in enumerate(lines, 1) if n not in fenced]
    headings = scan_headings(plain)
    models = [(n, line) for n, line in plain if line.startswith("Model:")]
    if len(models) != 1:
        raise Stop(
            INVALID, f"exactly one `Model:` line is required, found {len(models)}"
        )
    chosen = re.fullmatch(r"Model: (simple|standard|complex)", models[0][1])
    if not chosen:
        raise Stop(INVALID, "`Model:` must be exactly simple, standard or complex")
    names = [name for _, name in headings]
    for name in SECTIONS:
        if name not in names:
            raise Stop(INVALID, f"missing section: {name}")
    if names != list(SECTIONS):
        raise Stop(INVALID, "sections are not in the canonical order")
    if models[0][0] > headings[0][0]:
        raise Stop(INVALID, "`Model:` must come before the first section")
    ends = [n for n, line in plain if line == END]
    last = max(n for n, line in enumerate(lines, 1) if line.strip())
    if len(ends) != 1 or ends[0] != last:
        raise Stop(INVALID, f"`{END}` must appear once, as the last non-blank line")
    bounds = [n for n, _ in headings] + [ends[0]]
    for (start, name), stop in zip(headings, bounds[1:], strict=True):
        if not any(lines[i].strip() for i in range(start, stop - 1)):
            raise Stop(INVALID, f"section is empty: {name}")
    return Task(task_id, chosen.group(0).split(": ")[1], text)


# --- destination ------------------------------------------------------------------------------


def git_ignored(relative: str) -> bool:
    env = {k: v for k, v in os.environ.items() if k not in _REDIRECT}
    try:
        done = subprocess.run(
            ["git", "check-ignore", "-q", "--", relative],
            cwd=ROOT,
            capture_output=True,
            check=False,
            env=env,
        )
    except OSError:
        raise Stop(INPUT_FAILED, "git could not be run") from None
    if done.returncode not in (0, 1):
        raise Stop(INPUT_FAILED, "git check-ignore failed")
    return done.returncode == 0


def read_existing(path: Path) -> bytes | None:
    """Bytes of an existing regular file, None if absent; symlinks and others are unsafe."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    except OSError:
        raise Stop(UNSAFE, "destination is a symlink or cannot be opened") from None
    with os.fdopen(fd, "rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise Stop(UNSAFE, "destination is not a regular file")
        return handle.read(MAX_BYTES + 1)


def check_folders() -> bool:
    """Refuse symlinks or non-directories on the path; True if both folders exist."""
    present = True
    for folder in (ROOT / ".local", ROOT / ".local" / "tasks"):
        if folder.is_symlink():
            raise Stop(UNSAFE, f"{folder.name} is a symlink")
        if folder.exists() and not folder.is_dir():
            raise Stop(UNSAFE, f"{folder.name} is not a directory")
        present = present and folder.exists()
    return present


def destination_state(task: Task, *, create: bool) -> str:
    """`new` or `identical`; raises Stop for a conflict or unsafe destination."""
    present = check_folders()  # before Git: it refuses paths beyond a symlink
    if not git_ignored(task.relative):
        raise Stop(UNSAFE, f"{task.relative} is not ignored by Git")
    if create and not present:
        for folder in (ROOT / ".local", ROOT / ".local" / "tasks"):
            folder.mkdir(mode=0o700, exist_ok=True)
    if not present and not create:
        return "new"
    existing = read_existing(ROOT / ".local" / "tasks" / f"{task.task_id}.md")
    if existing is None:
        return "new"
    if existing == task.text.encode():
        return "identical"
    raise Stop(
        UNSAFE, f"{task.relative} exists with different content (not overwritten)"
    )


def publish(task: Task) -> str:
    """Create the task file without overwriting; return `created` or `reused`."""
    if destination_state(task, create=True) == "identical":
        return "reused"
    folder = ROOT / ".local" / "tasks"
    temp = folder / f".{task.task_id}.{secrets.token_hex(8)}.tmp"
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(task.text.encode())
            handle.flush()
            os.fsync(handle.fileno())
        os.link(
            temp, folder / f"{task.task_id}.md"
        )  # fails if it exists: no clobbering
    except FileExistsError:
        if read_existing(folder / f"{task.task_id}.md") == task.text.encode():
            return "reused"
        raise Stop(UNSAFE, f"{task.relative} appeared with different content") from None
    finally:
        temp.unlink(missing_ok=True)
    return "created"


# --- input and clipboard -------------------------------------------------------------------------


def read_clipboard() -> bytes:
    try:
        done = subprocess.run(["pbpaste"], capture_output=True, check=False, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        raise Stop(INPUT_FAILED, "pbpaste is unavailable; use --stdin") from None
    if done.returncode != 0:
        raise Stop(
            INPUT_FAILED, f"pbpaste failed (exit {done.returncode}); use --stdin"
        )
    return done.stdout


def write_clipboard(text: str) -> str | None:
    """None on success, otherwise a short reason."""
    try:
        done = subprocess.run(
            ["pbcopy"],
            input=text.encode(),
            capture_output=True,
            check=False,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "pbcopy is unavailable"
    return None if done.returncode == 0 else f"pbcopy failed (exit {done.returncode})"


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(prog="create-task.py", allow_abbrev=False)
    parser.add_argument(
        "--stdin", action="store_true", help="read stdin, not the clipboard"
    )
    parser.add_argument(
        "--check", action="store_true", help="validate only; write nothing"
    )
    try:
        args = parser.parse_args(argv)
    except SystemExit as exit_:
        return OK if exit_.code == 0 else USAGE
    try:
        raw = sys.stdin.buffer.read(MAX_BYTES + 2) if args.stdin else read_clipboard()
        task = parse(raw)
        digest = hashlib.sha256(task.text.encode()).hexdigest()[:12]
        if args.check:
            state = destination_state(task, create=False)
            print(f"VALID {task.task_id} model {task.model}; destination {state}")
            print(
                f"FILE {task.relative} ({len(task.text.encode())} bytes, sha256 {digest})"
            )
            print(f"INVOKE {task.invocation}")
            print("CHECK ONLY: nothing written, clipboard not changed")
            return OK
        outcome = publish(task)
        print(f"TASK {task.task_id} model {task.model} {outcome}")
        print(
            f"FILE {task.relative} ({len(task.text.encode())} bytes, sha256 {digest})"
        )
        print(f"INVOKE {task.invocation}")
        if args.stdin:
            print("CLIPBOARD not used (--stdin)")
            return OK
        failure = write_clipboard(task.invocation)
        if failure:
            print(
                f"CLIPBOARD WRITE FAILED: {failure}; the task file is kept; use the line above"
            )
            return CLIPBOARD_FAILED
        print("CLIPBOARD set to the invocation")
        return OK
    except Stop as stop:
        print(f"error: {stop}", file=sys.stderr)
        return stop.code
    except OSError:
        print("error: the task file could not be written", file=sys.stderr)
        return UNSAFE


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
