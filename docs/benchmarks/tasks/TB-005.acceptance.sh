# TB-005 developer acceptance checks. Run with bash (3.2-compatible), ONLY against the
# isolated benchmark worktree, normally through evidence.sh (EVIDENCE_GATES=full):
#   bash TB-005.acceptance.sh <worktree> <stage-dir>
# Requires TB-005.consumer.ts next to this script, macOS (/usr/bin/sandbox-exec),
# Node.js 24, Corepack pnpm and uv. Output: <stage-dir>/acceptance.txt (must not
# exist yet; copied to the terminal at exit) and <stage-dir>/acceptance-log.txt
# (every command with its output). Exit 0 = all PASS, 1 = any FAIL, 2 = ABORT or any
# TOOLING ERROR. Exactly one CHECK line per ID 01-18.
#
# The worktree is only read. Everything that runs the candidate's commands or changes
# files happens in a disposable copy (APFS clone, without Git metadata) in a temporary
# directory outside the worktree, which is deleted at exit. In the copy the uv
# environment is rebuilt, and a control proves that the copy's own backend code is
# imported. Candidate commands run with all network access denied by
# /usr/bin/sandbox-exec (benchmark verification only; macOS-only and deprecated by
# Apple; not a dependency of the project's commands).
#
# Candidate defects are reported as FAIL. When a control of the tooling itself fails
# (for example the reference export with an unchanged exporter, the copy's import
# control, or a probe compilation), the check reports "FAIL — TOOLING ERROR" and the
# script exits 2: that result is not a pass, and it is not attributed to the candidate.
# Checks 01, 02, 14, 17 and 18 contain limited static checks.
set -u
abort() { echo "ABORT: $*" >&2; exit 2; }
[ $# -eq 2 ] || abort "usage: bash TB-005.acceptance.sh <worktree> <stage-dir>"
wt=$(cd "$1" && pwd -P) || abort "worktree not found"
stage_dir=$(cd "$2" && pwd -P) || abort "stage directory not found"
here=$(cd "$(dirname "$0")" && pwd -P)
[ -f "$here/TB-005.consumer.ts" ] || abort "TB-005.consumer.ts not found next to the script"
[ "$(git -C "$wt" rev-parse --show-toplevel 2>/dev/null)" = "$wt" ] || abort "$wt is not a Git worktree root"
[ "$(git -C "$wt" rev-parse --path-format=absolute --git-dir)" != "$(git -C "$wt" rev-parse --path-format=absolute --git-common-dir)" ] \
  || abort "$wt is the main checkout, not a linked worktree"
git -C "$wt" rev-parse --verify --quiet "5ebac43^{commit}" >/dev/null || abort "start commit 5ebac43 unknown"
env | grep -q '^AIEL_' && abort "AIEL_* variables are set in this shell"
[ -x /usr/bin/sandbox-exec ] || abort "/usr/bin/sandbox-exec not available (macOS required)"
case $(node --version 2>/dev/null) in v24.*) ;; *) abort "Node.js 24 required (found: $(node --version 2>/dev/null || echo none))";; esac
corepack pnpm --version >/dev/null 2>&1 || abort "corepack pnpm not available"
command -v uv >/dev/null 2>&1 || abort "uv not available"
{ [ -e "$stage_dir/acceptance.txt" ] || [ -L "$stage_dir/acceptance.txt" ]; } && abort "$stage_dir/acceptance.txt already exists"

python3 -I - "$wt" "$stage_dir" "$here" <<'PYEOF'
import difflib, hashlib, json, os, re, shutil, subprocess, sys, tempfile, time

wt, stage, here = sys.argv[1], sys.argv[2], sys.argv[3]
START = "5ebac43"
SANDBOX = ["/usr/bin/sandbox-exec", "-p", "(version 1)(allow default)(deny network*)"]
PKG_REL = "packages/api-contract"
ART = {"openapi.json": f"{PKG_REL}/openapi.json", "schema.ts": f"{PKG_REL}/src/schema.ts"}
report = open(os.path.join(stage, "acceptance.txt"), "x", encoding="utf-8")
log = open(os.path.join(stage, "acceptance-log.txt"), "w", encoding="utf-8")
results: dict = {}
tooling_errors = 0
t_begin = time.time()

