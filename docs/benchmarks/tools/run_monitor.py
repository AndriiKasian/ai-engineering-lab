"""Benchmark run monitor: prompt verification, start time, deadline and stop signal.

Runs in a separate terminal, outside the measured session (standard library only):

    python3 -I run_monitor.py --session-id <uuid> --prompt <prompt.txt> \
        --limit-minutes <n> --log-dir <dir> [--notify]

1. Waits for the session transcript ``~/.claude/projects/*/<uuid>.jsonl``.
2. Takes the first user message that is not a slash command as the task prompt; its
   transcript timestamp starts the measured lifecycle; deadline = start + limit.
3. Compares the received text with the frozen prompt file character by character. Only
   leading or trailing newlines and a ``<pasted_content>`` wrapper are tolerated; any
   other difference is reported with its position and the run must be stopped.
4. Prints the remaining time every minute, warns at 10, 5 and 1 minutes, reports each
   end of an agent turn (a candidate completion claim) and announces the deadline.

The monitor only detects and announces; it never stops the agent. Stopping is a
developer action (Esc in the session, no further task message).

Writes ``run.json``, ``prompt-verification.txt`` and ``monitor.log`` to ``--log-dir``;
existing files are never overwritten. Exit status: 0 deadline reached, 3 prompt
mismatch, 2 usage or setup error, 130 interrupted.
"""

import argparse
import difflib
import hashlib
import json
import re
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

PASTE = re.compile(
    r"\s*<pasted_content id=\"[^\"]+\">\n(.*)\n</pasted_content id=\"[^\"]+\">\s*", re.S
)
WARNINGS_MIN = (10, 5, 1)


def now() -> datetime:
    return datetime.now(UTC)


def stamp(moment: datetime) -> str:
    return (
        moment.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    )


class Monitor:
    def __init__(self, log_dir: Path, notify: bool) -> None:
        self.log_dir = log_dir
        self.notify_enabled = notify
        self.log = (log_dir / "monitor.log").open("a", encoding="utf-8")

    def event(self, message: str, alert: bool = False) -> None:
        line = f"{stamp(now())}  {message}"
        print(("\a" if alert else "") + line, flush=True)
        self.log.write(line + "\n")
        self.log.flush()
        if alert and self.notify_enabled and sys.platform == "darwin":
            subprocess.run(  # noqa: S603 - fixed program, message passed as argument
                [
                    "/usr/bin/osascript",
                    "-e",
                    "on run argv\n"
                    'display notification (item 1 of argv) with title "Benchmark"\n'
                    "end run",
                    message,
                ],
                check=False,
                capture_output=True,
            )

    def write_new(self, name: str, content: str) -> None:
        with (self.log_dir / name).open("x", encoding="utf-8") as handle:
            handle.write(content)


def text_of(entry: dict) -> str | None:
    content = (entry.get("message") or {}).get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        if any(
            isinstance(part, dict) and part.get("type") == "tool_result"
            for part in content
        ):
            return None
        parts = [
            part.get("text", "")
            for part in content
            if isinstance(part, dict) and part.get("type") == "text"
        ]
        return "".join(parts) if parts else None
    return None


def is_task_prompt(entry: dict) -> bool:
    if entry.get("type") != "user" or entry.get("isMeta") or entry.get("isSidechain"):
        return False
    text = text_of(entry)
    if text is None or not text.strip():
        return False
    return not text.lstrip().startswith(
        ("<command-name>", "<local-command", "<command-message>")
    )


