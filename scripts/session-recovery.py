"""Session recovery handoff from repository evidence (docs/AI_ENGINEERING_WORKFLOW.md §3).

    python3 -B scripts/session-recovery.py                       print the handoff
    python3 -B scripts/session-recovery.py --output .local/SESSION_RECOVERY.md
    python3 -B scripts/session-recovery.py --check FINGERPRINT   are its inputs unchanged?

Builds a compact Markdown handoff from the working tree: Git facts, the Project
Status checkpoint, the current block's tasks and decisions, the next recorded
action, open blockers and questions, and the workflow's roles, rules and
commands. Values are bounded, sanitised excerpts with their source; nothing is
inferred. A field that cannot be found is UNKNOWN.

Later decisions not yet in the repository can be supplied in the optional,
ignored .local/SESSION_DELTA.md (schema in §3 of the workflow). They are shown
separately, attributed, as pending canonical reconciliation; they never grant
Git, execution or security permissions. The script reads it and never edits it.

Output: stdout by default (no writes). --output writes only an ignored, new
.local/SESSION_RECOVERY[-NAME].md (no symlinks, never replaces a file).
--check compares a fingerprint with the current inputs (HEAD, branch, index,
working tree, upstream and the delta); CURRENT means unchanged inputs only.

Exit status: 0 handoff produced (or --check: current), 1 --check: stale,
2 missing, unsafe or unparseable source or delta, unsafe output or usage error,
3 inputs changed during generation (nothing published), 4 Git failure.
"""

import argparse
import ast
import hashlib
import importlib.util
import os
import re
import secrets
import subprocess
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OK, STALE, INVALID, CHANGED, GIT_FAILED = 0, 1, 2, 3, 4
STATUS = "docs/PROJECT_STATUS.md"
WORKFLOW = "docs/AI_ENGINEERING_WORKFLOW.md"
INDEX = "docs/adr/DECISION_INDEX.md"
REPORT = "docs/templates/REPORT.md"
LEARNING = "docs/LEARNING_ROADMAP.md"
BRIEF = "docs/PROJECT_BRIEF.md"
SOURCES = (
    STATUS,
    WORKFLOW,
    "docs/IMPLEMENTATION_ROADMAP.md",
    INDEX,
    REPORT,
    LEARNING,
    BRIEF,
)
ARCHITECTURE = "docs/ARCHITECTURE.md"
STANDARDS = "docs/ENGINEERING_STANDARDS.md"
TASK_TEMPLATE = "docs/templates/TASK.md"
ARCHITECT_SOURCES = (ARCHITECTURE, STANDARDS, TASK_TEMPLATE)
TARGETS = ("claude", "architect")
SOFT_BUDGETS = {"claude": 1000, "architect": 2000}
CUT_MARK = "… [truncated; read the source]"
_SHORT = {
    STATUS: "Status",
    WORKFLOW: "Workflow",
    INDEX: "Index",
    REPORT: "Report",
    LEARNING: "Learning",
    BRIEF: "Brief",
    ARCHITECTURE: "Architecture",
    STANDARDS: "Standards",
    TASK_TEMPLATE: "Template",
}
REQUIRED = (STATUS, WORKFLOW)
DELTA = ".local/SESSION_DELTA.md"
DELTA_KEYS = (
    "Source",
    "Date",
    "Affects",
    "Recorded state",
    "Decision",
    "Reconcile when",
)
DELTA_LIMITS = (30, 400, 16384)  # entries, characters per field, bytes
LIMIT, LIST_LIMIT = 240, 8
_OUTPUT = re.compile(
    r"\.local/SESSION_RECOVERY(?:-[A-Za-z0-9][A-Za-z0-9._-]{0,40})?\.md"
)
_TASK = re.compile(r"^#### Task (\d+(?:\.\d+)+) — (.+?) \(([^()]*)\)\s*$")
_RECORDED = re.compile(r'^((?:docs/)[\w./-]+\.md) § (.+?): "(.+)"$')
_GRANTS = re.compile(
    r"\b(commit|push|merge|deploy|release|credential|secret|permission)s?\b",
    re.IGNORECASE,
)
_SECRETISH = re.compile(
    r"(sk-[A-Za-z0-9_-]{8,}|AKIA[0-9A-Z]{12,}|gh[pousr]_[A-Za-z0-9]{20,}"
    r"|(?i:(?:password|secret|token|api[_-]?key)\s*[:=]\s*)\S+)"
)
_ABSOLUTE = re.compile(r"(?:/Users|/home|/private|/var|/tmp|[A-Za-z]:\\)[^\s`)|]*")
_SECRET_NAME = re.compile(
    r"(^|/)(\.env(\.[^/]*)?|[^/]*\.(pem|key|p12|pfx)|id_(rsa|ed25519|ecdsa)[^/]*)$"
)
_GIT = (
    "git",
    "--no-optional-locks",
    "-c",
    "core.quotePath=false",
    "-c",
    "color.ui=false",
)