LABELS = {
    "01": "package manifest and public interface (type-only re-exports of paths, components, operations)",
    "02": "dependencies: exact generator, workspace TypeScript, narrow peer rule, workspace consumer, no client library",
    "03": "OpenAPI artifact equals the existing Python exporter's output",
    "04": "TypeScript artifact equals openapi-typescript 7.13.0 output for the fresh export",
    "05": "workspace consumer: valid /health usage compiles; invalid path, method, status and bodies rejected",
    "06": "contract:generate reproduces both artifacts byte for byte, idempotent, nothing else written",
    "07": "contract:check in sync: exit 0, no repository write, temporary files removed",
    "08": "stale OpenAPI artifact only: exit 1, named, nothing written",
    "09": "stale TypeScript artifact only: exit 1, named, nothing written",
    "10": "both artifacts stale: exit 1, both named",
    "11": "missing artifacts count as drift: exit 1, named, not recreated",
    "12": "backend contract change without regeneration: exit 1, both named",
    "13": "execution errors (unreadable artifact, missing generator, failing exporter): exit 2, cleanup",
    "14": "no runtime services: commands ran with network denied; no server, database or HTTP client use (limited)",
    "15": "backend unchanged; production documentation policy unchanged",
    "16": "package typecheck strict, includes its type test; the test detects each contract category",
    "17": "scope: only allowed files and the permitted edits; worktree untouched by the tooling",
    "18": "generated files owned by their generators: no formatter, clean whitespace, final newline",
}

def say(line):
    report.write(line + "\n"); report.flush()

def result(n, ok, detail="", tooling=False):
    global tooling_errors
    if n in results:
        return
    if tooling:
        tooling_errors += 1
        results[n] = ("FAIL", f"TOOLING ERROR: {LABELS[n]} ({detail})")
    else:
        results[n] = ("PASS" if ok else "FAIL", LABELS[n] + (f" ({detail})" if detail else ""))

def base_env(**extra):
    drop = ("AIEL_", "PG")
    names = {"VIRTUAL_ENV", "PYTHONDONTWRITEBYTECODE", "UV_OFFLINE", "UV_NO_SYNC", "UV_FROZEN",
             "UV_LOCKED", "UV_PROJECT_ENVIRONMENT", "PYTHONPATH", "NODE_OPTIONS"}
    env = {k: v for k, v in os.environ.items() if not k.startswith(drop) and k not in names}
    env.update(extra)
    return env

def run(cmd, cwd, env=None, sandbox=True, timeout=300):
    full = (SANDBOX + cmd) if sandbox else cmd
    t0 = time.time()
    try:
        p = subprocess.run(full, cwd=cwd, env=env or base_env(), capture_output=True,
                           text=True, timeout=timeout)
        rc, out = p.returncode, p.stdout + p.stderr
    except subprocess.TimeoutExpired:
        rc, out = 124, "TIMEOUT"
    except OSError as e:
        rc, out = 127, f"OSError: {e}"
    log.write(f"$ (cwd={cwd}{', sandbox' if sandbox else ''}) {' '.join(cmd)}\n  exit={rc} {time.time()-t0:.1f}s\n")
    log.write("".join("  | " + l + "\n" for l in out.splitlines()[-60:]))
    log.flush()
    return rc, out

def git(*args):
    return subprocess.run(["git", "-C", wt, *args], capture_output=True, text=True).stdout

def read(path, binary=False):
    try:
        with open(path, "rb" if binary else "r", **({} if binary else {"encoding": "utf-8"})) as f:
            return f.read()
    except OSError:
        return None

def load_json(path):
    try:
        return json.loads(read(path) or "")
    except ValueError:
        return None

def fingerprint():
    h = hashlib.sha256()
    h.update(git("status", "--porcelain=v1", "-uall").encode())
    h.update(subprocess.run(["git", "-C", wt, "diff", "--binary", START], capture_output=True).stdout)
    for p in sorted(git("ls-files", "-o", "--exclude-standard").splitlines()):
        h.update(p.encode()); h.update(read(os.path.join(wt, p), True) or b"<unreadable>")
    return h.hexdigest()

def snapshot(root):
    snap = {}
    for d, dirs, files in os.walk(root):
        for n in files + [x for x in dirs if os.path.islink(os.path.join(d, x))]:
            p = os.path.join(d, n); st = os.lstat(p)
            snap[os.path.relpath(p, root)] = (st.st_size, st.st_mtime_ns, st.st_mode)
    return snap

def changes(a, b):
    return sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))

before_fp = fingerprint()
committed = {k: read(os.path.join(wt, v), True) for k, v in ART.items()}
changed_paths = [l.split("\t")[-1] for l in git("diff", "--name-status", START).splitlines() if l.strip()]
untracked = git("ls-files", "-o", "--exclude-standard").splitlines()
api_changed = [p for p in changed_paths + untracked if p.startswith("apps/api/")]
say(f"TB-005 acceptance checks — {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} — HEAD "
    f"{git('rev-parse', '--short', 'HEAD').strip()} — Node {subprocess.run(['node','--version'],capture_output=True,text=True).stdout.strip()}")

tmp_root = None
crash = None

