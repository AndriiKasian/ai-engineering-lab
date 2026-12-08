#!/usr/bin/env bash
# JavaScript dependency vulnerability audit with pnpm audit (Task 1.6.3).
#
#   scripts/javascript-dependency-audit.sh [workspace directory]   (default: repository root)
#
# Runs `corepack pnpm audit --json` for the whole workspace lock file
# (pnpm-lock.yaml: every workspace package, runtime and development dependencies,
# transitive included) and classifies the JSON report. Nothing is installed,
# fixed or overridden: no `--fix`, no `--ignore`, no `--ignore-registry-errors`.
#
# Data source: the npm registry's bulk advisory endpoint (GitHub Advisory Database
# for npm). Needs network access to the configured registry.
#
# Threshold: every severity (low, moderate, high, critical) fails the audit, so no
# advisory passes silently. Accepting one needs a documented, time-bounded
# exception (Engineering Standards §7.5).
#
# Exit status:
#   0  clean: the audit covered the workspace and reported no advisory;
#   1  advisories found (each listed with severity, range, fix and paths);
#   2  audit failed or incomplete (registry error, unreadable report, empty
#      dependency count). Never reported as clean.
set -euo pipefail

repo=$(cd "$(dirname "$0")/.." && pwd -P)
workspace=${1:-$repo}
workspace=$(cd "$workspace" && pwd -P) || {
  echo "javascript-dependency-audit: workspace directory not found" >&2
  exit 2
}

command -v corepack >/dev/null || {
  echo "javascript-dependency-audit: corepack (Node.js 24) is required" >&2
  exit 2
}
command -v python3 >/dev/null || {
  echo "javascript-dependency-audit: python3 is required" >&2
  exit 2
}

scratch=$(mktemp -d "${TMPDIR:-/tmp}/aiel-pnpm-audit.XXXXXX")
chmod 700 "$scratch"
trap 'rm -rf "$scratch"' EXIT

status=0
(cd "$workspace" && corepack pnpm audit --json --audit-level low) \
  >"$scratch/report.json" 2>"$scratch/stderr.log" || status=$?

python3 -I - "$scratch/report.json" "$status" "$scratch/stderr.log" <<'PY'
import json
import sys

report_path, status, stderr_path = sys.argv[1], int(sys.argv[2]), sys.argv[3]
prefix = "javascript-dependency-audit:"


def failed(reason: str) -> None:
    with open(stderr_path, encoding="utf-8", errors="replace") as handle:
        for line in handle.read().splitlines()[-20:]:
            print(f"  pnpm: {line}", file=sys.stderr)
    print(f"{prefix} audit failed ({reason}; pnpm exit {status})", file=sys.stderr)
    sys.exit(2)


try:
    with open(report_path, encoding="utf-8") as handle:
        report = json.load(handle)
    metadata = report["metadata"]
    counts = metadata["vulnerabilities"]
    total = int(metadata["totalDependencies"])
    advisories = report["advisories"]
except (OSError, ValueError, KeyError, TypeError):
    failed("no readable audit report")

found = sum(int(value) for value in counts.values())
print(
    f"{prefix} {total} dependencies audited; advisories by severity: "
    + ", ".join(f"{name} {counts[name]}" for name in counts)
)
for advisory in advisories.values():
    paths = sorted(
        {path for finding in advisory.get("findings", []) for path in finding.get("paths", [])}
    )
    print(
        f"  {str(advisory.get('severity', '?')).upper()} {advisory.get('module_name')} "
        f"{advisory.get('vulnerable_versions')}: {advisory.get('title')} "
        f"({advisory.get('github_advisory_id') or advisory.get('url')}; "
        f"patched: {advisory.get('patched_versions') or 'none'})"
    )
    for path in paths[:5]:
        print(f"      via {path}")
    if len(paths) > 5:
        print(f"      … and {len(paths) - 5} more paths")
if found or advisories:
    print(f"{prefix} {max(found, len(advisories))} advisory finding(s)")
    sys.exit(1)
if status != 0:
    failed("non-zero exit without advisories")
if total == 0:
    failed("no dependencies in the report")
print(f"{prefix} no known vulnerabilities")
PY