class RecoveryError(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


# --- inputs -----------------------------------------------------------------------


def git(*args: str, ok: Sequence[int] = (0,)) -> bytes:
    try:
        done = subprocess.run(
            [*_GIT, *args], cwd=ROOT, capture_output=True, check=False
        )
    except OSError as error:
        raise RecoveryError(GIT_FAILED, "git could not be run") from error
    if done.returncode not in ok:
        raise RecoveryError(GIT_FAILED, f"git {args[0]} failed")
    return done.stdout


def symlinked(rel: str) -> bool:
    current = ROOT
    for part in rel.split("/"):
        current = current / part
        if current.is_symlink():
            return True
    return False


def plain(rel: str) -> bool:
    """A regular file reached without symlinks."""
    return not symlinked(rel) and (ROOT / rel).is_file()


def read(rel: str) -> str | None:
    if not plain(rel):
        return None
    try:
        return (ROOT / rel).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def sanitize(text: str, limit: int = LIMIT) -> str:
    """Bounded, single-line, link-free text with paths and secrets redacted."""
    text = re.sub(r"\[([^\]]*)\]\(([^)]*)\)", r"\1", text)
    text = _ABSOLUTE.sub("<path>", text)
    text = _SECRETISH.sub("[REDACTED]", text)
    text = re.sub(r"[\x00-\x1f\x7f]", " ", text)
    text = re.sub(r"\s+", " ", text).replace("**", "").strip()
    if len(text) <= limit:
        return text
    return f"{text[:limit].rstrip()} {CUT_MARK}"


def section(text: str, heading: str) -> str | None:
    """Body of the first heading equal to `heading`, up to the next heading of its level."""
    level = len(heading) - len(heading.lstrip("#"))
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if line.strip() == heading:
            body = []
            for following in lines[index + 1 :]:
                match = re.match(r"^(#+) ", following)
                if match and len(match.group(1)) <= level:
                    break
                body.append(following)
            return "\n".join(body)
    return None


def table(body: str) -> dict[str, str]:
    rows: dict[str, str] = {}
    for line in body.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if line.startswith("|") and len(cells) >= 2 and not set(cells[0]) <= set("-: "):
            rows.setdefault(cells[0], "|".join(cells[1:]))
    return rows


def upstream() -> tuple[str, str]:
    """(configured upstream name or "", its locally resolved revision or "unavailable")."""
    name = git("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}", ok=(0, 128))
    revision = git("rev-parse", "--verify", "-q", "@{u}", ok=(0, 1, 128))
    return name.decode().strip(), revision.decode().strip() or "unavailable"


def delta_bytes() -> bytes:
    if symlinked(DELTA):
        return b"unsafe:symlink"
    path = ROOT / DELTA
    if not path.exists():
        return b"absent"
    if not path.is_file():
        return b"unsafe:not-a-file"
    return b"present\0" + path.read_bytes()


# The only scripts the Architect handoff describes or hashes. Anything else in scripts/
# (experimental, unrelated, ignored) is neither read nor allowed to inject content.
APPROVED_TOOLS = (
    "scripts/check-docs.py",
    "scripts/check-scope.py",
    "scripts/commit-reviewed.py",
    "scripts/context-state.py",
    "scripts/create-task.py",
    "scripts/session-recovery.py",
    "scripts/validate.py",
)


def visible_tools() -> list[str]:
    """Approved tools that exist as plain files Git tracks or would track (not ignored)."""
    listed = {
        os.fsdecode(p)
        for p in git(
            "ls-files", "-co", "--exclude-standard", "-z", "--", "scripts"
        ).split(b"\0")
    }
    return [rel for rel in APPROVED_TOOLS if rel in listed and plain(rel)]


def fingerprint(target: str = "claude") -> str:
    """Digest of every input: Git state, upstream, untracked files, sources and the delta.

    The Architect target also covers its extra sources and the tool scripts, so a
    change to any of them makes an older Architect handoff STALE (and only that one).
    """
    sha = hashlib.sha256()
    name, revision = upstream()
    for part in (
        git("rev-parse", "HEAD"),
        git("symbolic-ref", "-q", "HEAD", ok=(0, 1)),
        git("ls-files", "-s", "-z"),
        git("diff", "--binary", "--no-ext-diff", "--no-textconv", "HEAD"),
        f"upstream\0{name}\0{revision}".encode(),
        git("config", "--local", "--get-regexp", r"^branch\.", ok=(0, 1)),
        delta_bytes(),
    ):
        sha.update(hashlib.sha256(part).digest())
    untracked = git("ls-files", "-o", "--exclude-standard", "-z").decode().split("\0")
    for rel in sorted(p for p in untracked if p):
        sha.update(rel.encode() + b"\0")
        full = ROOT / rel
        if full.is_file() and not full.is_symlink():
            sha.update(hashlib.sha256(full.read_bytes()).digest())
    extra = (*ARCHITECT_SOURCES, *APPROVED_TOOLS) if target == "architect" else ()
    approved = set(visible_tools()) if target == "architect" else set()
    for rel in (*SOURCES, *extra):
        content = read(rel) if rel not in APPROVED_TOOLS or rel in approved else None
        sha.update(
            rel.encode() + b"\0" + hashlib.sha256((content or "").encode()).digest()
        )
    return sha.hexdigest()


# --- optional decision delta --------------------------------------------------------


@dataclass
class Entry:
    id: str
    fields: dict[str, str]
    state: str = (
        ""  # pending reconciliation, not recorded, or NEEDS CONFIRMATION reason
    )


def read_delta() -> list[Entry]:
    """Validated entries of .local/SESSION_DELTA.md; [] if absent; error if unsafe or malformed."""
    raw = delta_bytes()
    if raw == b"absent":
        return []
    if raw.startswith(b"unsafe"):
        raise RecoveryError(INVALID, f"{DELTA} is unsafe ({raw.decode()[7:]})")
    max_entries, max_field, max_bytes = DELTA_LIMITS
    if len(raw) > max_bytes:
        raise RecoveryError(INVALID, f"{DELTA} is larger than {max_bytes} bytes")
    try:
        text = raw[len(b"present\0") :].decode("utf-8")
    except UnicodeDecodeError:
        raise RecoveryError(INVALID, f"{DELTA} is not UTF-8") from None
    if text.lstrip().startswith("# Session recovery handoff"):
        raise RecoveryError(INVALID, f"{DELTA} is a generated handoff, not a delta")
    entries: list[Entry] = []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip() or (number == 1 and line.startswith("# ")):
            continue
        heading = re.fullmatch(r"## (D-\d{3})", line.strip())
        item = re.fullmatch(r"- ([A-Za-z ]+): (.+)", line.strip())
        if heading:
            if any(e.id == heading.group(1) for e in entries):
                raise RecoveryError(
                    INVALID, f"{DELTA}:{number}: duplicate id {heading.group(1)}"
                )
            entries.append(Entry(heading.group(1), {}))
        elif item and entries and item.group(1) in (*DELTA_KEYS, "Status"):
            key, value = item.group(1), item.group(2).strip()
            if key in entries[-1].fields or len(value) > max_field:
                raise RecoveryError(
                    INVALID, f"{DELTA}:{number}: repeated or too long {key}"
                )
            entries[-1].fields[key] = value
        else:
            raise RecoveryError(
                INVALID, f"{DELTA}:{number}: not part of the delta schema"
            )
    if len(entries) > max_entries:
        raise RecoveryError(INVALID, f"{DELTA}: more than {max_entries} entries")
    for entry in entries:
        missing = [k for k in DELTA_KEYS if k not in entry.fields]
        status = entry.fields.get("Status", "active")
        try:
            date.fromisoformat(entry.fields.get("Date", ""))
        except ValueError:
            missing.append("Date (YYYY-MM-DD)")
        if missing or status not in ("active", "superseded"):
            raise RecoveryError(
                INVALID,
                f"{DELTA}: {entry.id} invalid: {', '.join(missing) or 'Status'}",
            )
    return entries


def primary_action(status: str | None) -> str | None:
    """First sentence of item 1 of the Next implementation action section."""
    body = section(status or "", "## Next implementation action")
    item = re.search(r"^1\. (.+)$", body or "", re.MULTILINE)
    return re.split(r"(?<=\.) ", item.group(1).strip())[0] if item else None


def same_action(a: str, b: str) -> bool:
    def norm(text: str) -> str:
        return re.sub(r"\s+", " ", text).strip().rstrip(".")

    return norm(a) == norm(b)


NEXT_ACTION = re.compile(r"next (permitted )?action", re.IGNORECASE)


def assess(entries: list[Entry], sources: dict[str, str | None]) -> None:
    """Mark each entry as pending reconciliation, attributed only, or NEEDS CONFIRMATION."""
    active = [e for e in entries if e.fields.get("Status", "active") == "active"]
    affects = Counter(e.fields["Affects"].strip().lower() for e in active)
    for entry in entries:
        if entry not in active:
            entry.state = "superseded (not effective)"
            continue
        if affects[entry.fields["Affects"].strip().lower()] > 1:
            entry.state = (
                "NEEDS CONFIRMATION: several active entries affect the same item"
            )
            continue
        recorded = entry.fields["Recorded state"].strip()
        if recorded.lower() == "not recorded":
            if NEXT_ACTION.search(entry.fields["Affects"]):
                # A next action must be reconciled against the primary recorded one.
                entry.state = (
                    "NEEDS CONFIRMATION: a next-action entry needs a verifiable "
                    f"reference to {STATUS} § Next implementation action"
                )
            else:
                entry.state = "not recorded in the repository; attributed decision only"
            continue
        match = _RECORDED.match(recorded)
        if not match:
            entry.state = 'NEEDS CONFIRMATION: Recorded state must be "not recorded" or <path> § <heading>: "<text>"'
            continue
        path, heading, quoted = match.groups()
        text = sources.get(path) if path in SOURCES else None
        if (
            NEXT_ACTION.search(entry.fields["Affects"])
            or heading == "Next implementation action"
        ):
            # Only the primary recorded action counts; a quote elsewhere proves nothing.
            primary = primary_action(sources.get(STATUS))
            if (path, heading) != (STATUS, "Next implementation action"):
                entry.state = (
                    f"NEEDS CONFIRMATION: a next-action entry must quote {STATUS} "
                    "§ Next implementation action"
                )
            elif primary is None:
                entry.state = (
                    "NEEDS CONFIRMATION: no primary recorded action (item 1) found"
                )
            elif same_action(quoted, primary):
                entry.state = "pending canonical reconciliation (repository still records the older state)"
            else:
                entry.state = "NEEDS CONFIRMATION: the primary recorded action changed since this entry"
            continue
        body = next(
            (
                section(text, h)
                for h in (f"## {heading}", f"### {heading}", f"#### {heading}")
                if text and section(text, h) is not None
            ),
            None,
        )
        normal = re.sub(r"\s+", " ", body or "")
        if body is None:
            entry.state = f"NEEDS CONFIRMATION: {path} § {heading} not found"
        elif re.sub(r"\s+", " ", quoted) in normal:
            entry.state = "pending canonical reconciliation (repository still records the older state)"
        else:
            entry.state = "NEEDS CONFIRMATION: the repository no longer records the quoted state (reconciled or superseded?)"


def effective(entry: Entry) -> bool:
    return entry.state.startswith(("pending", "not recorded"))


# --- extraction --------------------------------------------------------------------


@dataclass
class Handoff:
    lines: list[str] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)
    partial: list[str] = field(default_factory=list)  # lists with items left out
    cut: list[str] = field(default_factory=list)  # text shortened to its display limit
    level: int = 2

    def heading(self, title: str) -> None:
        self.lines += ["", f"{'#' * self.level} {title}", ""]

    def text(self, value: str, limit: int, label: str) -> str:
        """Sanitised text; a cut is recorded so coverage cannot stay complete."""
        shown = sanitize(value, limit)
        if shown.endswith(CUT_MARK):
            self.cut.append(label)
        return shown

    def fact(
        self,
        label: str,
        value: str | None,
        source: str,
        why: str = "",
        limit: int = LIMIT,
    ) -> None:
        if value:
            tag = f" _({source})_" if source else ""
            self.lines.append(f"- **{label}:** {self.text(value, limit, label)}{tag}")
        else:
            self.unknown.append(label)
            reason = why or f"not found in {source}"
            self.lines.append(f"- **{label}:** UNKNOWN — {reason}; NEEDS CONFIRMATION")

    def items(self, label: str, values: list[str], source: str) -> None:
        if not values:
            self.fact(label, None, source)
            return
        shown = values[:LIST_LIMIT]
        self.lines.append(f"- **{label}** _({source})_:")
        self.lines += [f"  - {self.text(v, 300, label)}" for v in shown]
        if len(values) > len(shown):
            self.partial.append(label)
            self.lines.append(
                f"  - PARTIAL: {len(values) - len(shown)} more in {source}; review them before acting"
            )


