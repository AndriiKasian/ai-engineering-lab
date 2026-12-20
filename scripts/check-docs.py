"""Read-only documentation validator (docs/AI_ENGINEERING_WORKFLOW.md §2).

    python3 -B scripts/check-docs.py

Checks the Markdown files in README.md and docs/ that Git tracks or would
track (ignored files are skipped), using their current working-tree bytes:

- inline links and images to local files: the target exists inside the
  repository, with no symlink on the way and no escape from the root;
- anchors (#section), same-file and cross-file, against GitHub-style heading
  IDs (lowercase, punctuation removed, spaces to hyphens, -1/-2 for repeats)
  and explicit <a id|name="..."> anchors;
- docs/adr/DECISION_INDEX.md: every index table (header starting "| ID |" with
  an "Authoritative record" column) parses, each row has the header's cell
  count, decision IDs are unique, each authoritative record cell holds at least
  one local reference, and plain *.md paths in rows (outside links and code)
  exist relative to the repository root.

Fenced code, inline code and external URLs (any scheme:, or //host) are not
checked. Constructs the validator cannot verify are listed as UNVERIFIED with
their location: reference-style links, HTML href/src, root-absolute links,
anchors into non-Markdown files or directories, links into ignored files.
Not supported: setext headings, indented code blocks, raw HTML other than
<a id|name>. Symlinked or non-regular Markdown files are listed as UNVERIFIED;
tracked files deleted from the working tree are skipped. It never contacts
the network and never writes.

Exit status: 0 all verified, 1 broken references or index violations,
2 execution error (Git unavailable, nothing discovered, index missing or
unparseable), 3 nothing broken but UNVERIFIED items remain.
"""

import os
import re
import stat
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parent.parent
SCOPE = ("README.md", "docs")
INDEX = "docs/adr/DECISION_INDEX.md"
OK, BROKEN, ERROR, UNVERIFIED = 0, 1, 2, 3

