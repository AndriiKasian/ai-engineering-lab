# TB-004 developer acceptance checks. Run with bash (3.2-compatible), ONLY in the isolated
# benchmark worktree, normally through evidence.sh (EVIDENCE_GATES=web):
#   bash TB-004.acceptance.sh <worktree> <stage-dir>
# Requires TB-004.acceptance.test.tsx next to this script, Node.js 24 and Corepack pnpm.
# Output: <stage-dir>/acceptance.txt (must not exist yet), copied to the terminal at exit.
# Exit 0 = all PASS, 1 = any FAIL, 2 = ABORT. Exactly one CHECK line per ID 01-20.
#
# Checks 01-13 run the frozen acceptance tests: the file is copied into
# apps/web/src/__tb004_acceptance__/ (which must not exist; created by this invocation),
# run with the worktree's own Vitest configuration and removed again, also on Ctrl+C,
# TERM or HUP. Cleanup removes only the copied file and that directory, and only if this
# invocation created it. A non-zero Vitest exit fails the overall acceptance verdict
# (a "VITEST: FAIL" line, counted as a failure, exit 1) even when every assertion passed;
# the per-check verdicts stay those of the assertions. The worktree status, the diff and the
# contents of untracked files are fingerprinted before and after; any difference fails
# check 18. Checks 14-20 are limited static checks (they are not comprehensive
# architecture or design enforcement). Missing, duplicate or malformed results are FAIL.
# Version 1.1 (fail-closed corrections before freeze).
set -u
abort() { echo "ABORT: $*" >&2; exit 2; }
[ $# -eq 2 ] || abort "usage: bash TB-004.acceptance.sh <worktree> <stage-dir>"
wt=$(cd "$1" && pwd -P) || abort "worktree not found"
stage_dir=$(cd "$2" && pwd -P) || abort "stage directory not found"
here=$(cd "$(dirname "$0")" && pwd -P)
test_src=$here/TB-004.acceptance.test.tsx
start=32b2ab7
inject_dir=$wt/apps/web/src/__tb004_acceptance__
report=$stage_dir/acceptance.txt
vitest_json=$stage_dir/acceptance-vitest.json
fails=0

[ -f "$test_src" ] || abort "TB-004.acceptance.test.tsx not found next to the script"
[ "$(git -C "$wt" rev-parse --show-toplevel 2>/dev/null)" = "$wt" ] || abort "$wt is not a Git worktree root"
[ "$(git -C "$wt" rev-parse --path-format=absolute --git-dir)" != "$(git -C "$wt" rev-parse --path-format=absolute --git-common-dir)" ] \
  || abort "$wt is the main checkout, not a linked worktree"
git -C "$wt" rev-parse --verify --quiet "$start^{commit}" >/dev/null || abort "start commit $start unknown"
env | grep -q '^AIEL_' && abort "AIEL_* variables are set in this shell"
case $(node --version 2>/dev/null) in v24.*) ;; *) abort "Node.js 24 required (found: $(node --version 2>/dev/null || echo none))";; esac
corepack pnpm --version >/dev/null 2>&1 || abort "corepack pnpm not available"
[ -e "$inject_dir" ] && abort "$inject_dir already exists"
{ [ -e "$report" ] || [ -L "$report" ]; } && abort "$report already exists"
( set -C; : > "$report" ) || abort "cannot create $report"
# Write the report synchronously (no asynchronous tee) and copy it to the terminal at exit.
exec 3>&1
exec >> "$report" 2>&1
created=0
cleanup_inject() {
  [ "$created" = 1 ] || return 0
  created=0
  rm -f "$inject_dir/acceptance.test.tsx"
  rmdir "$inject_dir" 2>/dev/null || echo "  WARN $inject_dir was not empty after the run; left in place"
}
trap 'cleanup_inject; cat "$report" >&3' EXIT
trap 'cleanup_inject; exit 2' INT TERM HUP