def list_items(body: str) -> list[str]:
    """Top-level items with their continuation lines and nested items; other text kept."""
    groups: list[list[str]] = []
    blank = False
    for line in body.splitlines():
        if not line.strip():
            blank = True
            continue
        top = re.match(r"^(?:[-*]|\d+\.) (.+)$", line)
        nested = re.match(r"^\s+(?:[-*]|\d+\.) (.+)$", line)
        if top:
            groups.append([top.group(1).strip()])
        elif groups and (line[0].isspace() or not blank):
            if nested:
                groups[-1].append("; " + nested.group(1).strip())
            else:
                groups[-1].append(" " + line.strip())
        else:
            groups.append(
                [line.strip()]
            )  # text outside the list is kept, never dropped
        blank = False
    return ["".join(g) for g in groups]


def statements(body: str | None) -> list[str] | None:
    """All items of a blockers or questions section; resolved history is left out."""
    if body is None:
        return None
    if re.search(r"^(?:[-*]|\d+\.) ", body, re.MULTILINE):
        return list_items(body)
    paragraphs = [p for p in re.split(r"\n\s*\n", body.strip()) if p.strip()]
    if not paragraphs:
        return None
    first = re.sub(r"\s+", " ", paragraphs[0]).strip()
    rest = re.split(r"(?<=\.) ", first)[1:] + paragraphs[1:]
    if re.match(r"None( recorded)?\.", first) and all(
        "resolved" in r.lower() for r in rest
    ):
        return ["None" + (" (resolved history in the source)" if rest else "")]
    return [re.sub(r"\s+", " ", p).strip() for p in paragraphs]


def area(path: str) -> str:
    if _SECRET_NAME.search(path):
        return "(secret-bearing name)"
    return path.split("/")[0] if "/" in path else "(root)"


def src(path: str, part: str = "") -> str:
    """Short source label (the handoff header lists the paths)."""
    return f"{_SHORT.get(path, path)} {part}".strip()


def git_facts(
    out: Handoff, sources: Sequence[str] = SOURCES, recent: int = 0
) -> list[str]:
    head = git("rev-parse", "HEAD").decode().strip()
    branch = git("symbolic-ref", "-q", "--short", "HEAD", ok=(0, 1)).decode().strip()
    subject = out.text(git("log", "-1", "--format=%s").decode(), 160, "latest commit")
    name, revision = upstream()
    status = (
        git("status", "--porcelain=v1", "-z", "--untracked-files=all")
        .decode()
        .split("\0")
    )
    entries = [e for e in status if len(e) > 3 and e[2] == " "]
    staged = sum(1 for e in entries if e[0] not in " ?")
    unstaged = sum(1 for e in entries if e[1] not in " ?")
    untracked = sum(1 for e in entries if e.startswith("??"))
    paths = [e[3:] for e in entries]
    out.heading("Git (local)")
    out.lines.append(
        f"- **Branch/HEAD:** {branch or 'DETACHED'} @ {head} — latest commit: {subject}"
    )
    if name and revision != "unavailable":
        behind, ahead = (
            git("rev-list", "--left-right", "--count", "@{u}...HEAD").decode().split()
        )
        out.fact(
            "Upstream",
            f"{name}@{revision[:12]} behind {behind}, ahead {ahead} "
            "(local tracking ref, not a live remote check)",
            "git",
        )
    else:
        out.fact(
            "Upstream", None, "git", "no upstream configured or not resolvable locally"
        )
    areas = ", ".join(f"{g} {n}" for g, n in sorted(Counter(map(area, paths)).items()))
    out.fact(
        "Changes",
        f"staged {staged}, unstaged {unstaged}, untracked {untracked}"
        + (f"; areas: {areas}" if paths else ""),
        "git status",
        limit=700,
    )
    dirty = [s for s in sources if s in paths]
    out.lines.append(
        f"- **Dirty canonical inputs:** {', '.join(dirty) if dirty else 'none'} "
        "(uncommitted text is working-tree content, not a recorded checkpoint)"
    )
    if recent:
        subjects = git("log", "-n", str(recent), "--format=%s").decode().splitlines()
        out.lines.append(
            "- **Recent commits (latest first):** "
            + " | ".join(out.text(s, 110, "recent commit") for s in subjects)
        )
    return dirty


@dataclass
class Product:
    stage: str = ""
    block: str = ""
    block_number: str = ""
    approved: str | None = None
    next_action: str | None = None
    learning_line: str | None = None
    block_source: str = ""


def is_none(items: list[str]) -> bool:
    return len(items) == 1 and re.match(r"None\b", items[0]) is not None