_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_HEADING = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*?))?(?:[ \t]+#+)?[ \t]*$")
_CODE_SPAN = re.compile(r"(`+)(.+?)\1")
_LINK = re.compile(
    r"!?\[(?:[^\[\]]|\[[^\[\]]*\])*\]"
    r"\(\s*(?:<([^<>\n]*)>|([^()\s<>]*(?:\([^()\s]*\)[^()\s<>]*)*))"
    r"(?:\s+(?:\"[^\"]*\"|'[^']*'))?\s*\)"
)
_REFERENCE = re.compile(r"\[[^\[\]]+\]\[[^\[\]]*\]|^ {0,3}\[[^\[\]]+\]:\s")
_HTML_REF = re.compile(r"<[a-zA-Z][^>]*\s(?:href|src)\s*=", re.IGNORECASE)
_HTML_ID = re.compile(
    r"<a\s[^>]*\b(?:id|name)\s*=\s*[\"']([^\"']+)[\"']", re.IGNORECASE
)
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:|^//")
_PLAIN_MD = re.compile(r"(?<![\w/.-])((?:[\w.-]+/)*[\w.-]+\.md(?:#[\w-]+)?)(?![\w/#-])")
_ID_CELL = re.compile(r"DI-\S+")


class ExecutionError(Exception):
    pass


@dataclass
class Report:
    files: int = 0
    local: int = 0
    external: int = 0
    anchors: int = 0
    decisions: int = 0
    index_refs: int = 0
    broken: list[tuple[str, int, str, str]] = field(default_factory=list)
    unverified: list[tuple[str, int, str, str]] = field(default_factory=list)


# --- repository access (read-only, no symlinks) --------------------------------


def git_files() -> set[str]:
    """Tracked and nonignored untracked paths of the whole repository."""
    try:
        done = subprocess.run(
            [
                "git",
                "-C",
                str(ROOT),
                "ls-files",
                "-z",
                "-c",
                "-o",
                "--exclude-standard",
            ],
            capture_output=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError) as error:
        raise ExecutionError("git ls-files failed") from error
    return {p for p in os.fsdecode(done.stdout).split("\0") if p}


def plain_file(rel: str) -> bool:
    """True if ROOT/rel is a regular file reached without any symlink."""
    current = ROOT
    for part in PurePosixPath(rel).parts:
        current = current / part
        try:
            info = current.lstat()
        except OSError:
            return False
        if stat.S_ISLNK(info.st_mode):
            return False
    return stat.S_ISREG(info.st_mode)


def exists_plain(rel: str) -> bool:
    current = ROOT
    for part in PurePosixPath(rel).parts:
        current = current / part
        try:
            if stat.S_ISLNK(current.lstat().st_mode):
                return False
        except OSError:
            return False
    return True


def read_text(rel: str) -> list[str]:
    fd = os.open(ROOT / rel, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as handle:
        return handle.read().decode("utf-8").splitlines()


# --- Markdown -------------------------------------------------------------------


def outside_fences(lines: list[str]) -> list[tuple[int, str]]:
    """(line number, line) for lines outside fenced code blocks."""
    result: list[tuple[int, str]] = []
    fence: str | None = None
    for number, line in enumerate(lines, 1):
        match = _FENCE.match(line)
        closes = (
            fence is not None
            and match is not None
            and match.group(1)[0] == fence[0]
            and len(match.group(1)) >= len(fence)
            and not line.strip().lstrip(fence[0])
        )
        if closes:
            fence = None
        elif fence is None and match:
            fence = match.group(1)
        elif fence is None:
            result.append((number, line))
    return result


def prose_lines(lines: list[str]) -> list[tuple[int, str]]:
    """Lines outside fenced code, with inline code spans removed."""
    return [(n, _CODE_SPAN.sub("", line)) for n, line in outside_fences(lines)]


def slug(text: str) -> str:
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)  # links keep their text
    text = re.sub(r"<[^>]+>", "", text)  # inline HTML tags
    text = text.replace("`", "").strip().lower()
    text = re.sub(r"[^\w\- ]", "", text)
    return text.replace(" ", "-")


def anchors_of(lines: list[str]) -> set[str]:
    seen: Counter[str] = Counter()
    found: set[str] = set()
    for _, line in outside_fences(lines):
        heading = _HEADING.match(line)
        if heading:
            base = slug(heading.group(2) or "")
            found.add(base if not seen[base] else f"{base}-{seen[base]}")
            seen[base] += 1
        prose = _CODE_SPAN.sub("", line)  # code spans hold examples, not anchors
        found.update(m.group(1) for m in _HTML_ID.finditer(prose))
    return found


@dataclass
class Checker:
    known: set[str]
    report: Report = field(default_factory=Report)
    cache: dict[str, set[str]] = field(default_factory=dict)

    def anchors(self, rel: str) -> set[str]:
        if rel not in self.cache:
            self.cache[rel] = anchors_of(read_text(rel))
        return self.cache[rel]

    def broken(self, src: str, line: int, category: str, target: str) -> None:
        self.report.broken.append((src, line, category, target))

    def unverified(self, src: str, line: int, category: str, target: str) -> None:
        self.report.unverified.append((src, line, category, target))

    def resolve(self, src: str, line: int, raw: str, *, base: str) -> str | None:
        """Root-relative target path, or None after reporting a problem."""
        joined = os.path.normpath(os.path.join(base, unquote(raw)))
        if joined == ".":
            return ""
        if joined == ".." or joined.startswith(("../", "/")):
            self.broken(src, line, "outside repository", raw)
            return None
        if not exists_plain(joined):
            self.broken(src, line, "missing file", raw)
            return None
        return joined

    def check_link(
        self, src: str, line: int, target: str, *, base: str | None = None
    ) -> None:
        """Check one reference; base defaults to the source's directory."""
        if _SCHEME.match(target):
            self.report.external += 1
            return
        path, _, fragment = target.partition("#")
        if path.startswith("/"):
            self.unverified(src, line, "root-absolute link", target)
            return
        if base is None:
            self.report.local += 1
            base = str(PurePosixPath(src).parent)
        if path:
            rel = self.resolve(src, line, path, base=base)
            if rel is None:
                return
        else:
            rel = src
        if not fragment:
            return
        self.report.anchors += 1
        if not rel.endswith(".md") or not plain_file(rel):
            self.unverified(src, line, "anchor into non-Markdown target", target)
        elif rel not in self.known:
            self.unverified(src, line, "anchor into ignored file", target)
        elif unquote(fragment) not in self.anchors(rel):
            self.broken(src, line, "broken anchor", target)

    def check_file(self, src: str) -> None:
        self.report.files += 1
        for number, text in prose_lines(read_text(src)):
            for match in _LINK.finditer(text):
                self.check_link(src, number, match.group(1) or match.group(2) or "")
            remainder = _LINK.sub("", text)
            if _REFERENCE.search(remainder):
                self.unverified(src, number, "reference-style link", "")
            if _HTML_REF.search(remainder):
                self.unverified(src, number, "HTML link", "")

    def check_index(self) -> None:
        if INDEX not in self.known or not plain_file(INDEX):
            raise ExecutionError(f"{INDEX} not found")
        header: list[str] | None = None
        ids: dict[str, int] = {}
        for number, text in prose_lines(read_text(INDEX)):
            cells = [c.strip() for c in text.strip().strip("|").split("|")]
            if not text.lstrip().startswith("|"):
                header = None
                continue
            if cells and cells[0] == "ID":
                header = cells
                if "Authoritative record" not in header:
                    raise ExecutionError(f"{INDEX}:{number}: index header malformed")
                continue
            if header is None or not _ID_CELL.fullmatch(cells[0]):
                continue
            self.report.decisions += 1
            if len(cells) != len(header):
                self.broken(INDEX, number, "malformed index row", cells[0])
                continue
            if cells[0] in ids:
                self.broken(INDEX, number, "duplicate decision ID", cells[0])
            ids.setdefault(cells[0], number)
            record = cells[header.index("Authoritative record")]
            plain = _PLAIN_MD.findall(_LINK.sub("", text))
            if not _LINK.search(record) and not _PLAIN_MD.search(record):
                self.broken(INDEX, number, "no authoritative record", cells[0])
            for path in plain:
                self.report.index_refs += 1
                self.check_link(INDEX, number, path, base="")
        if not ids:
            raise ExecutionError(f"{INDEX}: no decision rows found")


def run() -> Report:
    known = git_files()
    candidates = sorted(
        p
        for p in known
        if p.endswith(".md") and (p == SCOPE[0] or p.startswith(f"{SCOPE[1]}/"))
    )
    checker = Checker(known)
    for source in candidates:
        if plain_file(source):
            checker.check_file(source)
        elif exists_plain(source) or os.path.lexists(ROOT / source):
            checker.unverified(source, 0, "not a plain file, not checked", "")
    if not checker.report.files:
        raise ExecutionError("no Markdown files discovered")
    checker.check_index()
    return checker.report


def main() -> int:
    try:
        report = run()
    except (ExecutionError, OSError, UnicodeDecodeError) as error:
        print(f"error: {error}", file=sys.stderr)
        return ERROR
    for src, line, category, target in sorted(report.broken):
        print(f"{src}:{line}: BROKEN {category}: {target}")
    for src, line, category, target in sorted(report.unverified):
        print(f"{src}:{line}: UNVERIFIED {category}: {target}".rstrip(": "))
    print(
        f"files {report.files} · local links {report.local} · "
        f"anchor checks {report.anchors} · external {report.external} · "
        f"decisions {report.decisions} · index references {report.index_refs} · "
        f"broken {len(report.broken)} · unverified {len(report.unverified)}"
    )
    if report.broken:
        return BROKEN
    return UNVERIFIED if report.unverified else OK


if __name__ == "__main__":
    sys.exit(main())
