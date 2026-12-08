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
#
# Gate set (version 2, TB-004): EVIDENCE_GATES=api (default; the seven backend gates of
# TB-001 to TB-003, unchanged) or EVIDENCE_GATES=web (the seven frontend gates, run with
# Node.js 24 and Corepack pnpm; the production build writes to <stage>/web-dist, never
# into the worktree). Version 3 (TB-005) adds EVIDENCE_GATES=full: the frozen install,
# the six backend gates, the five other frontend gates, the API contract drift check
# (`corepack pnpm run contract:check`), the API contract package typecheck
# (`corepack pnpm --filter @aiel/api-contract --fail-if-no-match run typecheck`) and `git diff --check`,
# 15 mandatory gates. The api and web sets are unchanged.
#
# Fail-closed verdict (version 2): exit 0 only if the snapshot is complete (every
# snapshot and hashing step succeeded, every listed file archived and hashed), each of
# the seven expected gates of the selected set reported exactly once with exit 0 and no
# other GATE line, and, when an acceptance script is given, it exited 0 and its
# acceptance.txt holds well-formed "CHECK <id>: PASS|FAIL" lines, at most one per ID, all
# PASS. For the known acceptance scripts (TB-002, TB-003, TB-004) the exact set of check
# IDs is required. Missing, duplicate, malformed or aborted evidence is never a pass.
set -u
[ $# -eq 4 ] || [ $# -eq 5 ] || { echo "usage: bash evidence.sh <worktree> <log-dir> <stage> <start-commit> [<acceptance-script>]" >&2; exit 2; }
wt=$(cd "$1" && pwd -P) || exit 2; log_dir=$2; stage=$3; start=$4; acceptance=${5:-}
case $stage in first-claim|correction-01|correction-02|final|post-limit-01|post-limit-02|post-limit-final) ;; *) echo "ABORT: invalid stage '$stage'" >&2; exit 2;; esac
log_dir=$(cd "$log_dir" && pwd -P) || { echo "ABORT: log directory does not exist" >&2; exit 2; }
git -C "$wt" rev-parse --verify --quiet "$start^{commit}" >/dev/null || { echo "ABORT: unknown start commit '$start'" >&2; exit 2; }
if [ -n "$acceptance" ]; then acceptance=$(cd "$(dirname "$acceptance")" && pwd -P)/$(basename "$acceptance") || exit 2; [ -f "$acceptance" ] || { echo "ABORT: acceptance script not found" >&2; exit 2; }; fi
env | grep -q '^AIEL_' && { echo "ABORT: AIEL_* variables are set in this shell" >&2; exit 2; }
gates=${EVIDENCE_GATES:-api}
case $gates in
  api) ;;
  web) case $(node --version 2>/dev/null) in v24.*) ;; *) echo "ABORT: EVIDENCE_GATES=web requires Node.js 24 (found: $(node --version 2>/dev/null || echo none))" >&2; exit 2;; esac
       corepack pnpm --version >/dev/null 2>&1 || { echo "ABORT: corepack pnpm not available" >&2; exit 2; } ;;
  full) case $(node --version 2>/dev/null) in v24.*) ;; *) echo "ABORT: EVIDENCE_GATES=full requires Node.js 24 (found: $(node --version 2>/dev/null || echo none))" >&2; exit 2;; esac
       corepack pnpm --version >/dev/null 2>&1 || { echo "ABORT: corepack pnpm not available" >&2; exit 2; }
       command -v uv >/dev/null 2>&1 || { echo "ABORT: uv not available" >&2; exit 2; } ;;
  *) echo "ABORT: EVIDENCE_GATES must be api, web or full" >&2; exit 2;;
esac
out=$log_dir/$stage
mkdir "$out" || { echo "ABORT: '$out' already exists; earlier evidence is kept" >&2; exit 2; }
cd "$wt" || exit 2
began=$(date -u +%Y-%m-%dT%H:%M:%SZ)