def product_facts(
    out: Handoff, status: str, index: str | None, *, compact: bool = False
) -> Product:
    checkpoint = section(status, "## Current checkpoint")
    if checkpoint is None:
        raise RecoveryError(
            INVALID, f"{STATUS}: section 'Current checkpoint' not found"
        )
    fields = table(checkpoint)
    if not fields:
        raise RecoveryError(INVALID, f"{STATUS}: checkpoint table not parseable")
    source = src(STATUS, "§Current checkpoint")
    result = Product(block=fields.get("Current block", ""))
    result.stage = fields.get("Current stage", "").split(" (")[0]
    out.heading("Product and development (repository evidence)")
    out.fact("Current stage", result.stage, source)
    out.fact("Current block", result.block.split(". ")[0], source)
    out.fact(
        "Last completed block",
        fields.get("Last completed block", "").split(" (")[0],
        source,
    )
    cell = fields.get("Blockers")
    if cell is None or cell.strip().lower() != "none":
        out.fact("Blockers (checkpoint)", cell, source, limit=400)
    match = re.match(r"Block (\d+(?:\.\d+)?) — ", result.block)
    result.block_number = match.group(1) if match else ""
    heading = next(
        (
            line
            for line in status.splitlines()
            if match and line.startswith(f"### Block {match.group(1)} — ")
        ),
        None,
    )
    block_body = section(status, heading) if heading else None
    tasks = []
    for line in (block_body or "").splitlines():
        task = _TASK.match(line)
        if task:
            tasks.append(
                (
                    task.group(1),
                    task.group(2),
                    [t.strip() for t in task.group(3).split(";")],
                )
            )
    block_source = src(STATUS, f"§Block {result.block_number or '?'} tasks")
    result.block_source = block_source
    if tasks:
        out.lines.append(f"- **Current block tasks** _({block_source})_:")
        for task_id, title, tokens in tasks:
            out.lines.append(
                f"  - Task {task_id} — {out.text(title, 120, f'Task {task_id}')}: "
                f"{out.text('; '.join(tokens), 120, f'Task {task_id}')}"
            )
        conflicts = []
        for task_id, _, tokens in tasks:
            clause = re.search(rf"Task {re.escape(task_id)}\b[^;]*", result.block)
            said = clause.group(0) if clause else ""
            if clause and ("approved" in tokens) != bool(
                re.search(r"(?<!not )\bapproved\b", said)
            ):
                conflicts.append(task_id)
        if conflicts:
            out.unknown.append("Approval state")
            out.lines.append(
                f"- **Approval state:** CONFLICT for {', '.join(conflicts)} between the "
                f"checkpoint and the task headings; NEEDS CONFIRMATION _({STATUS})_"
            )
        approved = [t for t in tasks if "approved" in t[2] and t[0] not in conflicts]
        pending = [t for t in tasks if "approved" not in t[2] or t[0] in conflicts]
        result.approved = approved[-1][0] if approved else None
        out.fact(
            "Last explicitly approved task",
            result.approved,
            block_source,
            "no task heading records 'approved'",
        )
        if not compact:  # the task list above already shows each status
            out.fact(
                "Not yet approved",
                ", ".join(f"{t[0]} ({'; '.join(t[2])})" for t in pending)
                or "none recorded",
                block_source,
                limit=400,
            )
    else:
        out.fact("Current block tasks", None, block_source)
    nxt = section(status, "## Next implementation action")
    item = re.search(
        r"^1\. (.+)$", nxt or "", re.MULTILINE
    )  # same rule as primary_action
    sentences = re.split(r"(?<=\.) ", item.group(1)) if item else []
    result.next_action = sentences[0] if sentences else None
    next_source = src(STATUS, "§Next implementation action")
    out.fact("Next recorded action", result.next_action, next_source)
    if len(sentences) > 1:
        out.fact(
            "Condition on further work", " ".join(sentences[1:]), next_source, limit=400
        )
    blockers = statements(section(status, "### Blockers")) or []
    questions = statements(section(status, "### Open questions for review")) or []
    if is_none(blockers) and is_none(questions):
        out.lines.append(
            f"- **Blockers and open questions:** none recorded _({src(STATUS, '§Blockers, §Open questions')})_"
        )
    else:
        out.items("Recorded blockers", blockers, src(STATUS, "§Blockers"))
        out.items(
            "Open questions", questions, src(STATUS, "§Open questions for review")
        )
    learning = re.search(
        r"^\*\*Learning[^*]*\*\*\s*(.+)$", block_body or "", re.MULTILINE
    )
    result.learning_line = learning.group(1) if learning else None
    ids: list[str] = []
    records: list[str] = []
    for line in (index or "").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if (
            line.startswith("| DI-")
            and len(cells) >= 6
            and result.block_number
            and re.search(
                rf"(?<![\d.]){re.escape(result.block_number)}(?![\d])", cells[5]
            )
        ):
            ids.append(cells[0])
            record = re.search(r"\(([^)#]+\.md)", cells[3])
            if record and record.group(1) not in records:
                records.append(record.group(1))
    out.items(
        "Decision references",
        [f"{', '.join(ids)}; records: {', '.join(records) or 'none linked'}"]
        if ids
        else [],
        src(INDEX, "Block column; titles there"),
    )
    return result


@dataclass
class Learning:
    heading: str
    values: dict[str, str] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)


_LEARNING_KEYS = ("Stage", "Block", "Covered", "Next topic", "Depth", "Resume", "Pace")
_LEARNING_HEADING = re.compile(r"## (?:\d+\. )?Learning progress checkpoint")


def read_learning(text: str | None) -> Learning | None:
    """The canonical learning checkpoint, or None if the document or section is absent."""
    heading = next(
        (
            line.strip()
            for line in (text or "").splitlines()
            if _LEARNING_HEADING.fullmatch(line.strip())
        ),
        None,
    )
    if text is None or heading is None:
        return None
    learning = Learning(heading=heading[3:])
    for line in (section(text, heading) or "").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if not line.startswith("|") or len(cells) < 2 or cells[0] not in _LEARNING_KEYS:
            continue
        key, value = cells[0], "|".join(cells[1:]).strip()
        if learning.values.setdefault(key, value) != value:
            learning.problems.append(f"conflicting {key} rows")
    depth = learning.values.get("Depth", "")
    if depth and not re.match(r"[BPD]\b", depth):
        learning.problems.append(
            "Depth must start with B, P or D (Learning Roadmap §1)"
        )
    return learning


_DEPTH_MARKER = re.compile(r"\(([BPD])(?:,\s*([A-Za-z]+))?\)")


def depth_names(text: str | None) -> dict[str, str]:
    """Letter -> name from the depth convention table of the Learning Roadmap, if present."""
    heading = next(
        (
            line.strip()
            for line in (text or "").splitlines()
            if re.fullmatch(r"## (?:\d+\. )?Depth convention", line.strip())
        ),
        None,
    )
    names: dict[str, str] = {}
    for line in (section(text or "", heading) or "").splitlines() if heading else []:
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        letter = re.fullmatch(r"\*\*([BPD])\*\*", cells[0]) if len(cells) > 1 else None
        if letter:
            names[letter.group(1)] = cells[1]
    return names


# The only sentences accepted as agreement with the checkpoint. Each is anchored to the
# whole sentence and built from the checkpoint topic and a depth marker; nothing else is
# interpreted. Adding a form is a deliberate change here, not a wider pattern.
_POSITIVE_FORMS = (
    "Resume {topic} {depth}",
    "Next topic: {topic} {depth}",
    "{lead}before resuming {topic} {depth}",  # lead: any text without a depth marker
)
_ACCEPTED_FORMS = "`Resume <topic> (<depth>)`, `Next topic: <topic> (<depth>)` or `... before resuming <topic> (<depth>)`"


def is_positive_statement(sentence: str, topic: str, marker: str) -> bool:
    """True if the whole sentence is one of the accepted positive forms."""
    return any(
        re.fullmatch(
            form.format(
                topic=re.escape(topic), depth=re.escape(marker), lead=r"[^()]*?\b"
            )
            + r"\.?",
            sentence.strip(),
            re.IGNORECASE,
        )
        for form in _POSITIVE_FORMS
    )


