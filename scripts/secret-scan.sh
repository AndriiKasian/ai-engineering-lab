#!/usr/bin/env bash
# Secret scanning with Gitleaks (Task 1.6.3). Local only: nothing is uploaded.
#
#   scripts/secret-scan.sh [history|worktree|all]      (default: all)
#
#   history   every commit reachable from any ref (`gitleaks git --log-opts=--all`):
#             what was ever committed, including branches such as the benchmark ones.
#   worktree  the files Git would see now (`git ls-files -co --exclude-standard`):
#             tracked files with uncommitted changes and untracked, not ignored files.
#             Ignored paths (.local/, .env files, node_modules, virtual environments,
#             build output) are not copied or scanned.
#
# Requires Gitleaks GITLEAKS_VERSION exactly (rules differ between versions), git
# and python3. Uses the default Gitleaks rules and the reviewed fingerprints in
# .gitleaksignore; no custom configuration and no path exclusions.
#
# Output never contains a secret: Gitleaks runs with --redact, and the summary
# lists only rule, file, line and commit. The JSON reports stay in a private
# temporary directory that is deleted on exit.
#
# Exit status: 0 no findings; 1 findings; 2 scan error (missing or wrong tool,
# failed scan, unreadable report). An error is never reported as clean.
set -euo pipefail

GITLEAKS_VERSION=8.30.1
FINDINGS_EXIT=3 # Gitleaks' own exit code for findings; 1 is left for errors.

repo=$(cd "$(dirname "$0")/.." && pwd -P)
mode=${1:-all}
case "$mode" in
  history | worktree | all) ;;
  *)
    echo "usage: scripts/secret-scan.sh [history|worktree|all]" >&2
    exit 2
    ;;
esac

fail() {
  echo "secret-scan: $*" >&2
  exit 2
}

command -v gitleaks >/dev/null || fail "gitleaks $GITLEAKS_VERSION is required (see Engineering Standards §7.5)"
command -v python3 >/dev/null || fail "python3 is required"
found_version=$(gitleaks version 2>/dev/null || true)
[ "$found_version" = "$GITLEAKS_VERSION" ] ||
  fail "gitleaks $GITLEAKS_VERSION is required, found '${found_version:-none}'"

scratch=$(mktemp -d "${TMPDIR:-/tmp}/aiel-secret-scan.XXXXXX")
chmod 700 "$scratch"
trap 'rm -rf "$scratch"' EXIT

# Print a redacted summary of one JSON report; prints the number of findings last.
summarize() {
  python3 -I - "$1" "${2:-}" <<'PY'
import json
import os
import sys

path = sys.argv[1]
prefix = os.path.normpath(sys.argv[2]) if sys.argv[2] else ""
try:
    with open(path, encoding="utf-8") as handle:
        findings = json.load(handle)
except (OSError, ValueError):
    print("secret-scan: the report could not be read", file=sys.stderr)
    sys.exit(2)
if not isinstance(findings, list):
    print("secret-scan: the report has an unexpected format", file=sys.stderr)
    sys.exit(2)
for finding in findings:
    location = os.path.normpath(str(finding.get("File", "?")))
    if prefix and location.startswith(prefix + os.sep):
        location = location[len(prefix) + 1 :]
    commit = str(finding.get("Commit") or "")[:12]
    print(
        f"  {finding.get('RuleID', '?')}  {location}:{finding.get('StartLine', '?')}"
        + (f"  commit {commit}" if commit else "")
    )
print(len(findings))
PY
}

# Run one Gitleaks scan; returns 0 clean, 1 findings, 2 error.
scan() {
  local label=$1 report=$2 prefix=$3
  shift 3
  local status=0
  gitleaks "$@" --no-banner --no-color --redact --log-level error \
    --exit-code "$FINDINGS_EXIT" --gitleaks-ignore-path "$repo/.gitleaksignore" \
    --report-format json --report-path "$report" || status=$?
  if [ "$status" -ne 0 ] && [ "$status" -ne "$FINDINGS_EXIT" ]; then
    echo "secret-scan: $label scan failed (gitleaks exit $status)" >&2
    return 2
  fi
  local summary count
  summary=$(summarize "$report" "$prefix") || return 2
  count=$(printf '%s\n' "$summary" | tail -n 1)
  if [ "$status" -eq "$FINDINGS_EXIT" ] || [ "$count" != "0" ]; then
    echo "secret-scan: $label: $count finding(s), values redacted:"
    printf '%s\n' "$summary" | sed '$d'
    return 1
  fi
  echo "secret-scan: $label: no findings"
  return 0
}

result=0
record() {
  # Keep the most severe outcome: error (2) over findings (1) over clean (0).
  if [ "$1" -eq 2 ] || { [ "$1" -eq 1 ] && [ "$result" -eq 0 ]; }; then
    result=$1
  fi
}

if [ "$mode" = history ] || [ "$mode" = all ]; then
  commits=$(git -C "$repo" rev-list --all --count) || fail "git history is not readable"
  echo "secret-scan: history: $commits commits (all refs)"
  status=0
  scan history "$scratch/history.json" "" git --log-opts=--all "$repo" || status=$?
  record "$status"
fi

if [ "$mode" = worktree ] || [ "$mode" = all ]; then
  tree="$scratch/worktree"
  mkdir "$tree"
  # Copy only the files Git would see (tracked and untracked, not ignored), keeping
  # symbolic links as links. The copy is private and removed on exit.
  copied=$(
    git -C "$repo" ls-files -z -co --exclude-standard |
      python3 -I -c '
import os, shutil, sys
source, target = sys.argv[1], sys.argv[2]
count = 0
for name in sys.stdin.buffer.read().decode("utf-8").split("\0"):
    path = os.path.join(source, name)
    if not name or not os.path.lexists(path):
        continue  # deleted in the working tree
    destination = os.path.join(target, name)
    os.makedirs(os.path.dirname(destination), exist_ok=True)
    shutil.copy2(path, destination, follow_symlinks=False)
    count += 1
print(count)
' "$repo" "$tree"
  ) || fail "the working tree could not be prepared for scanning"
  echo "secret-scan: worktree: $copied files (tracked and untracked, not ignored)"
  status=0
  scan worktree "$scratch/worktree.json" "$tree" dir "$tree" || status=$?
  record "$status"
fi

exit "$result"
