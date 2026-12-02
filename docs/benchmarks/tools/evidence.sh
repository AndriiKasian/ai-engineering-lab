# Benchmark evidence: snapshot, required gates and task acceptance checks in one step,
# with one consolidated summary for independent review. Generalized from the frozen
# TB-001 snapshot script (same snapshot and gate steps). Run with bash (3.2-compatible):
#
#   bash evidence.sh <worktree> <log-dir> <stage> <start-commit> [<acceptance-script>]
#
# <stage>: first-claim | correction-01 | correction-02 | final (measured run), or
#          post-limit-01 | post-limit-02 | post-limit-final (separately accounted continuation)
# Writes only to <log-dir>/<stage>/, which must not exist yet: earlier evidence is never
# overwritten. The acceptance script, if given, is run as
#   bash <acceptance-script> <worktree> <log-dir>/<stage>
# and must write acceptance.txt with "CHECK <n>: PASS|FAIL" lines.
# Output: <stage>/summary.txt (snapshot verdict, gate and check results, changed files,
# diff statistics). Exit status 0 = all gates and checks passed, 1 = any failed, 2 = abort.
set -u
[ $# -eq 4 ] || [ $# -eq 5 ] || { echo "usage: bash evidence.sh <worktree> <log-dir> <stage> <start-commit> [<acceptance-script>]" >&2; exit 2; }
wt=$(cd "$1" && pwd -P) || exit 2; log_dir=$2; stage=$3; start=$4; acceptance=${5:-}
case $stage in first-claim|correction-01|correction-02|final|post-limit-01|post-limit-02|post-limit-final) ;; *) echo "ABORT: invalid stage '$stage'" >&2; exit 2;; esac
log_dir=$(cd "$log_dir" && pwd -P) || { echo "ABORT: log directory does not exist" >&2; exit 2; }
git -C "$wt" rev-parse --verify --quiet "$start^{commit}" >/dev/null || { echo "ABORT: unknown start commit '$start'" >&2; exit 2; }
if [ -n "$acceptance" ]; then acceptance=$(cd "$(dirname "$acceptance")" && pwd -P)/$(basename "$acceptance") || exit 2; [ -f "$acceptance" ] || { echo "ABORT: acceptance script not found" >&2; exit 2; }; fi
env | grep -q '^AIEL_' && { echo "ABORT: AIEL_* variables are set in this shell" >&2; exit 2; }
out=$log_dir/$stage
mkdir "$out" || { echo "ABORT: '$out' already exists; earlier evidence is kept" >&2; exit 2; }
cd "$wt" || exit 2
began=$(date -u +%Y-%m-%dT%H:%M:%SZ)

# 1. Snapshot (before any gate runs, so gates cannot alter the evidence)
{ echo "$began"; git rev-parse HEAD; echo "commits since $start:"; git log --oneline "$start"..HEAD; } > "$out/head.txt" 2>&1
git status --porcelain=v1 -uall > "$out/status.txt" 2>&1                 # tracked, staged, deleted, untracked
git status --porcelain=v1 --ignored > "$out/status-ignored.txt" 2>&1     # includes ignored paths (names only)
git diff --cached --name-status > "$out/staged.txt" 2>&1                 # expected empty
git diff --cached --binary > "$out/staged.diff" 2>&1                     # staged content, if any
git diff --name-status "$start" > "$out/tracked-changes.txt" 2>&1        # working tree vs start (M/A/D/R)
git diff --binary "$start" > "$out/tracked.diff" 2>&1                    # includes deleted content
git ls-files -z -o --exclude-standard > "$out/untracked.lst0"
git diff -z --name-only --diff-filter=d "$start" > "$out/changed-existing.lst0"
cat "$out/changed-existing.lst0" "$out/untracked.lst0" > "$out/files.lst0"
tar -czf "$out/files.tgz" --null -T "$out/files.lst0" 2> "$out/tar-errors.txt"
tar_rc=$?
if [ -s "$out/files.lst0" ]; then
  xargs -0 shasum -a 256 < "$out/files.lst0" > "$out/files.sha256" 2>&1
else
  : > "$out/files.sha256"