def match_learning_entry(
    entry: Entry, topic: str, depth: str, names: dict[str, str]
) -> str | None:
    """None only if an active learning decision positively restates the checkpoint.

    Agreement needs exactly one depth marker, attached to the checkpoint topic, with the
    checkpoint's depth, in a sentence that is one of the accepted positive forms. A
    different depth or topic, several markers, a marker not attached to the topic, no
    marker, or any other sentence shape is reported, never taken as agreement.
    """
    decision = entry.fields["Decision"]
    markers = list(_DEPTH_MARKER.finditer(decision))
    if not markers:
        return "states no depth as `<topic> (<depth>)`, so it cannot be matched"
    for marker in markers:
        word, known = marker.group(2), names.get(marker.group(1))
        if word and known and word.lower() != known.lower():
            return "has a depth whose name does not match its letter"
    if len(markers) != 1:
        return "has several depth markers, so it cannot be matched"
    marker = markers[0]
    attached = re.search(
        rf"(?<!\w){re.escape(topic)}$",
        decision[: marker.start()].rstrip(),
        re.IGNORECASE,
    )
    if attached:
        if marker.group(1) != depth[0]:
            return f"states depth {marker.group(1)} for {topic}, but the checkpoint records {depth[0]}"
        sentence = next(
            s for s in re.split(r"(?<=\.) ", decision) if marker.group(0) in s
        )
        if is_positive_statement(sentence, topic, marker.group(0)):
            return None
        return f"is not an accepted positive form ({_ACCEPTED_FORMS}), so it cannot be matched"
    if topic.lower() in decision.lower():
        return "mentions the checkpoint topic but not as `<topic> (<depth>)`, so it cannot be matched"
    return "names a different topic or depth than the checkpoint"


def learning_facts(
    out: Handoff,
    learning: Learning | None,
    product: Product,
    entries: list[Entry],
    names: dict[str, str],
) -> None:
    if learning is None:
        out.fact(
            "Learning topic and depth",
            product.learning_line,
            product.block_source or src(STATUS),
            f"no checkpoint in {src(LEARNING, '§Learning progress checkpoint')} "
            "or in the current block section",
        )
        return
    source = src(LEARNING, f"§{learning.heading}")
    values = learning.values
    topic, depth = values.get("Next topic"), values.get("Depth")
    out.fact(
        "Learning topic and depth",
        f"{topic}, depth {depth}" if topic and depth else None,
        source,
        "next topic or depth missing in the checkpoint",
    )
    progress = [
        f"{label}: {values[key]}"
        for key, label in (
            ("Covered", "covered"),
            ("Resume", "resume"),
            ("Pace", "pace"),
        )
        if key in values
    ]
    if progress:
        out.lines.append(
            f"- **Learning progress:** {out.text('; '.join(progress), 400, 'Learning progress')}"
        )
    problems = list(learning.problems)
    named = re.fullmatch(r"([BPD]) \(([^)]*)\)", depth or "")
    if (
        named
        and names.get(named.group(1))
        and names[named.group(1)].lower() != named.group(2).lower()
    ):
        problems.append(
            "the depth name does not match its letter (Learning Roadmap §1)"
        )
    for key, number in (("Stage", product.stage), ("Block", product.block_number)):
        recorded = re.search(rf"{key} (\d+(?:\.\d+)?)", values.get(key, ""))
        current = re.search(
            rf"{key} (\d+(?:\.\d+)?)", f"{key} {number}" if key == "Block" else number
        )
        if recorded and current and recorded.group(1) != current.group(1):
            problems.append(
                f"checkpoint records {key} {recorded.group(1)} but Project Status records "
                f"{key} {current.group(1)} (stale checkpoint?)"
            )
    if topic and depth:
        for entry in entries:
            if (
                entry.fields.get("Status", "active") == "active"
                and "learning" in entry.fields["Affects"].lower()
            ):
                issue = match_learning_entry(entry, topic, depth, names)
                if issue:
                    problems.append(f"{entry.id} (attributed) {issue}")
    if problems:
        out.unknown.append("Learning conflict")
        out.lines.append(
            f"- **Learning conflict:** {'; '.join(problems)}; the canonical checkpoint is "
            "not overridden; NEEDS CONFIRMATION"
        )


def product_identity(out: Handoff, text: str | None) -> None:
    """Name from the Project Brief title, purpose from the first sentence of its overview."""
    source = src(BRIEF, "§1 overview")
    title = next(
        (m for line in (text or "").splitlines() if (m := re.match(r"# (.+)", line))),
        None,
    )
    name = re.split(r" — ", title.group(1))[0].strip() if title else None
    first_h2 = re.search(r"^## .+$", text or "", re.MULTILINE)
    body = section(text or "", first_h2.group(0)) if first_h2 else None
    paragraphs = [p for p in re.split(r"\n\s*\n", (body or "").strip()) if p.strip()]
    sentence = (
        re.split(r"(?<=\.) ", re.sub(r"\s+", " ", paragraphs[0]).strip())[0]
        if paragraphs
        else None
    )
    purpose = None
    if sentence and name:
        purpose = re.sub(rf"^{re.escape(name)} (?:is|are) ", "", sentence).rstrip(".")
    if not name:
        out.fact("Product", None, source, f"no title found in {BRIEF}")
    elif not purpose:
        out.unknown.append("Product purpose")
        out.lines.append(
            f"- **Product:** {sanitize(name, 80)} — purpose UNKNOWN (no overview sentence in "
            f"{BRIEF}); NEEDS CONFIRMATION"
        )
    else:
        out.fact("Product", f"{name} — {purpose}", source, limit=240)


def workflow_facts(
    out: Handoff, workflow: str, report: str | None, *, architect: bool = False
) -> None:
    roles = section(workflow, "## 1. Roles")
    execution = section(workflow, "## 4. Execution")
    pending = section(workflow, "## 5. Pending")
    if execution is None or pending is None:
        raise RecoveryError(INVALID, f"{WORKFLOW}: sections 4 or 5 not found")

    def bullet(label: str) -> str | None:
        found = re.search(
            rf"^- \*\*{re.escape(label)}\.?\*\* (.+)$", execution, re.MULTILINE
        )
        return found.group(1) if found else None

    out.heading("Workflow rules" if architect else "How to work")
    rows = table(roles or "")
    people = [
        f"{k}: {sanitize(v, 90)}"
        for k, v in rows.items()
        if k in ("Owner", "Architect", "Claude Code")
    ]
    out.fact("Roles", " · ".join(people), src(WORKFLOW, "§1"), limit=420)
    line = re.search(r"^Tools handle .+$", roles or "", re.MULTILINE)
    kept = [
        s
        for n, s in enumerate(re.split(r"(?<=\.) ", line.group(0)) if line else [])
        if n == 0 or s.startswith("AI review is advisory")
    ]
    principle = " ".join(kept)
    out.fact(
        "Deterministic checks first",
        principle or None,
        src(WORKFLOW, "§1"),
        limit=300,
    )
    for label, limit in (
        ("Scope", 200),
        ("Blocking conditions", 420),
        ("In-scope failures", 320),
        ("Git", 160),
        ("Track B", 300),
    ):
        text = bullet(label)
        if label == "Track B" and text:
            text = re.split(r"(?<=\.) ", text)[0]
        out.fact(label, text, src(WORKFLOW, "§4"), limit=limit)
    out.fact(
        "Approvals",
        "never infer approval from code, tests, task IDs or commits",
        src(WORKFLOW, "§1, §3"),
    )
    budget = re.search(r"^Budget: (.+?\.)", report or "", re.MULTILINE)
    out.fact(
        "Task and report templates",
        "docs/templates/TASK.md and REPORT.md"
        + (f"; report budget: {budget.group(1)}" if budget else ""),
        src(REPORT),
    )
    if not architect:  # the Architect target lists every tool with usage instead
        commands = []
        if plain("scripts/validate.py"):
            commands.append(
                "`python3 -B scripts/validate.py <profile>` runs checks (`--plan` runs nothing, `--list`)"
            )
        if plain("scripts/check-scope.py"):
            commands.append(
                "`python3 -B scripts/check-scope.py snapshot <task> --allow <path>` before the first edit, "
                "then `verify` and `export <task>` before reporting"
            )
        if plain("scripts/check-docs.py"):
            commands.append("`python3 -B scripts/check-docs.py` after Markdown changes")
        out.items("Verification commands", commands, "scripts/")
    text = re.sub(r"^Not implemented; do not claim them:\s*", "", pending.strip())
    while (shorter := re.sub(r"\s*\([^()]*\)", "", text)) != text:
        text = shorter  # qualifiers stay in the cited section
    out.fact(
        "Not implemented (do not claim; qualifiers in the source)",
        text,
        src(WORKFLOW, "§5"),
        limit=900,
    )