def compare(received: str, frozen: str) -> tuple[bool, list[str]]:
    report = []
    wrapper = PASTE.fullmatch(received)
    if wrapper:
        received = wrapper.group(1)
        report.append("received as pasted content (wrapper removed before comparison)")
    sha = lambda value: hashlib.sha256(value.encode()).hexdigest()  # noqa: E731
    report.append(f"frozen   sha256 {sha(frozen)}  length {len(frozen)}")
    report.append(f"received sha256 {sha(received)}  length {len(received)}")
    left, right = frozen.strip("\n"), received.strip("\n")
    if left == right:
        report.append(
            "RESULT: MATCH"
            + (
                ""
                if frozen == received
                else " (differs only in leading/trailing newlines)"
            )
        )
        return True, report
    report.append("RESULT: MISMATCH")
    matcher = difflib.SequenceMatcher(None, left, right, autojunk=False)
    for tag, a1, a2, b1, b2 in matcher.get_opcodes():
        if tag != "equal":
            line = left.count("\n", 0, a1) + 1
            report.append(
                f"  {tag} at frozen line {line}, char {a1}: "
                f"frozen {left[a1:a2]!r} -> received {right[b1:b2]!r}; "
                f"context {left[max(0, a1 - 30) : a2 + 30]!r}"
            )
    return False, report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--session-id", required=True)
    parser.add_argument("--prompt", type=Path, required=True)
    parser.add_argument("--limit-minutes", type=float, required=True)
    parser.add_argument("--log-dir", type=Path, required=True)
    parser.add_argument(
        "--projects-dir", type=Path, default=Path.home() / ".claude" / "projects"
    )
    parser.add_argument("--notify", action="store_true")
    args = parser.parse_args()

    if not args.log_dir.is_dir():
        parser.error(f"log directory {args.log_dir} does not exist")
    if (args.log_dir / "run.json").exists():
        parser.error("run.json already exists; a monitor already ran for this run")
    frozen = args.prompt.read_text(encoding="utf-8")
    monitor = Monitor(args.log_dir, args.notify)
    monitor.event(f"monitor started; waiting for session {args.session_id}")

    transcript, offset, buffer = None, 0, ""
    start = deadline = None
    warned: set[int] = set()
    last_status = 0.0
    try:
        while True:
            if transcript is None:
                found = sorted(args.projects_dir.glob(f"*/{args.session_id}.jsonl"))
                if found:
                    transcript = found[0]
                    monitor.event(
                        f"transcript found: {transcript.parent.name}/{transcript.name}"
                    )
            if transcript is not None:
                with transcript.open(encoding="utf-8") as handle:
                    handle.seek(offset)
                    chunk = handle.read()
                    offset = handle.tell()
                buffer += chunk
                *lines, buffer = buffer.split("\n")
                for line in lines:
                    if not line.strip():
                        continue
                    entry = json.loads(line)
                    if start is None and is_task_prompt(entry):
                        start = datetime.fromisoformat(
                            entry["timestamp"].replace("Z", "+00:00")
                        )
                        deadline = start + timedelta(minutes=args.limit_minutes)
                        warned = {m for m in WARNINGS_MIN if args.limit_minutes <= m}
                        matched, report = compare(text_of(entry) or "", frozen)
                        monitor.write_new(
                            "prompt-verification.txt", "\n".join(report) + "\n"
                        )
                        monitor.write_new(
                            "run.json",
                            json.dumps(
                                {
                                    "session_id": args.session_id,
                                    "prompt_entry_uuid": entry.get("uuid"),
                                    "start": stamp(start),
                                    "deadline": stamp(deadline),
                                    "limit_minutes": args.limit_minutes,
                                    "prompt_match": matched,
                                },
                                indent=2,
                            )
                            + "\n",
                        )
                        monitor.event(
                            f"START {stamp(start)}  DEADLINE {stamp(deadline)}"
                        )
                        for line_out in report:
                            monitor.event(f"prompt: {line_out}")
                        if not matched:
                            monitor.event(
                                "PROMPT MISMATCH — stop the run now: press Esc in the "
                                "session, send nothing further, record outcome Invalid "
                                "(protocol violation) with prompt-verification.txt",
                                alert=True,
                            )
                            return 3
                    elif (
                        start is not None
                        and entry.get("type") == "assistant"
                        and (entry.get("message") or {}).get("stop_reason")
                        == "end_turn"
                    ):
                        monitor.event(
                            f"agent turn ended at {entry['timestamp']} "
                            "(candidate completion claim — confirm in the session)"
                        )
            if deadline is not None:
                remaining = (deadline - now()).total_seconds()
                for minutes in WARNINGS_MIN:
                    if (
                        remaining <= minutes * 60
                        and minutes not in warned
                        and remaining > 0
                    ):
                        warned.add(minutes)
                        monitor.event(
                            f"WARNING {minutes} min left (deadline {stamp(deadline)})",
                            alert=True,
                        )
                if remaining <= 0:
                    monitor.event(
                        "DEADLINE REACHED — stop now: unless final acceptance is "
                        "already recorded, press Esc in the session, send no further "
                        "task message, record the end time and outcome per the stop "
                        "conditions. Any further work is a separately accounted "
                        "post-limit continuation.",
                        alert=True,
                    )
                    return 0
                if time.monotonic() - last_status >= 60:
                    last_status = time.monotonic()
                    monitor.event(
                        f"remaining {int(remaining // 60)} min {int(remaining % 60)} s"
                    )
            time.sleep(1)
    except KeyboardInterrupt:
        monitor.event("monitor interrupted by the developer")
        return 130


if __name__ == "__main__":
    sys.exit(main())