# 1. Snapshot (before any gate runs, so gates cannot alter the evidence). Every step's
# exit status is checked; any failure makes the snapshot INCOMPLETE.
snap_err=""
snap() { step=$1; shift; "$@" || snap_err="$snap_err $step"; }
{ echo "$began"; git rev-parse HEAD && echo "commits since $start:" && git log --oneline "$start"..HEAD; } > "$out/head.txt" 2>&1 || snap_err="$snap_err head"
snap status        eval 'git status --porcelain=v1 -uall > "$out/status.txt" 2>&1'               # tracked, staged, deleted, untracked
snap status-ign    eval 'git status --porcelain=v1 --ignored > "$out/status-ignored.txt" 2>&1'   # includes ignored paths (names only)
snap staged        eval 'git diff --cached --name-status > "$out/staged.txt" 2>&1'               # expected empty
snap staged-diff   eval 'git diff --cached --binary > "$out/staged.diff" 2>&1'                   # staged content, if any
snap changes       eval 'git diff --name-status "$start" > "$out/tracked-changes.txt" 2>&1'      # working tree vs start (M/A/D/R)
snap tracked-diff  eval 'git diff --binary "$start" > "$out/tracked.diff" 2>&1'                  # includes deleted content
snap untracked     eval 'git ls-files -z -o --exclude-standard > "$out/untracked.lst0"'
snap changed       eval 'git diff -z --name-only --diff-filter=d "$start" > "$out/changed-existing.lst0"'
snap file-list     eval 'cat "$out/changed-existing.lst0" "$out/untracked.lst0" > "$out/files.lst0"'
tar -czf "$out/files.tgz" --null -T "$out/files.lst0" 2> "$out/tar-errors.txt"
tar_rc=$?
listed=$(tr -cd '\0' < "$out/files.lst0" | wc -c | tr -d ' ')
if [ "$listed" -gt 0 ]; then
  snap hash eval 'xargs -0 shasum -a 256 < "$out/files.lst0" > "$out/files.sha256" 2> "$out/hash-errors.txt"'
else
  : > "$out/files.sha256"
fi
hashed=$(grep -c . "$out/files.sha256" | tr -d ' ')
snap tar-list eval 'tar -tzf "$out/files.tgz" > "$out/files.tgz.lst" 2>> "$out/tar-errors.txt"'
archived=$(grep -vc '/$' "$out/files.tgz.lst" 2>/dev/null | tr -d ' ')
deleted=$(grep -c '^D' "$out/tracked-changes.txt" | tr -d ' ')
staged=$(grep -c . "$out/staged.txt" | tr -d ' ')
if [ -z "$snap_err" ] && [ "$tar_rc" -eq 0 ] && [ "$listed" = "$archived" ] && [ "$listed" = "$hashed" ]; then
  verdict=complete
else
  verdict=INCOMPLETE
fi
printf 'snapshot %s: listed=%s archived=%s hashed=%s deleted-tracked=%s staged-entries=%s tar-exit=%s failed-steps=%s\n' \
  "$verdict" "$listed" "$archived" "$hashed" "$deleted" "$staged" "$tar_rc" "${snap_err# }" > "$out/verify.txt"