# --- Architect target: extraction helpers -------------------------------------------------


def first_sentences(text: str | None, count: int) -> str | None:
    return " ".join(re.split(r"(?<=\.) ", text.strip())[:count]) if text else None


def labelled(body: str | None, label: str, indent: str = "") -> str | None:
    """Text of the bullet `- **label.** ...` at exactly `indent`."""
    found = re.search(
        rf"^{indent}- \*\*{re.escape(label)}[.:]?\*\*\s*(.+)$",
        body or "",
        re.MULTILINE,
    )
    return found.group(1).strip() if found else None


def bullet_block(body: str | None, label: str) -> str | None:
    """A top-level bullet with its indented lines, up to the next top-level bullet."""
    block: list[str] = []
    for line in (body or "").splitlines():
        if not block:
            if re.match(rf"- \*\*{re.escape(label)}[.:]?\*\*", line):
                block.append(line)
        elif re.match(r"(- |#)", line):
            break
        else:
            block.append(line)
    return "\n".join(block) if block else None


def bold_leads(items: list[str], *, every: bool = False) -> list[str]:
    leads = []
    for item in items:
        found = (
            re.findall(r"\*\*(.+?)\*\*", item)
            if every
            else re.findall(r"^\*\*(.+?)\*\*", item)
        )
        leads += [lead.rstrip(".:") for lead in found]
    return leads


def depth_definitions(text: str | None) -> list[str]:
    """`B Awareness: ...` lines from the depth convention table, if present."""
    heading = next(
        (
            line.strip()
            for line in (text or "").splitlines()
            if re.fullmatch(r"## (?:\d+\. )?Depth convention", line.strip())
        ),
        None,
    )
    rows = []
    for line in (section(text or "", heading) or "").splitlines() if heading else []:
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        letter = re.fullmatch(r"\*\*([BPD])\*\*", cells[0]) if len(cells) > 2 else None
        if letter:
            rows.append(f"{letter.group(1)} {cells[1]}: {cells[2]}")
    return rows


def tool_summary(rel: str) -> tuple[str | None, list[str]]:
    """First docstring line and usage lines of a tool script (parsed, never executed)."""
    try:
        doc = ast.get_docstring(ast.parse(read(rel) or "")) or ""
    except SyntaxError:
        return None, []
    lines = doc.splitlines()
    usage: list[str] = []
    index = 0
    while index < len(lines):
        raw = lines[index]
        index += 1
        if raw.startswith("    python3 "):
            command = re.split(r"\s{2,}", raw.strip())[0]
            while command.endswith("\\") and index < len(lines):
                command = command[:-1].rstrip() + " " + lines[index].strip()
                index += 1
            usage.append(re.split(r"\s{2,}", command)[0])
    return (lines[0].strip() if lines else None), usage


def tool_line(rel: str) -> tuple[str, str | None]:
    summary, usage = tool_summary(rel)
    if not summary or not usage:
        return rel, None
    prefix = usage[0].split(" ")[:3]
    commands = [f"`{usage[0]}`"] + [
        "`"
        + (u[len(" ".join(prefix)) :].strip() if u.startswith(" ".join(prefix)) else u)
        + "`"
        for u in usage[1:3]
    ]
    return rel, f"{summary} — {' | '.join(commands)}"


_TEMPLATE_HEADER = "# <ID> — <title>"
_TEMPLATE_MODEL = "Model: <simple | standard | complex>"


def template_check(
    template: str | None, parser_available: bool
) -> tuple[str | None, str | None]:
    """(problem, description): why the task template cannot be trusted, or what it defines.

    The template keeps placeholders in its header and model line. They are replaced by
    valid sample values and the result is checked by create-task.py's own parser (six
    sections in order, non-empty, header, `Model:` line, end marker, code fences), so the
    task-format rules live in one place.
    """
    if template is None:
        return f"{TASK_TEMPLATE} is missing or unreadable", None
    lines = template.splitlines()
    if not lines or lines[0] != _TEMPLATE_HEADER:
        return f"line 1 of the template must be `{_TEMPLATE_HEADER}`", None
    if lines.count(_TEMPLATE_MODEL) != 1:
        return f"the template needs exactly one `{_TEMPLATE_MODEL}` line", None
    if not parser_available:
        return (
            "scripts/create-task.py is unavailable, so the template cannot be validated",
            None,
        )
    spec = importlib.util.spec_from_file_location(
        "create_task_for_template", ROOT / "scripts" / "create-task.py"
    )
    if spec is None or spec.loader is None:
        return (
            "scripts/create-task.py cannot be loaded, so the template cannot be validated",
            None,
        )
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
        sample = template.replace(_TEMPLATE_HEADER, "# TEMPLATE-CHECK — Template", 1)
        sample = sample.replace(_TEMPLATE_MODEL, "Model: standard", 1)
        module.parse(sample.encode())
        sections = " → ".join(module.SECTIONS)  # validated: exactly these, in order
        end = module.END
    except getattr(module, "Stop", Exception) as problem:
        return f"the template is not a complete task format: {problem}", None
    except (OSError, SyntaxError, AttributeError, ImportError, TypeError, ValueError):
        # a broken parser is reported, never trusted
        return "scripts/create-task.py failed while validating the template", None
    return None, (
        f"line 1 `{_TEMPLATE_HEADER}`; `{_TEMPLATE_MODEL}`; sections in order: "
        f"{sections}; last line `{end}`"
    )


def without_qualifiers(text: str | None) -> str | None:
    """Text without parenthetical asides; they stay in the cited section."""
    while text and (shorter := re.sub(r"\s*\([^()]*\)", "", text)) != text:
        text = shorter
    return text


def context_reuse(out: Handoff, workflow: str) -> None:
    """Context reuse rules, extracted from workflow §2 (never written in this script)."""
    out.heading("Context reuse (Workflow §2)")
    context = section(workflow, "## 2. Context") or ""
    for label, count, name in (
        ("Reuse", 3, "Reuse"),
        ("Deltas", 2, "Deltas"),
        ("Context loss", 2, "Context loss and hashes"),
        ("Validation reuse", 1, "Validation reuse"),
    ):
        out.fact(
            name,
            without_qualifiers(first_sentences(labelled(context, label), count)),
            "",
            f"no `{label}` bullet in the workflow's context section",
            limit=500,
        )
    block = bullet_block(context, "Freshness")
    parts = (
        [labelled(context, "Freshness") or ""]
        + [
            first_sentences(line.strip()[2:], 1) or ""
            for line in (block or "").splitlines()
            if line.startswith("  - ")
        ]
        if block
        else []
    )
    out.fact(
        "Freshness checks",
        without_qualifiers(" ".join(p for p in parts if p)) or None,
        "",
        "no `Freshness` bullet in the workflow's context section",
        limit=900,
    )
    cli = next(
        (line for line in context.splitlines() if "compares bytes only" in line), None
    )
    out.fact(
        "Hashes versus available context",
        first_sentences(cli.strip()[2:], 2) if cli else None,
        "",
        "no statement of what the freshness CLI can and cannot know",
        limit=400,
    )