result() { if [ "$2" = PASS ]; then echo "CHECK $1: PASS — $3"; else echo "CHECK $1: FAIL — $3"; fails=$((fails + 1)); fi; }
# Status, diff against the start commit and the content hash of every untracked file.
fingerprint() {
  fp_dir=$(mktemp -d) || { echo ERROR; return; }
  if git -C "$wt" status --porcelain=v1 -uall > "$fp_dir/fp" \
     && git -C "$wt" diff --binary "$start" >> "$fp_dir/fp" \
     && git -C "$wt" ls-files -z -o --exclude-standard > "$fp_dir/untracked.lst0" \
     && (cd "$wt" && xargs -0 -r shasum -a 256 < "$fp_dir/untracked.lst0") >> "$fp_dir/fp"; then
    shasum -a 256 < "$fp_dir/fp" | cut -d' ' -f1
  else
    echo ERROR
  fi
  rm -f "$fp_dir/fp" "$fp_dir/untracked.lst0"; rmdir "$fp_dir"
}

echo "TB-004 acceptance checks — $(date -u +%Y-%m-%dT%H:%M:%SZ) — HEAD $(git -C "$wt" rev-parse --short HEAD) — Node $(node --version) — pnpm $(corepack pnpm --version)"
before=$(fingerprint)

# 01-13. Frozen acceptance tests (injected, run, removed)
mkdir "$inject_dir" || abort "cannot create $inject_dir"
created=1
cp "$test_src" "$inject_dir/acceptance.test.tsx" || abort "cannot inject acceptance tests"
t0=$(date +%s)
( cd "$wt/apps/web" && corepack pnpm exec vitest run src/__tb004_acceptance__ \
    --reporter=default --reporter=json --outputFile.json="$vitest_json" ) > "$stage_dir/acceptance-vitest.txt" 2>&1
vitest_rc=$?
cleanup_inject
t1=$(date +%s)
after=$(fingerprint)
echo "  INFO acceptance tests: vitest exit=$vitest_rc, $((t1 - t0)) s (output: acceptance-vitest.txt)"

python3 -I - "$vitest_json" <<'EOF' > "$stage_dir/acceptance-tests.txt"
import json, re, sys
names = {
  "01": "root redirect and direct Workspace navigation",
  "02": "Not Found inside the shell (unknown and unavailable feature URLs)",
  "03": "route configuration registers no feature routes",
  "04": "landmarks, single h1 and wordmark",
  "05": "primary navigation labels, order, single link and active Workspace state",
  "06": "unavailable entries marked 'Coming soon', aria-disabled and inert",
  "07": "keyboard: skip link first, tab order, unavailable entries never focused",
  "08": "sidebar toggle (aria-expanded, aria-controls) keeps accessible names when collapsed",
  "09": "mobile drawer: named dialog, navigation, focus trap, Escape, focus return",
  "10": "loading status during a real pending route navigation",
  "11": "honest Workspace empty state without controls",
  "12": "route-content errors (render and loader) inside the shell, no details",
  "13": "shell failure handled by the outer error boundary, no details",
}
results = {k: [] for k in names}
try:
    data = json.load(open(sys.argv[1]))
    for f in data.get("testResults", []):
        for a in f.get("assertionResults", []):
            m = re.search(r"CHECK (\d\d)", a.get("title", "") + " " + a.get("fullName", ""))
            if m and m.group(1) in results:
                results[m.group(1)].append(a.get("status"))
    error = None
except Exception as exc:
    error = type(exc).__name__
for k, label in names.items():
    st = results[k]
    if error:
        print(f"{k}\tFAIL\t{label} (no test results: {error})")
    elif not st:
        print(f"{k}\tFAIL\t{label} (test did not run)")
    elif all(s == "passed" for s in st):
        print(f"{k}\tPASS\t{label} ({len(st)} case(s))")
    else:
        print(f"{k}\tFAIL\t{label} ({st.count('passed')} of {len(st)} case(s) passed)")
EOF