# 2. Required gates, recorded by exit status
if [ "$gates" = api ]; then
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
elif [ "$gates" = full ]; then
( echo "INFO gate set full: Node $(node --version), pnpm $(corepack pnpm --version), $(uv --version)"
  corepack pnpm install --frozen-lockfile; echo "GATE frozen-install exit=$?"
  ( cd apps/api || exit 2
    uv lock --check;                     echo "GATE lock-check exit=$?"
    uv sync --locked;                    echo "GATE sync exit=$?"
    uv run --locked ruff check;          echo "GATE ruff-check exit=$?"
    uv run --locked ruff format --check; echo "GATE ruff-format exit=$?"
    uv run --locked mypy;                echo "GATE mypy exit=$?"
    uv run --locked pytest;              echo "GATE pytest exit=$?" )
  ( cd apps/web || exit 2
    corepack pnpm run lint;              echo "GATE eslint exit=$?"
    corepack pnpm run format:check;      echo "GATE prettier exit=$?"
    corepack pnpm run typecheck;         echo "GATE typecheck exit=$?"
    corepack pnpm run test;              echo "GATE vitest exit=$?"
    corepack pnpm run build --outDir "$out/web-dist" --emptyOutDir; echo "GATE build exit=$?" )
  corepack pnpm run contract:check;      echo "GATE contract-check exit=$?"
  corepack pnpm --filter @aiel/api-contract --fail-if-no-match run typecheck; echo "GATE contract-typecheck exit=$?"
  git diff --check;                      echo "GATE diff-check exit=$?"
  echo "INFO (not a gate) whitespace check of untracked files:"
  ( cd "$wt" && xargs -0 -n1 sh -c 'git diff --no-index --check /dev/null "$1" >/dev/null; echo "  $1 exit=$? (0 or 1 = no whitespace errors, 3 = whitespace errors)"' sh < "$out/untracked.lst0" )
) > "$out/gates.txt" 2>&1
else
( echo "INFO gate set web: Node $(node --version), pnpm $(corepack pnpm --version)"
  corepack pnpm install --frozen-lockfile; echo "GATE frozen-install exit=$?"
  cd apps/web || exit 2
  corepack pnpm run lint;                  echo "GATE eslint exit=$?"
  corepack pnpm run format:check;          echo "GATE prettier exit=$?"
  corepack pnpm run typecheck;             echo "GATE typecheck exit=$?"
  corepack pnpm run test;                  echo "GATE vitest exit=$?"
  corepack pnpm run build --outDir "$out/web-dist" --emptyOutDir; echo "GATE build exit=$?"
  git diff --check;                        echo "GATE diff-check exit=$?"
  echo "INFO (not a gate) whitespace check of untracked files:"
  ( cd "$wt" && xargs -0 -n1 sh -c 'git diff --no-index --check /dev/null "$1" >/dev/null; echo "  $1 exit=$? (0 or 1 = no whitespace errors, 3 = whitespace errors)"' sh < "$out/untracked.lst0" )
) > "$out/gates.txt" 2>&1
fi

# 3. Task acceptance checks (exit status captured and enforced)
acc_rc=none
if [ -n "$acceptance" ]; then
  bash "$acceptance" "$wt" "$out" > "$out/acceptance-run.txt" 2>&1
  acc_rc=$?
  echo "acceptance script exit=$acc_rc" >> "$out/acceptance-run.txt"
fi

# 4. Verdicts. Gates: each expected gate exactly once with exit=0, no other GATE line.
case $gates in
  api)  expected_gates="lock-check sync ruff-check ruff-format mypy pytest diff-check";;
  web)  expected_gates="frozen-install eslint prettier typecheck vitest build diff-check";;
  full) expected_gates="frozen-install lock-check sync ruff-check ruff-format mypy pytest eslint prettier typecheck vitest build contract-check contract-typecheck diff-check";;
esac
gate_expected=$(echo $expected_gates | wc -w | tr -d ' ')
gate_pass=0; gate_problems=""
for g in $expected_gates; do
  n=$(grep -c "^GATE $g exit=" "$out/gates.txt" | tr -d ' ')
  if [ "$n" -eq 0 ]; then gate_problems="$gate_problems; $g missing"
  elif [ "$n" -gt 1 ]; then gate_problems="$gate_problems; $g reported $n times"
  elif grep -qx "GATE $g exit=0" "$out/gates.txt"; then gate_pass=$((gate_pass + 1))
  else gate_problems="$gate_problems; $g failed"; fi
done
other=$(grep '^GATE' "$out/gates.txt" | grep -cvE "^GATE ($(echo $expected_gates | tr ' ' '|')) exit=[0-9]+$" | tr -d ' ')
[ "$other" -eq 0 ] || gate_problems="$gate_problems; $other unexpected or malformed GATE line(s)"
gate_problems=${gate_problems#; }

# Acceptance: exit 0; well-formed CHECK lines, at most one per ID, all PASS; for the known
# acceptance scripts exactly their check IDs.
case $(basename "${acceptance:-none}") in
  TB-005.acceptance.sh) expected_checks="01 02 03 04 05 06 07 08 09 10 11 12 13 14 15 16 17 18";;
  TB-004.acceptance.sh) expected_checks="01 02 03 04 05 06 07 08 09 10 11 12 13 14 15 16 17 18 19 20";;
  TB-003.acceptance.sh) expected_checks="1 2 3 4 5 6 7 8 9 10 11 12";;
  TB-002.acceptance.sh) expected_checks="1 1b 2 3 3b 4 5 6 7 8 8b 9";;
  *) expected_checks="";;