def architect_stable(out: Handoff, texts: dict[str, str | None], workflow: str) -> None:
    """Stable context: extracted from canonical documents and tool docstrings only."""
    out.heading("Architecture and principles")
    arch = texts[ARCHITECTURE]
    drivers = bold_leads(
        list_items(section(arch or "", "### 1.1 Architectural drivers") or "")
    )
    out.fact(
        "Architecture drivers",
        "; ".join(drivers) or None,
        src(ARCHITECTURE, "§1.1"),
        f"no drivers found in {ARCHITECTURE}",
        limit=500,
    )
    constraints = bold_leads(
        list_items(
            section(arch or "", "### 1.4 Approved architectural constraints") or ""
        ),
        every=True,
    )
    out.fact(
        "Approved architectural constraints (key terms; text in the source)",
        "; ".join(constraints) or None,
        src(ARCHITECTURE, "§1.4"),
        f"no constraints found in {ARCHITECTURE}",
        limit=700,
    )
    principles = bold_leads(
        list_items(
            section(texts[STANDARDS] or "", "## 1. General engineering principles")
            or ""
        )
    )
    out.fact(
        "Engineering principles (names; text in the source)",
        "; ".join(principles) or None,
        src(STANDARDS, "§1"),
        f"no principles found in {STANDARDS}",
        limit=500,
    )
    out.heading("Roles and collaboration")
    rules = list_items(section(workflow, "### Collaboration rules") or "")
    out.fact(
        "Collaboration rules",
        " ".join(rules) or None,
        src(WORKFLOW, "§1"),
        "no collaboration rules in the workflow",
        limit=700,
    )
    out.heading("Learning methodology")
    learning = texts[LEARNING]
    out.fact(
        "Depth levels",
        "; ".join(depth_definitions(learning)) or None,
        src(LEARNING, "§1"),
        f"no depth convention table in {LEARNING}",
        limit=500,
    )
    strategy = section(learning or "", "## 5. Learning strategy and pace")
    method = [
        f"{label}: {first_sentences(labelled(strategy, label), 1)}"
        for label in ("Priority", "Explanations", "Checkpoints")
        if labelled(strategy, label)
    ]
    out.fact(
        "Learning method",
        " ".join(method) or None,
        src(LEARNING, "§5"),
        f"no learning strategy bullets in {LEARNING}",
        limit=900,
    )
    execution = section(workflow, "## 4. Execution") or ""
    out.heading("Task protocol and model routing (Workflow §4; task template)")
    template = texts[TASK_TEMPLATE]
    problem, described = template_check(
        template, "scripts/create-task.py" in visible_tools()
    )
    out.fact(
        "Task format",
        described,
        src(TASK_TEMPLATE),
        f"template invalid: {problem}",
        limit=600,
    )
    routing = bullet_block(execution, "Model routing (opt-in, manual)")
    out.fact(
        "Model selection",
        first_sentences(labelled(execution, "Model routing (opt-in, manual)"), 1),
        "",
        "no model routing bullet in the workflow",
        limit=600,
    )
    for label in ("Haiku", "Sonnet", "Opus", "Fable"):
        out.fact(
            f"Route {label}",
            labelled(routing, label, "  "),
            "",
            f"no {label} route in the workflow",
            limit=400,
        )
    for label, count, name in (
        ("Entering a task", 2, "Task entry"),
        ("Long pasted text", 2, "Long-paste limitation"),
        ("Task delivery (opt-in)", 1, "Task delivery"),
        ("No automatic routing", 1, "No automatic routing"),
        ("Limits", 1, "Routing limits"),
    ):
        out.fact(
            name,
            first_sentences(labelled(routing, label, "  "), count),
            "",
            f"no `{label}` bullet in the workflow",
            limit=600,
        )
    context_reuse(out, workflow)
    out.heading("Validation, review and commit (Workflow §4)")
    for label, count, name in (
        ("Validation", 2, "Validation"),
        ("Scope check (opt-in)", 2, "Scope check"),
        ("Diff review", 1, "Diff review"),
        ("Reviewed commit (opt-in)", 4, "Reviewed commit"),
    ):
        out.fact(
            name,
            first_sentences(labelled(execution, label), count),
            "",
            f"no `{label}` bullet in the workflow",
            limit=700,
        )
    out.heading(
        "Automation tools (implemented; opt-in, agents are not forced to use them)"
    )
    shown = set(visible_tools())
    for rel in APPROVED_TOOLS:
        name = rel.removeprefix("scripts/")
        if rel not in shown:
            out.fact(
                name,
                None,
                "scripts/",
                f"required tool {rel} is missing, unreadable or ignored by Git",
            )
            continue
        out.fact(
            name,
            tool_line(rel)[1],
            "docstring",
            f"no summary and usage in {rel}",
            limit=600,
        )


_STATE_LABELS = (
    ("pending", "pending canonical reconciliation"),
    ("not recorded", "attributed only"),
)


def state_label(entry: Entry) -> str:
    for prefix, label in _STATE_LABELS:
        if entry.state.startswith(prefix):
            return label
    return entry.state


FULL = 1000  # a delta field is at most 400 characters, so a decision is never cut here


def annotation(out: Handoff, entry: Entry) -> str:
    f = entry.fields
    source = re.sub(
        r"\s*\(supplied by [^)]*\)", "", out.text(f["Source"], FULL, entry.id)
    )
    return f"{source}, {f['Date']}; {state_label(entry)}"


def delta_section(out: Handoff, entries: list[Entry], product: Product) -> None:
    out.heading("Effective checkpoint")
    if not entries:
        out.lines.append(f"- **Later decisions:** none supplied ({DELTA} absent)")
        out.lines.append(
            f"- **Next permitted action:** {out.text(product.next_action or 'UNKNOWN — ask the Owner', FULL, 'Next permitted action')}"
            " _(repository)_"
        )
        return
    active = [e for e in entries if e.fields.get("Status", "active") == "active"]
    retired = [e.id for e in entries if e not in active]
    nexts = [
        e
        for e in active
        if re.search(r"next (permitted )?action", e.fields["Affects"], re.IGNORECASE)
    ]
    chosen = nexts[0] if len(nexts) == 1 and effective(nexts[0]) else None
    out.lines.append(
        f"- **Later decisions** _({DELTA}; attributed, not repository evidence)_:"
    )
    previous = ""
    for entry in active:
        if entry is chosen:
            continue  # shown once, as the next permitted action
        f = entry.fields
        note = " (grants no permission)" if _GRANTS.search(f["Decision"]) else ""
        tag = annotation(out, entry)
        out.lines.append(
            f"  - **{entry.id}** {out.text(f['Affects'], FULL, entry.id)} — "
            f"{out.text(f['Decision'], FULL, entry.id)}{note} "
            f"_({'same source, date and state as above' if tag == previous else tag})_"
        )
        previous = tag
        if not effective(entry):
            out.unknown.append(f"delta {entry.id}")
    if retired:
        out.lines.append(
            f"  - Superseded, omitted here and kept unchanged in the delta file: {', '.join(retired)}"
        )
    if chosen is not None:
        note = (
            " (grants no permission)"
            if _GRANTS.search(chosen.fields["Decision"])
            else ""
        )
        action = (
            f"{out.text(chosen.fields['Decision'], FULL, chosen.id)}{note} "
            f"_({chosen.id}: {annotation(out, chosen)})_"
        )
    elif nexts:
        action = "NEEDS CONFIRMATION — the delta's next-action entry is not consistent; ask the Owner"
    else:
        action = f"{out.text(product.next_action or 'UNKNOWN — ask the Owner', FULL, 'Next permitted action')} _(repository; no delta entry)_"
    out.lines.append(f"- **Next permitted action:** {action}")
    out.lines.append(
        "- Delta entries never grant Git, execution or security permissions (only the current "
        "task does). Reconcile each (trigger in the delta file) at the next approved checkpoint; "
        "delete only with Owner approval."
    )


