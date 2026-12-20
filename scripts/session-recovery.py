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
import hashlib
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
SOURCES = (STATUS, WORKFLOW, "docs/IMPLEMENTATION_ROADMAP.md", INDEX, REPORT)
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
    return text[:limit].rstrip() + " … [truncated; read the source]"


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


def fingerprint() -> str:
    """Digest of every input: Git state, upstream, untracked files, sources and the delta."""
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
    for rel in SOURCES:
        content = read(rel)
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
    partial: list[str] = field(default_factory=list)

    def heading(self, title: str) -> None:
        self.lines += ["", f"## {title}", ""]

    def fact(
        self,
        label: str,
        value: str | None,
        source: str,
        why: str = "",
        limit: int = LIMIT,
    ) -> None:
        if value:
            self.lines.append(f"- **{label}:** {sanitize(value, limit)} _({source})_")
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
        self.lines += [f"  - {sanitize(v, 300)}" for v in shown]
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
    parts = path.split("/")
    return (
        "/".join(parts[:2])
        if len(parts) > 2
        else parts[0]
        if len(parts) > 1
        else "(root)"
    )


def git_facts(out: Handoff) -> list[str]:
    head = git("rev-parse", "HEAD").decode().strip()
    branch = git("symbolic-ref", "-q", "--short", "HEAD", ok=(0, 1)).decode().strip()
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
    out.heading("Git (local working tree)")
    out.fact("Branch", branch or "DETACHED", "git")
    out.fact("HEAD", head, "git")
    if name and revision != "unavailable":
        behind, ahead = (
            git("rev-list", "--left-right", "--count", "@{u}...HEAD").decode().split()
        )
        out.fact(
            "Upstream",
            f"{name} at {revision[:12]}: behind {behind}, ahead {ahead} "
            "(local tracking ref, not a live remote check)",
            "git",
        )
    else:
        out.fact(
            "Upstream", None, "git", "no upstream configured or not resolvable locally"
        )
    out.fact(
        "Changes",
        f"staged {staged}, unstaged {unstaged}, untracked {untracked}",
        "git status",
    )
    if paths:
        groups = Counter(area(p) for p in paths)
        out.fact(
            "Changed paths by area",
            ", ".join(f"{g} {n}" for g, n in sorted(groups.items())),
            "git status",
            limit=600,
        )
    dirty = [s for s in SOURCES if s in paths]
    out.lines.append(
        f"- **Dirty canonical inputs:** {', '.join(dirty) if dirty else 'none'} "
        "_(uncommitted text is working-tree content, not a recorded checkpoint)_"
    )
    return dirty


@dataclass
class Product:
    block: str = ""
    block_number: str = ""
    approved: str | None = None
    next_action: str | None = None