# 14-20. Limited static checks
python3 -I - "$wt" "$start" <<'EOF' > "$stage_dir/acceptance-static.txt"
import os, re, subprocess, sys
wt, start = sys.argv[1], sys.argv[2]
src = os.path.join(wt, "apps/web/src")
def git(*a): return subprocess.run(["git", "-C", wt, *a], capture_output=True, text=True).stdout
files = []
for root, dirs, fs in os.walk(src):
    dirs[:] = [d for d in dirs if d != "__tb004_acceptance__"]
    files += [os.path.join(root, f) for f in fs]
rel = lambda p: os.path.relpath(p, wt)
read = lambda p: open(p, encoding="utf-8", errors="replace").read()
code = [p for p in files if p.endswith((".ts", ".tsx")) and not re.search(r"\.test\.tsx?$", p)]
css = "\n".join(read(p) for p in files if p.endswith(".css"))
def out(n, ok, msg): print(f"{n}\t{'PASS' if ok else 'FAIL'}\t{msg}")

colors = {"background": "#090E19", "sidebar": "#0E1422", "surface": "#131B2B",
  "surface-elevated": "#1A2335", "border": "#263145", "primary": "#6366F1",
  "accent": "#8B5CF6", "foreground": "#F1F5F9", "muted-foreground": "#94A3B8",
  "success": "#34D399", "warning": "#FBBF24", "destructive": "#F87171",
  "primary-strong": "#4F46E5", "primary-text": "#818CF8", "ring": "#818CF8",
  "accent-text": "#A78BFA", "input": "#64748B", "border-strong": "#64748B"}
missing = [n for n, v in colors.items()
           if not re.search(r"--" + re.escape(n) + r"\s*:\s*" + re.escape(v) + r"\s*[;}]", css, re.I)]
fonts = [f for f, pat in (("--font-sans/Inter Variable", r"--font-sans\s*:[^;]*Inter Variable"),
                          ("--font-mono/JetBrains Mono Variable", r"--font-mono\s*:[^;]*JetBrains Mono Variable"))
         if not re.search(pat, css)]
out("14", not missing and not fonts,
    "approved token values and font families defined in CSS" +
    (f" (missing: {', '.join(missing + fonts)})" if missing or fonts else ""))

theme = "\n".join(re.findall(r"@theme[^{]*\{([^}]*)\}", css))
unmapped = [n for n in colors if not re.search(r"--color-" + re.escape(n) + r"\s*:\s*var\(\s*--" + re.escape(n) + r"\s*\)", theme)]
out("15", bool(theme) and not unmapped,
    "tokens mapped to Tailwind/shadcn utilities in @theme (--color-<token>: var(--<token>))" +
    (f" (unmapped: {', '.join(unmapped)})" if unmapped else "") + ("" if theme else " (no @theme block)"))

palette = r"(?:slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose)"
raw_pat = re.compile(r"#[0-9a-fA-F]{3,8}\b|\[#|\b(?:rgb|rgba|hsl|hsla|oklch)\(|\b(?:bg|text|border|ring|outline|fill|stroke|from|via|to|divide|shadow|decoration|accent|caret)-" + palette + r"-\d{2,3}\b")
raw = sorted({rel(p) for p in code if raw_pat.search(read(p))})
out("16", not raw, "no raw colors or default-palette color utilities in components" + (f" (found in: {', '.join(raw)})" if raw else ""))

viol = []
for p in code:
    t = read(p)
    if os.sep + "shared" + os.sep in p:
        for spec in re.findall(r"""from\s+["']([^"']+)["']""", t):
            target = os.path.normpath(os.path.join(os.path.dirname(p), spec)) if spec.startswith(".") else spec
            if spec.startswith(("@/app", "@/features")) or (spec.startswith(".") and target.startswith((os.path.join(src, "app"), os.path.join(src, "features")))):
                viol.append(f"{rel(p)} imports {spec}")
    if re.search(r"\bfetch\s*\(", t):
        viol.append(f"{rel(p)} calls fetch(")