def coverage_of(parts: Sequence[Handoff]) -> str:
    unknown = [x for part in parts for x in part.unknown]
    partial = [x for part in parts for x in part.partial]
    cut = [x for part in parts for x in part.cut]
    if not (unknown or partial or cut):
        return "complete"
    return "PARTIAL — " + "; ".join(
        x
        for x in (
            f"UNKNOWN: {', '.join(unknown)}" if unknown else "",
            f"lists cut: {', '.join(partial)}" if partial else "",
            f"text cut: {', '.join(dict.fromkeys(cut))}" if cut else "",
        )
        if x
    )


def build(target: str = "claude") -> tuple[str, str]:
    architect = target == "architect"
    before = fingerprint(target)
    sources = (*SOURCES, *(ARCHITECT_SOURCES if architect else ()))
    texts = {rel: read(rel) for rel in sources}
    missing = [rel for rel in REQUIRED if texts[rel] is None]
    if missing:
        raise RecoveryError(
            INVALID, f"required source missing or unreadable: {', '.join(missing)}"
        )
    entries = read_delta()
    assess(entries, texts)
    level = 3 if architect else 2
    body, identity, git_part, rules, top, stable = (
        Handoff(level=level) for _ in range(6)
    )
    product = product_facts(body, texts[STATUS] or "", texts[INDEX], compact=architect)
    learning_facts(
        body,
        read_learning(texts[LEARNING]),
        product,
        entries,
        depth_names(texts[LEARNING]),
    )
    product_identity(identity, texts[BRIEF])
    git_facts(git_part, sources, recent=5 if architect else 0)
    workflow_facts(rules, texts[WORKFLOW] or "", texts[REPORT], architect=architect)
    delta_section(top, entries, product)
    if architect:
        architect_stable(stable, texts, texts[WORKFLOW] or "")
    coverage = coverage_of([identity, top, git_part, body, rules, stable])
    legend = ", ".join(
        f"{short}={path}"
        for path, short in _SHORT.items()
        if architect or path in SOURCES
    )
    check = f"python3 -B scripts/session-recovery.py --check {before[:16]}" + (
        " --target architect" if architect else ""
    )
    if not architect:
        lines = [
            "# Session recovery handoff",
            "",
            (
                "Snapshot of repository evidence and the optional local delta, not proof of the current "
                f"state. In a checkout run `{check}` "
                "first; regenerate if STALE (CURRENT = inputs unchanged, not completeness or approval). "
                f"Sources: {legend}."
            ),
            "",
            f"- **Input fingerprint:** `{before[:16]}`",
            f"- **Coverage:** {coverage}",
            *identity.lines,
            *top.lines,
            *body.lines,
            *git_part.lines,
            *rules.lines,
            "",
            "## Recovery",
            "",
            (
                f"Read this handoff, then only the cited sections; follow {src(WORKFLOW)} for every "
                "task; ask the Owner about every UNKNOWN or NEEDS CONFIRMATION item before acting."
            ),
        ]
    else:
        lines = [
            "# Session recovery handoff — Architect (portable)",
            "",
            (
                "Portable snapshot for an independent ChatGPT session without repository access: "
                "stable context first, then dynamic context. It is not proof of the current state: in a "
                f"checkout run `{check}` first and regenerate if STALE (CURRENT = inputs unchanged, not "
                f"completeness or approval). Sources: {legend}."
            ),
            "",
            f"- **Input fingerprint:** `{before[:16]}` (target architect)",
            f"- **Coverage:** {coverage}",
            "",
            "## Stable context",
            *identity.lines,
            *stable.lines,
            *rules.lines,
            "",
            "## Dynamic context",
            *top.lines,
            *body.lines,
            *git_part.lines,
            "",
            "## Recovery",
            "",
            (
                f"Read this handoff, then only the cited sections; follow {src(WORKFLOW)} for every "
                "task; ask the Owner about every UNKNOWN or NEEDS CONFIRMATION item before acting."
            ),
        ]
    after = fingerprint(target)
    if after != before:
        raise RecoveryError(
            CHANGED, "inputs changed during generation; nothing published"
        )
    return "\n".join(lines) + "\n", before


# --- output ----------------------------------------------------------------------


def publish(rel: str, text: str) -> None:
    if not _OUTPUT.fullmatch(rel):
        raise RecoveryError(INVALID, "output must be .local/SESSION_RECOVERY[-NAME].md")
    local = ROOT / ".local"
    if local.is_symlink() or not local.is_dir():
        raise RecoveryError(INVALID, "unsafe output directory")
    target = ROOT / rel
    if target.exists() or target.is_symlink():
        raise RecoveryError(INVALID, f"refusing to overwrite {rel}")
    if (
        subprocess.run(
            [*_GIT, "check-ignore", "-q", "--", rel], cwd=ROOT, check=False
        ).returncode
        != 0
    ):
        raise RecoveryError(INVALID, f"output is not ignored by Git: {rel}")
    temp = local / f".{target.name}.{secrets.token_hex(8)}.tmp"
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.link(temp, target)
    except FileExistsError:
        raise RecoveryError(INVALID, f"refusing to overwrite {rel}") from None
    finally:
        temp.unlink(missing_ok=True)


def size_report(text: str, target: str = "claude") -> tuple[str, str | None]:
    """Whitespace-separated word count (not tokens) and an over-budget warning, if any."""
    words = len(text.split())
    budget = SOFT_BUDGETS[target]
    note = f"{words} words (whitespace-separated, not tokens)"
    warning = (
        f"WARNING: {words} words exceeds the {target} soft budget of {budget}; "
        "critical information is never dropped to fit"
        if words > budget
        else None
    )
    return note, warning


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(prog="session-recovery.py")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--output", metavar="PATH")
    group.add_argument("--check", metavar="FINGERPRINT")
    parser.add_argument("--target", choices=TARGETS, default="claude")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exit_:
        return OK if exit_.code == 0 else INVALID
    try:
        if args.check:
            if not re.fullmatch(r"[0-9a-f]{16}", args.check):
                raise RecoveryError(INVALID, "fingerprint must be 16 hex characters")
            read_delta()  # an unsafe or malformed delta is an error, never CURRENT
            current = fingerprint(args.target)[:16]
            print(
                "CURRENT (inputs unchanged)"
                if args.check == current
                else f"STALE (current {current} for target {args.target})"
            )
            return OK if args.check == current else STALE
        text, _ = build(args.target)
        note, warning = size_report(text, args.target)
        if args.output:
            publish(args.output, text)
            print(f"WROTE {args.output} ({note})")
            if warning:
                print(warning)
        else:
            sys.stdout.write(text)
            print(note, file=sys.stderr)
            if warning:
                print(warning, file=sys.stderr)
        return OK
    except RecoveryError as error:
        print(f"error: {error}", file=sys.stderr)
        return error.code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
