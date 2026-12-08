#!/usr/bin/env bash
# Python dependency vulnerability audit with pip-audit (Task 1.6.3).
#
#   scripts/python-dependency-audit.sh [uv project directory]   (default: apps/api)
#
# Audits exactly the committed lock file: `uv export --locked --all-groups` writes
# every resolved package (runtime and development groups, transitive included) with
# its hashes, and pip-audit checks that list without resolving or installing
# anything (`--require-hashes --disable-pip`). The environment and uv.lock are not
# changed. pip-audit itself is a locked development dependency of apps/api.
#
# Data source: the PyPI JSON API (pip-audit's default service), which reports the
# advisories of the Python Packaging Advisory Database (also published in OSV).
# Needs network access to pypi.org. A fresh, private cache per run, so results are
# never served from an earlier run.
#
# Exit status:
#   0  clean: every applicable locked package was audited, none is vulnerable;
#   1  vulnerabilities found (each listed with its advisory and fix versions);
#   2  audit failed or incomplete (export failed, service unreachable, unreadable
#      report, skipped or missing packages). Never reported as clean.
# Packages whose environment markers exclude this platform (for example
# `sys_platform == 'win32'`) are listed as not applicable, not audited.
set -euo pipefail

repo=$(cd "$(dirname "$0")/.." && pwd -P)
project=${1:-$repo/apps/api}
project=$(cd "$project" && pwd -P) || {
  echo "python-dependency-audit: project directory not found" >&2
  exit 2
}
tool_project="$repo/apps/api"

fail() {
  echo "python-dependency-audit: $*" >&2
  exit 2
}

command -v uv >/dev/null || fail "uv is required"

scratch=$(mktemp -d "${TMPDIR:-/tmp}/aiel-pip-audit.XXXXXX")
chmod 700 "$scratch"
trap 'rm -rf "$scratch"' EXIT

(cd "$project" && uv export --locked --all-groups --no-emit-project \
  --format requirements-txt --output-file "$scratch/requirements.txt" --quiet) ||
  fail "uv export --locked failed (is uv.lock up to date with pyproject.toml?)"

status=0
(cd "$tool_project" && uv run --locked --no-sync pip-audit \
  --requirement "$scratch/requirements.txt" --require-hashes --disable-pip --strict \
  --cache-dir "$scratch/cache" --progress-spinner off \
  --format json --output "$scratch/report.json") >"$scratch/pip-audit.log" 2>&1 ||
  status=$?
if [ "$status" -ne 0 ]; then
  # pip-audit's own diagnostics (no credentials are involved).
  sed 's/^/  pip-audit: /' "$scratch/pip-audit.log" >&2
fi

(cd "$tool_project" && uv run --locked --no-sync python -I - \
  "$scratch/requirements.txt" "$scratch/report.json" "$status") <<'PY' || exit $?
import json
import sys

from packaging.markers import default_environment
from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name

requirements_path, report_path, status = sys.argv[1], sys.argv[2], int(sys.argv[3])
prefix = "python-dependency-audit:"

applicable, not_applicable = set(), set()
with open(requirements_path, encoding="utf-8") as handle:
    for line in handle:
        line = line.split("#", 1)[0].strip().rstrip("\\").strip()
        if not line or line.startswith("--"):
            continue
        try:
            requirement = Requirement(line)
        except InvalidRequirement:
            print(f"{prefix} unexpected line in the export", file=sys.stderr)
            sys.exit(2)
        name = canonicalize_name(requirement.name)
        marker = requirement.marker
        if marker is None or marker.evaluate(default_environment()):
            applicable.add(name)
        else:
            not_applicable.add(name)

try:
    with open(report_path, encoding="utf-8") as handle:
        report = json.load(handle)
    dependencies = report["dependencies"]
except (OSError, ValueError, KeyError, TypeError):
    print(
        f"{prefix} audit failed (pip-audit exit {status}, no readable report); "
        "see the pip-audit output above",
        file=sys.stderr,
    )
    sys.exit(2)

audited = {canonicalize_name(entry["name"]) for entry in dependencies}
skipped = sorted(
    canonicalize_name(entry["name"]) for entry in dependencies if "skip_reason" in entry
)
missing = sorted(applicable - audited)
vulnerable = [entry for entry in dependencies if entry.get("vulns")]

print(
    f"{prefix} {len(audited)} packages audited "
    f"({len(applicable)} applicable locked packages); "
    f"not applicable on this platform: {', '.join(sorted(not_applicable)) or 'none'}"
)
reported = set()
for entry in vulnerable:
    for vulnerability in entry["vulns"]:
        key = (entry["name"], entry["version"], vulnerability["id"])
        if key in reported:
            continue  # the service can list the same advisory more than once
        reported.add(key)
        aliases = ", ".join(vulnerability.get("aliases") or []) or "-"
        fixes = ", ".join(vulnerability.get("fix_versions") or []) or "none"
        print(
            f"  VULNERABLE {entry['name']} {entry['version']}: {vulnerability['id']} "
            f"(aliases: {aliases}; fixed in: {fixes})"
        )
if vulnerable:
    print(f"{prefix} {len(vulnerable)} vulnerable package(s)")
    sys.exit(1)
if status != 0 or skipped or missing:
    if skipped:
        print(f"{prefix} skipped: {', '.join(skipped)}", file=sys.stderr)
    if missing:
        print(f"{prefix} not audited: {', '.join(missing)}", file=sys.stderr)
    print(f"{prefix} audit incomplete (pip-audit exit {status})", file=sys.stderr)
    sys.exit(2)
print(f"{prefix} no known vulnerabilities")
PY