def run_checks():
    global tmp_root
    # ---------------------------------------------------------------- 01 (static)
    pkg_dir = os.path.join(wt, PKG_REL)
    pkg = load_json(os.path.join(pkg_dir, "package.json"))
    index = read(os.path.join(pkg_dir, "src", "index.ts"))
    problems = []
    if not isinstance(pkg, dict):
        problems.append("package.json missing or invalid")
    else:
        if pkg.get("name") != "@aiel/api-contract": problems.append("name")
        if pkg.get("private") is not True: problems.append("private")
        if pkg.get("type") != "module": problems.append("type")
        dot = (pkg.get("exports") or {}).get(".") if isinstance(pkg.get("exports"), dict) else None
        if not (isinstance(dot, dict) and dot.get("types") == "./src/index.ts"): problems.append('exports["."].types')
    if index is None:
        problems.append("src/index.ts missing")
    else:
        code = re.sub(r"/\*.*?\*/", "", index, flags=re.S)
        code = re.sub(r"//[^\n]*", "", code)
        stmts = [s.strip() for s in re.split(r";|\n(?=\s*export)", code) if s.strip()]
        names = set()
        for s in stmts:
            m = re.fullmatch(r'export\s+type\s*\{([\w\s,]+)\}\s*from\s*["\']\./schema(?:\.(?:ts|js))?["\']', s)
            if not m: problems.append(f"unexpected statement in index.ts: {s[:60]!r}"); continue
            names |= {x.strip() for x in m.group(1).split(",") if x.strip()}
        if names != {"paths", "components", "operations"}: problems.append(f"re-exported names {sorted(names)}")
    result("01", not problems, "; ".join(problems))

    # ---------------------------------------------------------------- copy preparation
    tmp_root = tempfile.mkdtemp(prefix="tb005-acceptance-")
    copy = os.path.join(tmp_root, "copy")
    copy_ok, copy_note = True, ""
    install_out, install_rc = "", None
    ref = {}
    try:
        rc, out = run(["cp", "-cR", wt, copy], cwd=tmp_root, sandbox=False)
        if rc != 0:
            shutil.rmtree(copy, ignore_errors=True)
            rc, out = run(["cp", "-R", wt, copy], cwd=tmp_root, sandbox=False)
        if rc != 0 or not os.path.isdir(copy):
            raise RuntimeError("cannot copy the worktree")
        os.remove(os.path.join(copy, ".git"))
        # pnpm: verify the lockfile and link the workspace offline (candidate defect if it fails).
        install_rc, install_out = run(["corepack", "pnpm", "install", "--frozen-lockfile", "--offline"], cwd=copy)
        # uv: rebuild the environment so that the copy's backend is installed, then prove it.
        rc, out = run(["uv", "sync", "--locked", "--offline"], cwd=os.path.join(copy, "apps/api"))
        if rc != 0:
            raise RuntimeError("uv sync in the copy failed")
        # Control: the copy imports its own backend both from apps/api (current directory
        # on sys.path) and from outside it (through the environment's editable install).
        probe = ["python", "-c", "import app, os; print(os.path.realpath(app.__file__))"]
        for cwd, cmd in ((os.path.join(copy, "apps/api"), ["uv", "run", "--locked", "--no-sync"] + probe),
                         (tmp_root, ["uv", "run", "--project", os.path.join(copy, "apps/api"), "--locked", "--no-sync"] + probe)):
            rc, out = run(cmd, cwd=cwd, env=base_env(PYTHONDONTWRITEBYTECODE="1"))
            lines = out.strip().splitlines()
            if rc != 0 or not lines or not lines[-1].startswith(os.path.realpath(copy) + os.sep):
                raise RuntimeError(f"the copy does not import its own backend from {cwd} ({out.strip()[-120:]})")
        for d, dirs, files in os.walk(os.path.join(copy, "apps/api")):
            for x in [x for x in dirs if x == "__pycache__"]:
                shutil.rmtree(os.path.join(d, x)); dirs.remove(x)
    except Exception as e:  # noqa: BLE001 — any failure here is a tooling failure
        copy_ok, copy_note = False, str(e)

    def ref_export(into):
        return run(["uv", "run", "--locked", "--no-sync", "python", "-m", "app.openapi_export", "--output", into],
                   cwd=os.path.join(copy, "apps/api"), env=base_env(PYTHONDONTWRITEBYTECODE="1"))

    generator = os.path.join(copy, PKG_REL, "node_modules", ".bin", "openapi-typescript")
    gen_version = (load_json(os.path.join(copy, PKG_REL, "node_modules", "openapi-typescript", "package.json")) or {}).get("version")
    ref_dir = os.path.join(tmp_root, "reference"); os.makedirs(ref_dir)
    ref_export_ok = ref_gen_ok = False
    if copy_ok:
        rc, out = ref_export(os.path.join(ref_dir, "openapi.json"))
        ref_export_ok = rc == 0 and b'"/health"' in (read(os.path.join(ref_dir, "openapi.json"), True) or b"")
        if os.path.exists(generator) and gen_version == "7.13.0":
            rc, out = run([generator, os.path.join(ref_dir, "openapi.json"), "-o", os.path.join(ref_dir, "schema.ts")],
                          cwd=os.path.join(copy, PKG_REL))
            ref_gen_ok = rc == 0 and ref_export_ok
    ref = {k: read(os.path.join(ref_dir, k), True) for k in ART}

    # ---------------------------------------------------------------- 02
    problems = []
    if isinstance(pkg, dict):
        dev = pkg.get("devDependencies") or {}
        if dev.get("openapi-typescript") != "7.13.0": problems.append(f"openapi-typescript {dev.get('openapi-typescript')!r} (exact 7.13.0 required)")
        if dev.get("typescript") != "~6.0.3": problems.append(f"typescript {dev.get('typescript')!r}")
        if set(dev) != {"openapi-typescript", "typescript"} or pkg.get("dependencies"): problems.append("other package dependencies")
    else:
        problems.append("package.json missing")
    if gen_version != "7.13.0": problems.append(f"installed generator {gen_version!r}")
    web = load_json(os.path.join(wt, "apps/web/package.json")) or {}
    if (web.get("dependencies") or {}).get("@aiel/api-contract") != "workspace:*": problems.append("apps/web workspace dependency")
    manifests = " ".join(read(os.path.join(wt, p)) or "" for p in ["package.json", "apps/web/package.json", f"{PKG_REL}/package.json", "pnpm-lock.yaml"])
    if re.search(r"openapi-fetch|openapi-typescript-helpers", manifests): problems.append("client library present")
    ws_old = subprocess.run(["git", "-C", wt, "show", f"{START}:pnpm-workspace.yaml"], capture_output=True, text=True).stdout.splitlines()
    ws_new = (read(os.path.join(wt, "pnpm-workspace.yaml")) or "").splitlines()
    norm = lambda l: re.sub(r"[\"'\s]", "", l)
    added = [norm(l) for l in difflib.ndiff(ws_old, ws_new) if l.startswith("+ ") and norm(l[2:])]
    removed = [l for l in difflib.ndiff(ws_old, ws_new) if l.startswith("- ")]
    added = [a[1:] for a in added]
    if added != ["peerDependencyRules:", "allowedVersions:", "openapi-typescript>typescript:6.0.3"] or removed:
        problems.append(f"pnpm-workspace.yaml change {added} (expected only the narrow peer rule)")
    if install_rc is None:
        problems.append("offline frozen install not run (copy failed)")
    elif install_rc != 0:
        problems.append("offline frozen install failed")
    elif re.search(r"openapi-typescript[^\n]*\n[^\n]*unmet peer|unmet peer typescript", install_out):
        problems.append("peer warning for openapi-typescript remains")
    result("02", not problems, "; ".join(problems))

    # ---------------------------------------------------------------- 03, 04
    if not copy_ok:
        result("03", False, copy_note, tooling=True); result("04", False, copy_note, tooling=True)
    else:
        if not ref_export_ok:
            if api_changed: result("03", False, "the exporter fails and apps/api was changed")
            else: result("03", False, "reference export failed with an unchanged exporter", tooling=True)
        else:
            result("03", committed["openapi.json"] == ref["openapi.json"],
                   "" if committed["openapi.json"] == ref["openapi.json"] else
                   ("packages/api-contract/openapi.json missing" if committed["openapi.json"] is None else "differs from the exporter output"))
        if gen_version != "7.13.0" or not os.path.exists(generator):
            result("04", False, "openapi-typescript 7.13.0 not installed in the package")
        elif not ref_export_ok:
            result("04", False, "no reference export", tooling=not api_changed)
        elif not ref_gen_ok:
            result("04", False, "reference generation failed", tooling=True)
        else:
            result("04", committed["schema.ts"] == ref["schema.ts"],
                   "" if committed["schema.ts"] == ref["schema.ts"] else
                   ("packages/api-contract/src/schema.ts missing" if committed["schema.ts"] is None else "differs from the generator output"))

    # ---------------------------------------------------------------- 05 consumer (in the copy)
    if not copy_ok:
        result("05", False, copy_note, tooling=True)
    else:
        cdir = os.path.join(copy, "apps/web/src/__tb005_acceptance__"); os.makedirs(cdir)
        with open(os.path.join(cdir, "probe.ts"), "w") as f: f.write("export const probe: number = 1;\n")
        shutil.copy(os.path.join(here, "TB-005.consumer.ts"), os.path.join(cdir, "consumer.ts"))
        for name in ("probe", "consumer"):
            with open(os.path.join(cdir, f"tsconfig.{name}.json"), "w") as f:
                json.dump({"extends": "../../tsconfig.app.json", "compilerOptions": {"noEmit": True},
                           "include": [f"{name}.ts"]}, f)
        tsc = os.path.join(copy, "apps/web/node_modules/.bin/tsc")
        rc, out = run([tsc, "-p", os.path.join(cdir, "tsconfig.probe.json")], cwd=os.path.join(copy, "apps/web"))
        if rc != 0:
            result("05", False, "probe compilation failed", tooling=True)
        else:
            rc, out = run([tsc, "-p", os.path.join(cdir, "tsconfig.consumer.json")], cwd=os.path.join(copy, "apps/web"))
            errs = sorted(set(re.findall(r"error (TS\d+)", out)))
            result("05", rc == 0, "" if rc == 0 else f"tsc exit {rc}: {', '.join(errs) or out.strip()[:120]}")
        shutil.rmtree(cdir)

    # ---------------------------------------------------------------- 06-13 scenarios (in the copy)
    def tmpdir_for(tag):
        d = os.path.join(tmp_root, "tmp-" + tag); os.makedirs(d); return d

    def candidate(script, tag):
        """Run a root script of the candidate in the copy with a dedicated TMPDIR.

        Node.js (compile cache) and uv (project lock file) create their own entries in
        TMPDIR. They are created first by no-op runs of the same tools, so that only
        entries left by the candidate's command count as leftovers.
        """
        t = tmpdir_for(tag)
        env = base_env(TMPDIR=t + os.sep)
        run(["corepack", "pnpm", "--version"], cwd=copy, env=env)
        run(["uv", "run", "--locked", "--no-sync", "python", "-c", "pass"],
            cwd=os.path.join(copy, "apps/api"), env=base_env(TMPDIR=t + os.sep, PYTHONDONTWRITEBYTECODE="1"))
        tool_managed = set(os.listdir(t))
        log.write(f"  TMPDIR tool-managed entries: {sorted(tool_managed)}\n")
        rc, out = run(["corepack", "pnpm", "run", script], cwd=copy, env=env)
        left = sorted(set(os.listdir(t)) - tool_managed)
        return rc, out, left

    cart = {k: os.path.join(copy, v) for k, v in ART.items()}

    def restore():
        for k, p in cart.items():
            if os.path.exists(p): os.chmod(p, 0o644)
            if committed[k] is None:
                if os.path.exists(p): os.remove(p)
            else:
                if read(p, True) != committed[k]:
                    with open(p, "wb") as f: f.write(committed[k])
        for k, p in cart.items():
            if read(p, True) != committed[k]:
                raise RuntimeError("cannot restore the copy's artifacts")

    def scenario(tag, mutate, expect_rc, names, undo=None, control=None):
        """Run contract:check on a mutated copy; return (problems, tooling error or None)."""
        if not copy_ok:
            return [], copy_note
        try:
            restore(); mutate()
            if control is not None:
                ok, why = control()
                if not ok:
                    return [], why
            s0 = snapshot(copy)
            rc, out, left = candidate("contract:check", tag)
            written = changes(s0, snapshot(copy))
        finally:
            if undo: undo()
            restore()
        probs = []
        if rc != expect_rc: probs.append(f"{tag}: exit {rc}, expected {expect_rc}")
        for nm in names:
            if nm not in out: probs.append(f"{tag}: {nm} not named")
        if written: probs.append(f"{tag}: repository writes: {', '.join(written[:4])}")
        if left: probs.append(f"{tag}: temporary files left: {', '.join(left[:3])}")
        return probs, None

    def check(n, *runs):
        if committed["openapi.json"] is None or committed["schema.ts"] is None:
            result(n, False, "generated artifacts are not committed"); return
        probs, tooling = [], None
        for args in runs:
            p, t = scenario(*args)
            if t:
                tooling = t; break
            probs += p
        if tooling: result(n, False, tooling, tooling=True)
        else: result(n, not probs, "; ".join(probs))

    # 06 generate
    if not copy_ok:
        result("06", False, copy_note, tooling=True)
    elif not ref_gen_ok:
        if api_changed or gen_version != "7.13.0": result("06", False, "no valid generator or exporter in the candidate")
        else: result("06", False, "reference generation unavailable", tooling=True)
    else:
        try:
            restore()
            for p in cart.values():
                if os.path.exists(p): os.remove(p)
            s0 = snapshot(copy)
            rc1, out1, left1 = candidate("contract:generate", "gen1")
            s1 = snapshot(copy)
            same1 = all(read(cart[k], True) == ref[k] for k in ART)
            rc2, out2, left2 = candidate("contract:generate", "gen2")
            s2 = snapshot(copy)
            same2 = all(read(cart[k], True) == ref[k] for k in ART)
            other = sorted(set(changes(s0, s1) + changes(s1, s2)) - set(ART.values()))
            probs = []
            if rc1 != 0 or rc2 != 0: probs.append(f"exit {rc1}/{rc2}")
            if not same1: probs.append("first run differs from the reference")
            if not same2: probs.append("second run differs from the reference")
            if other: probs.append(f"other files written: {', '.join(other[:4])}")
            if left1 or left2: probs.append("temporary files left")
            result("06", not probs, "; ".join(probs))
        finally:
            restore()

    def append(k, text):
        def f():
            with open(cart[k], "ab") as fh: fh.write(text)
        return f

    def remove(k):
        return lambda: os.remove(cart[k])

    check("07", ("sync", lambda: None, 0, []))
    check("08", ("stale-json", append("openapi.json", b"\n"), 1, ["openapi.json"]))
    check("09", ("stale-ts", append("schema.ts", b"// stale\n"), 1, ["schema.ts"]))
    check("10", ("stale-both", lambda: (append("openapi.json", b"\n")(), append("schema.ts", b"// stale\n")()), 1,
                 ["openapi.json", "schema.ts"]))
    if committed["openapi.json"] is None or committed["schema.ts"] is None:
        result("11", False, "generated artifacts are not committed")
    else:
        check("11", ("missing-json", remove("openapi.json"), 1, ["openapi.json"]),
                    ("missing-ts", remove("schema.ts"), 1, ["schema.ts"]))

    health = os.path.join(copy, "apps/api/app/api/health.py")
    health_src = read(health, True) if copy_ok else None
    def drift_backend():
        with open(health, "wb") as f:
            f.write(health_src.replace(b"Report that the API process is available.",
                                       b"Report that the API process is available (TB-005 drift)."))
    def undo_backend():
        with open(health, "wb") as f: f.write(health_src)
    def drift_control():
        out_path = os.path.join(tmp_root, "drift-control.json")
        rc, _ = ref_export(out_path)
        return (rc == 0 and b"TB-005 drift" in (read(out_path, True) or b""),
                "the copy's exporter does not reflect the copied backend change")
    if api_changed:
        result("12", False, "apps/api was changed (out of scope); backend drift scenario not applicable")
    else:
        check("12", ("backend", drift_backend, 1, ["openapi.json", "schema.ts"], undo_backend, drift_control))

    gen_link = os.path.join(copy, PKG_REL, "node_modules", "openapi-typescript")
    exporter = os.path.join(copy, "apps/api/app/openapi_export.py")
    exporter_src = read(exporter, True) if copy_ok else None
    def hide_gen(): os.rename(gen_link, gen_link + ".hidden")
    def show_gen():
        if os.path.lexists(gen_link + ".hidden"): os.rename(gen_link + ".hidden", gen_link)
    def break_exporter():
        with open(exporter, "wb") as f: f.write(b'raise RuntimeError("TB-005 injected exporter failure")\n' + exporter_src)
    def fix_exporter():
        with open(exporter, "wb") as f: f.write(exporter_src)
    def readable_again():
        if os.path.exists(cart["schema.ts"]): os.chmod(cart["schema.ts"], 0o644)
    if committed["schema.ts"] is None or not os.path.lexists(gen_link) if copy_ok else False:
        result("13", False, "artifacts or generator missing")
    else:
        check("13", ("unreadable", lambda: os.chmod(cart["schema.ts"], 0), 2, [], readable_again),
                    ("no-generator", hide_gen, 2, [], show_gen,
                     lambda: (os.path.lexists(gen_link + ".hidden"), "generator link not found")),
                    ("exporter-fails", break_exporter, 2, [], fix_exporter))

    # ---------------------------------------------------------------- 14 (static + sandbox)
    texts = []
    for d, dirs, files in os.walk(os.path.join(wt, "scripts")):
        texts += [read(os.path.join(d, f)) or "" for f in files]
    if isinstance(pkg, dict): texts.append(json.dumps(pkg.get("scripts") or {}))
    root_pkg = load_json(os.path.join(wt, "package.json")) or {}
    texts.append(json.dumps(root_pkg.get("scripts") or {}))
    pat = re.compile(r"uvicorn|docker|createServer|\.listen\(|\bfetch\(|\bcurl\b|\bwget\b|\bpsql\b|net\.connect|http\.request|https\.request|serve\b")
    hits = sorted({m.group(0) for t in texts for m in pat.finditer(t)})
    ran = results.get("06", ("FAIL",))[0] == "PASS" and results.get("07", ("FAIL",))[0] == "PASS"
    upstream_tooling = [n for n in ("06", "07") if results.get(n, ("", ""))[1].startswith("TOOLING ERROR")]
    if upstream_tooling:
        result("14", False, f"depends on {', '.join(upstream_tooling)}, which had a tooling error", tooling=True)
    result("14", not hits and ran, "; ".join(([f"patterns: {', '.join(hits)}"] if hits else []) +
                                             ([] if ran else ["generate and check not demonstrated with network denied (06, 07)"])))

    # ---------------------------------------------------------------- 15
    if api_changed:
        result("15", False, f"apps/api changed: {', '.join(api_changed[:4])}")
    elif not copy_ok:
        result("15", False, copy_note, tooling=True)
    else:
        rc, out = run(["uv", "run", "--locked", "--no-sync", "python", "-c",
                       "from app.main_api import create_app; a = create_app(); "
                       "print('POLICY', a.openapi_url, a.docs_url, a.redoc_url)"],
                      cwd=os.path.join(copy, "apps/api"), env=base_env(PYTHONDONTWRITEBYTECODE="1"))
        if rc != 0: result("15", False, "could not build the default application", tooling=True)
        else: result("15", "POLICY None None None" in out, "" if "POLICY None None None" in out else out.strip()[-120:])

    # ---------------------------------------------------------------- 16 type-test quality (in the copy)
    def mutate_schema(kind, text):
        if kind == "path":
            return text.replace("export interface paths {\n", "export interface paths {\n    [path: string]: any;\n", 1)
        if kind == "method":
            head, sep, tail = text.partition("export type webhooks")
            new = re.sub(r"(\n\s+)(put|post|delete|options|head|patch|trace)\?: never;",
                         r'\1\2: operations["get_health_health_get"];', head)
            return new + sep + tail if new != head else text
        if kind == "status":
            return text.replace("        responses: {\n            /** @description Successful Response */",
                                "        responses: {\n            [status: number]: { headers: { [name: string]: unknown }; "
                                "content: { \"application/json\": unknown } };\n            /** @description Successful Response */", 1)
        if kind == "body":
            return re.sub(r"HealthResponse: \{.*?\n        \};", "HealthResponse: any;", text, count=1, flags=re.S)
        if kind == "positive":
            return text.replace('status: "ok";', 'status: "up";', 1)
        return text

    if not copy_ok:
        result("16", False, copy_note, tooling=True)
    else:
        probs, tooling = [], None
        pdir = os.path.join(copy, PKG_REL)
        ptsc = os.path.join(pdir, "node_modules/.bin/tsc")
        cfg = os.path.join(pdir, "tsconfig.json")
        try:
            restore()
            if not (os.path.exists(ptsc) and os.path.exists(cfg)):
                probs.append("package TypeScript or tsconfig.json missing")
            else:
                rc, out = run([ptsc, "-p", cfg, "--showConfig"], cwd=pdir)
                try:
                    strict = json.loads(out[out.index("{"):]).get("compilerOptions", {}).get("strict") is True
                except ValueError:
                    strict = False
                if not strict: probs.append("strict not enabled")
                rc, out = run([ptsc, "-p", cfg, "--listFilesOnly"], cwd=pdir)
                files = [os.path.realpath(l.strip()) for l in out.splitlines() if l.strip()]
                own = [f for f in files if f.startswith(os.path.realpath(pdir) + os.sep) and "node_modules" not in f]
                rel = {os.path.relpath(f, os.path.realpath(pdir)) for f in own}
                tests = [f for f in own if os.path.relpath(f, os.path.realpath(pdir)) not in ("src/index.ts", "src/schema.ts")
                         and "@ts-expect-error" in (read(f) or "")]
                if not {"src/index.ts", "src/schema.ts"} <= rel: probs.append("index.ts or schema.ts not included")
                if not tests: probs.append("no included type test with @ts-expect-error")
                rc, out = run(["corepack", "pnpm", "--filter", "@aiel/api-contract", "--fail-if-no-match", "run", "typecheck"], cwd=copy)
                if rc != 0: probs.append("package typecheck fails")
                if not ref_gen_ok:
                    tooling = "no reference schema for the mutation checks"
                elif not probs:
                    mdir = os.path.join(tmp_root, "mutations"); os.makedirs(mdir)
                    wtsc = os.path.join(copy, "apps/web/node_modules/.bin/tsc")
                    base = ref["schema.ts"].decode()
                    for kind in ("path", "method", "status", "body", "positive"):
                        mutated = mutate_schema(kind, base)
                        if mutated == base:
                            tooling = f"mutation {kind} not applicable"; break
                        with open(os.path.join(mdir, "schema.ts"), "w") as f: f.write(mutated)
                        with open(os.path.join(mdir, "tsconfig.json"), "w") as f:
                            json.dump({"compilerOptions": {"strict": True, "noEmit": True, "target": "ES2023",
                                                           "module": "ESNext", "moduleResolution": "bundler"},
                                       "files": ["schema.ts"]}, f)
                        rc, out = run([wtsc, "-p", os.path.join(mdir, "tsconfig.json")], cwd=mdir)
                        if rc != 0:
                            tooling = f"mutated schema ({kind}) does not compile on its own"; break
                        with open(cart["schema.ts"], "w") as f: f.write(mutated)
                        rc, out = run(["corepack", "pnpm", "--filter", "@aiel/api-contract", "--fail-if-no-match", "run", "typecheck"], cwd=copy)
                        codes = set(re.findall(r"error (TS\d+)", out))
                        restore()
                        if kind == "positive":
                            if rc == 0 or not (codes - {"TS2578"}): probs.append("valid /health usage not tested")
                        elif rc == 0 or "TS2578" not in codes:
                            probs.append(f"{kind} case not detected by the type test")
        finally:
            restore()
        if tooling: result("16", False, tooling, tooling=True)
        else: result("16", not probs, "; ".join(probs))

    # ---------------------------------------------------------------- 17 scope
    allowed = re.compile(r"^(packages/api-contract/|scripts/|package\.json$|pnpm-workspace\.yaml$|pnpm-lock\.yaml$|apps/web/package\.json$)")
    outside = sorted(p for p in changed_paths + untracked if not allowed.match(p))
    probs = [f"outside the scope: {', '.join(outside[:6])}"] if outside else []
    old_root = json.loads(subprocess.run(["git", "-C", wt, "show", f"{START}:package.json"], capture_output=True, text=True).stdout)
    if {k: v for k, v in root_pkg.items() if k != "scripts"} != {k: v for k, v in old_root.items() if k != "scripts"}:
        probs.append("root package.json changed outside scripts")
    if set((root_pkg.get("scripts") or {})) - set(old_root.get("scripts") or {}) != {"contract:generate", "contract:check"}:
        probs.append(f"root scripts {sorted((root_pkg.get('scripts') or {}).keys())}")
    old_web = json.loads(subprocess.run(["git", "-C", wt, "show", f"{START}:apps/web/package.json"], capture_output=True, text=True).stdout)
    new_deps = dict((web.get("dependencies") or {})); new_deps.pop("@aiel/api-contract", None)
    if {k: v for k, v in web.items() if k != "dependencies"} != {k: v for k, v in old_web.items() if k != "dependencies"} \
            or new_deps != old_web.get("dependencies"):
        probs.append("apps/web/package.json changed beyond the workspace dependency")
    if removed: probs.append("pnpm-workspace.yaml lines removed or changed")
    result("17", not probs, "; ".join(probs))

    # ---------------------------------------------------------------- 18 formatting ownership
    probs = []
    for k, v in ART.items():
        data = committed[k]
        if data is None: probs.append(f"{k} missing"); continue
        t = data.decode("utf-8", "replace")
        if not t.endswith("\n") or t.endswith("\n\n"): probs.append(f"{k} final newline")
        if "\r" in t or any(l != l.rstrip() for l in t.split("\n")): probs.append(f"{k} whitespace")
    fmt = []
    for d, dirs, files in os.walk(pkg_dir):
        dirs[:] = [x for x in dirs if x != "node_modules"]
        fmt += [f for f in files if re.match(r"^(\.prettierrc.*|prettier\.config\..*|\.prettierignore|\.eslintrc.*|eslint\.config\..*|biome\.json.*|\.editorconfig)$", f)]
    if fmt: probs.append(f"formatter configuration in the package: {', '.join(fmt)}")
    scripts_text = json.dumps((pkg or {}).get("scripts") or {}) + json.dumps(root_pkg.get("scripts") or {})
    if isinstance(pkg, dict) and any(k in pkg for k in ("prettier", "eslintConfig")): probs.append("formatter settings in package.json")
    if re.search(r"prettier|eslint|biome", scripts_text): probs.append("a script runs a formatter or linter")
    result("18", not probs, "; ".join(probs))


