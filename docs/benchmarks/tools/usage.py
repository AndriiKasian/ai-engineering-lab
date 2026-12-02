"""Deduplicated token usage from a Claude Code session transcript, per time window.

Usage (standard library only; run with ``python3 -I``):

    python3 -I usage.py <transcript.jsonl> \
        --window official 2026-01-01T10:00:00.000Z 2026-01-01T10:30:00.000Z \
        [--window continuation <start> <end>] \
        [--rates IN OUT CACHE_READ WRITE_5M WRITE_1H]

Windows are half-open ``[start, end)`` intervals of assistant-response timestamps (UTC,
ISO 8601 as written in the transcript). One usage record is counted per API response,
keyed by ``requestId`` (fallback ``message.id``). Nothing is silently dropped: entries
without an identifier or without usage, conflicting duplicates, responses outside every
window, sidechain (subagent) entries, subagent transcript files and auxiliary summary
entries without usage are all reported. Costs are printed only when ``--rates`` (USD per
million tokens for the recorded model, from an official source) are given; there are no
built-in prices. They are always estimates, and are withheld when the window mixes
models or uses a non-standard tier, speed or inference region.
"""

import argparse
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

CATEGORIES = (
    "input_tokens",
    "output_tokens",
    "cache_read_input_tokens",
    "cache_creation_input_tokens",
)


def when(stamp: str) -> datetime:
    """Parse an ISO 8601 UTC timestamp; a timezone is required."""
    parsed = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise SystemExit(f"timestamp without timezone: {stamp}")
    return parsed


def load(path: Path) -> list[dict]:
    entries = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.strip():
            try:
                entries.append(json.loads(line))
            except json.JSONDecodeError:
                print(
                    f"WARNING unreadable line {number} in {path.name}", file=sys.stderr
                )
    return entries


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("transcript", type=Path)
    parser.add_argument(
        "--window",
        nargs=3,
        action="append",
        default=[],
        metavar=("LABEL", "START", "END"),
    )
    parser.add_argument(
        "--rates",
        nargs=5,
        type=float,
        metavar=("IN", "OUT", "CACHE_READ", "WRITE_5M", "WRITE_1H"),
    )
    args = parser.parse_args()
    if not args.window:
        parser.error("at least one --window is required")

    files = [args.transcript]
    subagent_dir = args.transcript.with_suffix("") / "subagents"
    if subagent_dir.is_dir():
        files += sorted(subagent_dir.glob("*.jsonl"))

    records: dict[str, tuple[datetime, dict, str]] = {}
    models: dict[str, str] = {}
    no_id = no_usage = conflicts = sidechain = auxiliary = 0
    for file in files:
        for entry in load(file):
            if entry.get("isSidechain"):
                sidechain += 1
            if entry.get("type") == "system" and entry.get("subtype") == "away_summary":
                auxiliary += 1
            if entry.get("type") != "assistant":
                continue
            message = entry.get("message") or {}
            key = entry.get("requestId") or message.get("id")
            usage = message.get("usage")
            if not key:
                no_id += 1
                continue
            if not usage:
                no_usage += 1
                continue
            if key in records and records[key][1] != usage:
                conflicts += 1
            stamp = when(entry["timestamp"])
            if key not in records or stamp < records[key][0]:
                records[key] = (stamp, usage, file.name)
                models[key] = " ".join(
                    str(value)
                    for value in (
                        message.get("model"),
                        usage.get("service_tier"),
                        usage.get("speed"),
                        usage.get("inference_geo"),
                    )
                )

    print(f"transcript files: {len(files)} (subagent transcripts: {len(files) - 1})")
    print(
        f"unique responses: {len(records)}; entries without identifier: {no_id}; "
        f"without usage: {no_usage}; conflicting duplicates: {conflicts}"
    )
    print(
        f"sidechain entries: {sidechain}; "
        f"auxiliary summaries without usage: {auxiliary}"
    )

    assigned: set[str] = set()
    for label, start, end in args.window:
        totals = dict.fromkeys(CATEGORIES, 0)
        ttl = {"ephemeral_5m_input_tokens": 0, "ephemeral_1h_input_tokens": 0}
        count = 0
        variants: Counter[str] = Counter()
        for key, (stamp, usage, _) in records.items():
            if when(start) <= stamp < when(end):
                count += 1
                assigned.add(key)
                variants[models[key]] += 1
                for category in CATEGORIES:
                    totals[category] += usage.get(category) or 0
                for name in ttl:
                    ttl[name] += (usage.get("cache_creation") or {}).get(name) or 0
        volume = sum(totals.values())
        print(f"\n[{label}] {start} .. {end}")
        print(
            f"  requests {count}; input {totals['input_tokens']}; "
            f"output {totals['output_tokens']}; "
            f"cache read {totals['cache_read_input_tokens']}; "
            f"cache write {totals['cache_creation_input_tokens']} "
            f"(5m {ttl['ephemeral_5m_input_tokens']}, "
            f"1h {ttl['ephemeral_1h_input_tokens']}); volume {volume}"
        )
        print(
            "  model / tier / speed / region: "
            + ("; ".join(f"{name} x{n}" for name, n in variants.items()) or "none")
        )
        unsplit = totals["cache_creation_input_tokens"] - sum(ttl.values())
        if unsplit:
            print(f"  WARNING {unsplit} cache-write tokens without a TTL split")
        single_rate_set = len(variants) <= 1 and all(
            name.split()[1:] == ["standard", "standard", "global"] for name in variants
        )
        if args.rates and not single_rate_set:
            print(
                "  WARNING cost not computed: --rates assume one model at standard "
                "tier, standard speed and global inference; split the window or "
                "price each variant from the official source"
            )
        elif args.rates:
            rate_in, rate_out, rate_read, rate_5m, rate_1h = args.rates
            cost = (
                totals["input_tokens"] * rate_in
                + totals["output_tokens"] * rate_out
                + totals["cache_read_input_tokens"] * rate_read
                + ttl["ephemeral_5m_input_tokens"] * rate_5m
                + (ttl["ephemeral_1h_input_tokens"] + max(unsplit, 0)) * rate_1h
            ) / 1_000_000
            print(
                f"  estimated cost USD {cost:.5f} "
                "(estimate; unsplit writes at the 1h rate)"
            )

    outside = sorted(records[key][0] for key in records if key not in assigned)
    print(
        f"\nresponses outside all windows: {len(outside)}"
        + (
            f" (first {outside[0].isoformat()}, last {outside[-1].isoformat()})"
            if outside
            else ""
        )
    )
    complete = not (no_id or no_usage or conflicts or auxiliary or outside)
    print(
        "accounting: "
        + (
            "complete for the transcript"
            if complete
            else "PARTIAL — see the counts above; never treat missing usage as zero"
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