out("17", not viol, "limited boundary checks: shared/ imports no app/ or features/; no fetch()" + (f" ({'; '.join(viol)})" if viol else ""))

changed = [l.split("\t")[-1] for l in git("diff", "--name-status", start).splitlines() if l.strip()]
untracked = git("ls-files", "-o", "--exclude-standard").splitlines()
outside = sorted(p for p in changed + untracked if not p.startswith("apps/web/src/"))
existing = [t for t in ("apps/web/src/app/main.test.tsx", "apps/web/src/app/routes.test.tsx") if not os.path.isfile(os.path.join(wt, t))]
out("18", not outside and not existing,
    "scope: changes only under apps/web/src (dependencies, lockfile, toolchain unchanged); existing test files kept" +
    (f" (outside: {', '.join(outside)})" if outside else "") + (f" (missing: {', '.join(existing)})" if existing else ""))

fake = []
for p in code:
    t = read(p)
    if re.search(r"""(?:href|to)\s*=\s*\{?\s*["']#["']""", t): fake.append(f"{rel(p)}: '#' link")
    if re.search(r"\b(?:lorem|ipsum|dummy|fake|mock(?:ed)?\s+data)\b", t, re.I): fake.append(f"{rel(p)}: placeholder wording")
fake += [f"{rel(p)}: data file" for p in files if p.endswith(".json")]
out("19", not fake, "no '#' links, placeholder data wording or data files (limited)" + (f" ({'; '.join(fake)})" if fake else ""))

tests = sorted({p for p in changed + untracked if re.search(r"^apps/web/src/.*\.test\.tsx?$", p)})
out("20", bool(tests), "component tests added or changed under apps/web/src" + (f" ({', '.join(tests)})" if tests else " (none)"))
EOF

if [ "$before" != ERROR ] && [ "$before" = "$after" ] && [ ! -e "$inject_dir" ]; then
  trace=""
  echo "  INFO injection left no trace (worktree status, diff and untracked-file contents unchanged)"
else
  trace="acceptance-test injection changed the worktree or could not be verified (fingerprint before $before, after $after)"
fi

# Exactly one CHECK line per ID 01-20; missing, duplicate or malformed results are FAIL.
cat "$stage_dir/acceptance-tests.txt" "$stage_dir/acceptance-static.txt" > "$stage_dir/acceptance-results.tsv" 2>/dev/null
for n in 01 02 03 04 05 06 07 08 09 10 11 12 13 14 15 16 17 18 19 20; do
  count=$(grep -c "^$n	" "$stage_dir/acceptance-results.tsv" | tr -d ' ')
  line=$(grep "^$n	" "$stage_dir/acceptance-results.tsv" | head -n 1)
  verdict=$(printf '%s' "$line" | cut -f2); label=$(printf '%s' "$line" | cut -f3-)
  if [ "$count" != 1 ]; then result "$n" FAIL "no single result for this check (found $count)"; continue; fi
  case $verdict in PASS|FAIL) ;; *) result "$n" FAIL "malformed result: $line"; continue;; esac
  if [ "$n" = 18 ] && [ -n "$trace" ]; then verdict=FAIL; label="$label [$trace]"; fi
  result "$n" "$verdict" "$label"
done
if [ "$vitest_rc" -eq 0 ]; then
  echo "VITEST: PASS — acceptance test run exited 0"
else
  echo "VITEST: FAIL — acceptance test run exited $vitest_rc (see acceptance-vitest.txt); the overall acceptance verdict fails even if every check passed"
  fails=$((fails + 1))
fi

echo "Manual review still required: criteria M1-M8 (browser layout at 1440 and 390 px and the drawer-to-desktop transition, keyboard and visible focus, collapsed sidebar, visual quality against the UI Design Specification, actual contrast combinations, honest content, test quality, shell render error by fault injection in a disposable copy), rubric."
echo "SUMMARY: $fails failing check(s) or run verdict(s)"
[ "$fails" -eq 0 ]