esac
check_total=0; check_pass=0; check_problems=""; checks_ok=no
if [ -n "$acceptance" ]; then
  [ "$acc_rc" = 0 ] || check_problems="$check_problems; acceptance script exit=$acc_rc"
  if [ -f "$out/acceptance.txt" ]; then
    check_eval=$(awk -v expect="$expected_checks" '
      BEGIN { n = split(expect, e, " "); for (i = 1; i <= n; i++) want[e[i]] = 1 }
      /^CHECK / {
        if ($0 ~ /^CHECK [0-9]+[a-z]?: (PASS|FAIL)$/ || $0 ~ /^CHECK [0-9]+[a-z]?: (PASS|FAIL) /) {
          id = $2; sub(/:$/, "", id); seen[id]++; if (seen[id] == 1) { ids[++k] = id; v[id] = $3 } else if ($3 != "PASS") v[id] = $3
        } else malformed++
      }
      END {
        for (i = 1; i <= k; i++) { id = ids[i]; total++; if (v[id] == "PASS" && seen[id] == 1) pass++
          if (seen[id] > 1) { bad++; p = p "; check " id " reported " seen[id] " times" }
          if (n > 0 && !(id in want)) { bad++; p = p "; unexpected check " id } }
        for (i = 1; i <= n; i++) if (!(e[i] in seen)) { bad++; p = p "; check " e[i] " missing" }
        if (malformed) { bad++; p = p "; " malformed " malformed CHECK line(s)" }
        if (total == 0) { bad++; p = p "; no CHECK lines" }
        if (n == 0) p = p "; INFO no expected check-ID set for this script"
        printf "%d %d %d %s\n", total + 0, pass + 0, bad + 0, p
      }' "$out/acceptance.txt")
    set -f; set -- $check_eval; set +f
    check_total=${1:-0}; check_pass=${2:-0}; check_bad=${3:-1}
    check_problems="$check_problems$(printf '%s\n' "$check_eval" | cut -d' ' -f4-)"
    [ "$check_pass" -eq "$check_total" ] || check_problems="$check_problems; $((check_total - check_pass)) check(s) not passed"
    [ "$acc_rc" = 0 ] && [ "$check_bad" -eq 0 ] && [ "$check_total" -gt 0 ] && [ "$check_pass" -eq "$check_total" ] && checks_ok=yes
  else
    check_problems="$check_problems; acceptance.txt missing"
  fi
else
  checks_ok=yes   # no acceptance script given: gates and snapshot only
fi
check_problems=${check_problems#; }

overall=FAIL
if [ "$verdict" = complete ] && [ -z "$gate_problems" ] && [ "$gate_pass" -eq "$gate_expected" ] && [ "$checks_ok" = yes ]; then overall=PASS; fi

# 5. Consolidated summary for independent review
{
  echo "Evidence summary — stage $stage — started $began, finished $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "HEAD $(git rev-parse --short HEAD); start $start; commits since start: $(git rev-list --count "$start"..HEAD)"
  cat "$out/verify.txt"
  echo
  echo "Gates ($gates): $gate_pass of $gate_expected expected gates passed${gate_problems:+ — PROBLEMS: $gate_problems}"
  grep '^GATE' "$out/gates.txt"
  grep -E '[0-9]+ (passed|failed)' "$out/gates.txt" | tail -n 1
  echo
  if [ -n "$acceptance" ]; then
    echo "Acceptance checks: $check_pass of $check_total passed; script exit=$acc_rc${check_problems:+ — $check_problems}"
    [ -f "$out/acceptance.txt" ] && grep -E '^(CHECK|VITEST|SUMMARY|  INFO|Manual)' "$out/acceptance.txt" \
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
  echo
  echo "OVERALL: $overall (snapshot $verdict; gates $gate_pass of $gate_expected expected$( [ -n "$gate_problems" ] && echo ", with problems"); acceptance evidence $( [ "$checks_ok" = yes ] && echo complete || echo 'incomplete or failing'))"
} > "$out/summary.txt" 2>&1
cat "$out/summary.txt"
[ "$overall" = PASS ]