def product_facts(out: Handoff, status: str, index: str | None) -> Product:
    checkpoint = section(status, "## Current checkpoint")
    if checkpoint is None:
        raise RecoveryError(
            INVALID, f"{STATUS}: section 'Current checkpoint' not found"
        )
    fields = table(checkpoint)
    if not fields:
        raise RecoveryError(INVALID, f"{STATUS}: checkpoint table not parseable")
    source = f"{STATUS} § Current checkpoint"
    result = Product(block=fields.get("Current block", ""))
    out.heading("Product and development (repository evidence)")
    out.fact("Current stage", fields.get("Current stage", "").split(" (")[0], source)
    out.fact("Current block", result.block.split(". ")[0], source)
    out.fact(
        "Last completed block",
        fields.get("Last completed block", "").split(" (")[0],
        source,
    )
    out.fact("Blockers (checkpoint)", fields.get("Blockers"), source, limit=400)
    match = re.match(r"Block (\d+(?:\.\d+)?) — ", result.block)
    result.block_number = match.group(1) if match else ""
    heading = next(
        (
            l
            for l in status.splitlines()
            if match and l.startswith(f"### Block {match.group(1)} — ")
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
    block_source = f"{STATUS} § Block {result.block_number or '?'} task headings"
    if tasks:
        out.lines.append(f"- **Current block tasks** _({block_source})_:")
        for task_id, title, tokens in tasks:
            out.lines.append(
                f"  - Task {task_id} — {sanitize(title, 80)}: {sanitize('; '.join(tokens), 80)}"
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
    out.fact(
        "Next recorded action",
        result.next_action,
        f"{STATUS} § Next implementation action",
    )
    if len(sentences) > 1:
        out.fact(
            "Condition on further work",
            " ".join(sentences[1:]),
            f"{STATUS} § Next implementation action",
            limit=400,
        )
    out.items(
        "Recorded blockers",
        statements(section(status, "### Blockers")) or [],
        f"{STATUS} § Blockers",
    )
    out.items(
        "Open questions",
        statements(section(status, "### Open questions for review")) or [],
        f"{STATUS} § Open questions for review",
    )
    learning = re.search(
        r"^\*\*Learning[^*]*\*\*\s*(.+)$", block_body or "", re.MULTILINE
    )
    out.fact(
        "Learning topic and depth",
        learning.group(1) if learning else None,
        block_source,
        "no learning record in the current block section",
    )
    decisions = []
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
            record = re.search(r"\(([^)#]+\.md)", cells[3])
            decisions.append(
                (cells[0], sanitize(cells[1], 90), record.group(1) if record else "")
            )
    shown = [
        f"{i} {title}" + (f" → {rec}" if rec else "") for i, title, rec in decisions[:6]
    ]
    if len(decisions) > 6:
        shown.append(
            "also: "
            + ", ".join(i for i, _, _ in decisions[6:])
            + " (titles in the index)"
        )
    out.items("Decisions of the current block", shown, f"{INDEX} (Block column)")
    return result


def workflow_facts(out: Handoff, workflow: str, report: str | None) -> None:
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

    out.heading("How to work (canonical text stays in its source)")
    rows = table(roles or "")
    out.fact(
        "Roles",
        "; ".join(f"{k}: {v}" for k, v in rows.items() if k != "Role"),
        f"{WORKFLOW} §1",
        limit=700,
    )
    principle = re.search(r"^Tools handle .+$", roles or "", re.MULTILINE)
    out.fact(
        "Deterministic checks first",
        principle.group(0) if principle else None,
        f"{WORKFLOW} §1",
        limit=300,
    )
    for label in (
        "Scope",
        "Blocking conditions",
        "In-scope failures",
        "Git",
        "Track B",
    ):
        out.fact(label, bullet(label), f"{WORKFLOW} §4", limit=500)
    out.fact(
        "Approvals",
        "the Owner approves scope, exceptions, commits and pushes; never infer approval "
        "from code, tests, task IDs or commits",
        f"{WORKFLOW} §1, §3",
    )
    budget = re.search(r"^Budget: (.+?\.)", report or "", re.MULTILINE)
    out.fact(
        "Task and report templates",
        "docs/templates/TASK.md, docs/templates/REPORT.md"
        + (f"; report budget: {budget.group(1)}" if budget else ""),
        REPORT,
    )
    commands = []
    if plain("scripts/validate.py"):
        commands += [
            "`python3 -B scripts/validate.py --plan <profile>` shows checks and runs nothing",
            "`python3 -B scripts/validate.py <profile>` runs them (`--list` for profiles)",
        ]
    if plain("scripts/check-scope.py"):
        commands.append(
            "`python3 -B scripts/check-scope.py snapshot <task> --allow <path>` before the first edit; "
            "`verify <task>`, then `export <task>` before reporting; a snapshot belongs to its own "
            "task and is never reused for another"
        )
    if plain("scripts/check-docs.py"):
        commands.append("`python3 -B scripts/check-docs.py` after Markdown changes")
    out.items("Verification commands", commands, "scripts/")
    out.fact(
        "Not implemented (do not claim)", pending.strip(), f"{WORKFLOW} §5", limit=900
    )


def delta_section(out: Handoff, entries: list[Entry], product: Product) -> None:
    out.heading("Effective checkpoint")
    out.lines.append(
        f"- **Repository records:** {sanitize(product.block.split('. ')[0], 120) or 'UNKNOWN'}; last approved "
        f"task {product.approved or 'UNKNOWN'}; next action: {sanitize(product.next_action or 'UNKNOWN', 160)} "
        f"_({STATUS})_"
    )
    if not entries:
        out.lines.append(f"- **Later decisions:** none supplied ({DELTA} absent)")
        out.lines.append(
            f"- **Next permitted action:** {sanitize(product.next_action or 'UNKNOWN — ask the Owner', 200)}"
            " _(repository)_"
        )
        return
    out.lines.append(
        f"- **Later decisions** _({DELTA}; attributed, not repository evidence)_:"
    )
    for entry in entries:
        f = entry.fields
        note = (
            " (grants no Git, execution or security permission)"
            if _GRANTS.search(f["Decision"])
            else ""
        )
        out.lines.append(
            f"  - **{entry.id}** {sanitize(f['Affects'], 80)} — {sanitize(f['Decision'], 400)}{note} "
            f"_({sanitize(f['Source'], 60)}, {f['Date']}; {entry.state}; reconcile: {sanitize(f['Reconcile when'], 120)})_"
        )
        if not effective(entry) and not entry.state.startswith("superseded"):
            out.unknown.append(f"delta {entry.id}")
    nexts = [
        e
        for e in entries
        if re.search(r"next (permitted )?action", e.fields["Affects"], re.IGNORECASE)
        and e.fields.get("Status", "active") == "active"
    ]
    if nexts and all(effective(e) for e in nexts) and len(nexts) == 1:
        e = nexts[0]
        action = f"{sanitize(e.fields['Decision'], 300)} _({e.id}, {sanitize(e.fields['Source'], 60)}, {e.fields['Date']})_"
    elif nexts:
        action = "NEEDS CONFIRMATION — the delta's next-action entry is not consistent; ask the Owner"
    else:
        action = f"{sanitize(product.next_action or 'UNKNOWN — ask the Owner', 200)} _(repository; no delta entry)_"
    out.lines.append(f"- **Next permitted action:** {action}")
    out.lines.append(
        "- Delta entries never grant Git, execution or security permissions; those come only "
        "from the current task. Reconcile each entry into the canonical documents at the next "
        "approved checkpoint and delete it only with Owner approval."
    )


def build() -> tuple[str, str]:
    before = fingerprint()
    texts = {rel: read(rel) for rel in SOURCES}
    missing = [rel for rel in REQUIRED if texts[rel] is None]
    if missing:
        raise RecoveryError(
            INVALID, f"required source missing or unreadable: {', '.join(missing)}"
        )
    entries = read_delta()
    assess(entries, texts)
    body = Handoff()
    product = product_facts(body, texts[STATUS] or "", texts[INDEX])
    git_part = Handoff()
    git_facts(git_part)
    rules = Handoff()
    workflow_facts(rules, texts[WORKFLOW] or "", texts[REPORT])
    top = Handoff()
    delta_section(top, entries, product)
    unknown = top.unknown + git_part.unknown + body.unknown + rules.unknown
    partial = body.partial + rules.partial
    if unknown or partial:
        coverage = "PARTIAL — " + "; ".join(
            x
            for x in (
                f"UNKNOWN: {', '.join(unknown)}" if unknown else "",
                f"lists cut: {', '.join(partial)}" if partial else "",
            )
            if x
        )
    else:
        coverage = "complete"
    lines = [
        "# Session recovery handoff",
        "",
        (
            "Generated from repository evidence and the optional local delta. It is **not proof of "
            "the current state**: in a checkout, run `python3 -B scripts/session-recovery.py --check "
            f"{before[:16]}` first and regenerate if STALE (CURRENT means unchanged inputs, not "
            "completeness or approval). Offline, treat it as a dated snapshot."
        ),
        "",
        f"- **Input fingerprint:** `{before[:16]}`",
        f"- **Coverage:** {coverage}",
        *top.lines,
        *body.lines,
        *git_part.lines,
        *rules.lines,
        "",
        "## Recovery",
        "",
        (
            "- **New session:** read this handoff; in a checkout run the --check command, then read "
            f"only the cited sections; follow {WORKFLOW} for every task; ask the Owner about every "
            "UNKNOWN or NEEDS CONFIRMATION item before acting on it."
        ),
    ]
    after = fingerprint()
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


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(prog="session-recovery.py")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--output", metavar="PATH")
    group.add_argument("--check", metavar="FINGERPRINT")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exit_:
        return OK if exit_.code == 0 else INVALID
    try:
        if args.check:
            if not re.fullmatch(r"[0-9a-f]{16}", args.check):
                raise RecoveryError(INVALID, "fingerprint must be 16 hex characters")
            read_delta()  # an unsafe or malformed delta is an error, never CURRENT
            current = fingerprint()[:16]
            print(
                "CURRENT (inputs unchanged)"
                if args.check == current
                else f"STALE (current {current})"
            )
            return OK if args.check == current else STALE
        text, _ = build()
        if args.output:
            publish(args.output, text)
            print(f"WROTE {args.output}")
        else:
            sys.stdout.write(text)
        return OK
    except RecoveryError as error:
        print(f"error: {error}", file=sys.stderr)
        return error.code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