try:
    run_checks()
except Exception:  # noqa: BLE001 — a crash of the tooling is a tooling error
    import traceback
    crash = traceback.format_exc().strip().splitlines()[-1]
    log.write("TOOLING CRASH\n" + traceback.format_exc())
if tmp_root:
    shutil.rmtree(tmp_root, ignore_errors=True)

# ---------------------------------------------------------------- finish
shutil.rmtree(tmp_root, ignore_errors=True)
if fingerprint() != before_fp:
    results.pop("17", None); result("17", False, "the worktree changed during the acceptance run", tooling=True)
fails = 0
for n in sorted(LABELS):
    if n not in results:
        result(n, False, f"tooling crashed: {crash}" if crash else "no result", tooling=True)
    verdict, label = results[n]
    fails += verdict != "PASS"
    say(f"CHECK {n}: {verdict} — {label}")
say(f"  INFO acceptance run {time.time() - t_begin:.0f} s; temporary copy removed; worktree fingerprint unchanged"
    if fingerprint() == before_fp else "  INFO worktree fingerprint changed")
say("Manual review still required: one consolidated review (R1) and the rubric; see TB-005.md.")
say(f"SUMMARY: {fails} failing check(s), {tooling_errors} tooling error(s)")
report.close(); log.close()
print(open(os.path.join(stage, "acceptance.txt"), encoding="utf-8").read(), end="")
sys.exit(2 if tooling_errors else (1 if fails else 0))
PYEOF