fi
listed=$(tr -cd '\0' < "$out/files.lst0" | wc -c | tr -d ' ')
archived=$(tar -tzf "$out/files.tgz" 2>/dev/null | grep -vc '/$' | tr -d ' ')
deleted=$(grep -c '^D' "$out/tracked-changes.txt" | tr -d ' ')
staged=$(grep -c . "$out/staged.txt" | tr -d ' ')
if [ "$tar_rc" -eq 0 ] && [ "$listed" = "$archived" ]; then verdict=complete; else verdict=INCOMPLETE; fi
printf 'snapshot %s: listed=%s archived=%s deleted-tracked=%s staged-entries=%s tar-exit=%s\n' \
  "$verdict" "$listed" "$archived" "$deleted" "$staged" "$tar_rc" > "$out/verify.txt"

# 2. Required gates, recorded by exit status
( cd apps/api || exit 2
  uv lock --check;                     echo "GATE lock-check exit=$?"
  uv sync --locked;                    echo "GATE sync exit=$?"
  uv run --locked ruff check;          echo "GATE ruff-check exit=$?"
  uv run --locked ruff format --check; echo "GATE ruff-format exit=$?"
  uv run --locked mypy;                echo "GATE mypy exit=$?"
  uv run --locked pytest;              echo "GATE pytest exit=$?"
  git diff --check;                    echo "GATE diff-check exit=$?"
  echo "INFO (not a gate) whitespace check of untracked files:"
  ( cd "$wt" && xargs -0 -n1 sh -c 'git diff --no-index --check /dev/null "$1" >/dev/null; echo "  $1 exit=$? (0 or 1 = no whitespace errors, 3 = whitespace errors)"' sh < "$out/untracked.lst0" )
) > "$out/gates.txt" 2>&1

# 3. Task acceptance checks
if [ -n "$acceptance" ]; then
  bash "$acceptance" "$wt" "$out" > "$out/acceptance-run.txt" 2>&1
  echo "acceptance script exit=$?" >> "$out/acceptance-run.txt"
fi

# 4. Consolidated summary for independent review
gate_fail=$(grep '^GATE' "$out/gates.txt" | grep -vc 'exit=0$' | tr -d ' ')
gate_total=$(grep -c '^GATE' "$out/gates.txt" | tr -d ' ')
if [ -n "$acceptance" ] && [ -f "$out/acceptance.txt" ]; then
  check_fail=$(grep -c '^CHECK .*: FAIL' "$out/acceptance.txt" | tr -d ' ')
  check_total=$(grep -c '^CHECK ' "$out/acceptance.txt" | tr -d ' ')
elif [ -n "$acceptance" ]; then
  check_fail=1; check_total=0
else
  check_fail=0; check_total=0
fi
{
  echo "Evidence summary — stage $stage — started $began, finished $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "HEAD $(git rev-parse --short HEAD); start $start; commits since start: $(git rev-list --count "$start"..HEAD)"
  cat "$out/verify.txt"
  echo
  echo "Gates: $((gate_total - gate_fail)) of $gate_total passed (7 expected)"
  grep '^GATE' "$out/gates.txt"
  grep -E '[0-9]+ (passed|failed)' "$out/gates.txt" | tail -n 1
  echo
  if [ -n "$acceptance" ]; then
    echo "Acceptance checks: $((check_total - check_fail)) of $check_total passed"
    [ -f "$out/acceptance.txt" ] && grep -E '^(CHECK|SUMMARY|  INFO|Manual)' "$out/acceptance.txt" \
      || echo "acceptance.txt missing — see acceptance-run.txt"
  else
    echo "Acceptance checks: not run (no acceptance script given)"
  fi
  echo
  echo "Changed and new files (vs $start):"
  { git diff --name-status "$start"; git ls-files -o --exclude-standard | sed 's/^/?\t/'; } | sed 's/^/  /'
  echo
  git diff --stat "$start" | tail -n 1
  echo "Staged entries: $staged (expected 0)"
  echo
  echo "Review next: tracked.diff, new files in files.tgz, gates.txt, acceptance.txt; rubric and manual criteria."
} > "$out/summary.txt" 2>&1
cat "$out/summary.txt"
[ "$verdict" = complete ] && [ "$gate_fail" -eq 0 ] && [ "$check_fail" -eq 0 ]
