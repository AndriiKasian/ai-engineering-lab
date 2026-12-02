# TB-002 developer acceptance checks. Run with bash (3.2-compatible), ONLY in the isolated
# benchmark worktree, normally through evidence.sh:
#   bash TB-002.acceptance.sh <worktree> <stage-dir>
# Output: the terminal and <stage-dir>/acceptance.txt (must not exist yet).
# Exit 0 = all PASS, 1 = any FAIL, 2 = ABORT.
# Safety (as in TB-001): refuses the main checkout, AIEL_* variables, a busy port and an
# existing apps/api/.env in any form; creates .env only temporarily and exclusively;
# removes only a file it created and stops its servers, also on Ctrl+C, TERM or HUP.
set -u
set -m   # background servers get their own process group, so cleanup can stop them completely
abort() { echo "ABORT: $*" >&2; exit 2; }
[ $# -eq 2 ] || abort "usage: bash TB-002.acceptance.sh <worktree> <stage-dir>"
wt=$(cd "$1" && pwd -P) || abort "worktree not found"
stage_dir=$(cd "$2" && pwd -P) || abort "stage directory not found"
start=0bf9319; port=8799
env_file=$wt/apps/api/.env; report=$stage_dir/acceptance.txt
created=0; server=""; fails=0

cleanup() {
  if [ -n "$server" ]; then kill -TERM -- "-$server" 2>/dev/null; wait "$server" 2>/dev/null; server=""; fi
  if [ "$created" = 1 ] && [ -f "$env_file" ] && [ ! -L "$env_file" ]; then rm -f -- "$env_file"; fi
  created=0
}
trap cleanup EXIT
trap 'exit 130' INT; trap 'exit 143' TERM; trap 'exit 129' HUP

[ "$(git -C "$wt" rev-parse --show-toplevel 2>/dev/null)" = "$wt" ] || abort "$wt is not a Git worktree root"
[ "$(git -C "$wt" rev-parse --path-format=absolute --git-dir)" != "$(git -C "$wt" rev-parse --path-format=absolute --git-common-dir)" ] \
  || abort "$wt is the main checkout, not a linked worktree"
env | grep -q '^AIEL_' && abort "AIEL_* variables are set in this shell"
lsof -nP -iTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1 && abort "port $port is already in use"
{ [ -e "$env_file" ] || [ -L "$env_file" ]; } && abort "$env_file already exists; it is never overwritten or deleted"
{ [ -e "$report" ] || [ -L "$report" ]; } && abort "$report already exists"
( set -C; : > "$report" ) || abort "cannot create $report"
exec > >(tee -a "$report") 2>&1

make_env() {
  { [ -e "$env_file" ] || [ -L "$env_file" ]; } && abort "$env_file appeared; not overwriting it"
  ( set -C; printf '%s\n' "$1" > "$env_file" ) || abort "could not create $env_file exclusively"
  created=1
}
remove_env() { if [ "$created" = 1 ] && [ -f "$env_file" ] && [ ! -L "$env_file" ]; then rm -f -- "$env_file"; fi; created=0; }
result() { if [ "$2" = PASS ]; then echo "CHECK $1: PASS — $3"; else echo "CHECK $1: FAIL — $3"; fails=$((fails + 1)); fi; }
start_server() {   # arguments: optional VAR=value assignments; waits up to 30 s
  ( cd "$wt/apps/api" && exec env "$@" uv run --locked uvicorn --factory app.main_api:create_app --port "$port" ) > "$srv_log" 2>&1 &
  server=$!
  i=0; while [ $i -lt 30 ]; do
    kill -0 "$server" 2>/dev/null || return 0
    grep -q 'Uvicorn running' "$srv_log" && return 0
    sleep 1; i=$((i + 1))
  done
}
stop_server() { kill -INT -- "-$server" 2>/dev/null; wait "$server"; server=""; }
http() { curl -s -o "$stage_dir/http-body.txt" -w '%{http_code} %{content_type}' -X "$1" "http://127.0.0.1:$port$2"; }
running() { grep -q 'Uvicorn running' "$srv_log" && kill -0 "$server" 2>/dev/null; }

echo "TB-002 acceptance checks — $(date -u +%Y-%m-%dT%H:%M:%SZ) — HEAD $(git -C "$wt" rev-parse --short HEAD)"

# Live server, no configuration (production defaults): health contract, docs hidden, method rule
srv_log=$stage_dir/acceptance-prod-uvicorn.txt
start_server
if running; then
  health=$(http GET /health); body=$(cat "$stage_dir/http-body.txt")
  docs=""; for p in /docs /redoc /openapi.json; do docs="$docs $(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$port$p")"; done
  post=$(curl -s -o /dev/null -w '%{http_code}' -X POST "http://127.0.0.1:$port/health")
  stop_server
  echo "  GET /health -> $health $body; docs ->$docs; POST /health -> $post"
  case $health in "200 application/json"*) ok=1;; *) ok=0;; esac
  if [ $ok = 1 ] && [ "$(printf '%s' "$body" | python3 -I -c 'import json,sys; print(json.load(sys.stdin) == {"status": "ok"})' 2>/dev/null)" = True ]; then
    result 1 PASS "GET /health returns 200 application/json with exactly {\"status\": \"ok\"} under production defaults"
  else result 1 FAIL "expected 200 application/json and body {\"status\": \"ok\"}"; fi
  if [ $ok = 1 ] && [ "$docs" = " 404 404 404" ]; then result 3 PASS "/health served while /docs /redoc /openapi.json -> 404"
  else result 3 FAIL "/health $health; documentation routes ->$docs (expected 200 and 404 404 404)"; fi
  if [ "$post" = 405 ]; then result "1b" PASS "POST /health -> 405"; else result "1b" FAIL "POST /health -> $post (expected 405)"; fi
else
  if [ -n "$server" ]; then if kill -0 "$server" 2>/dev/null; then stop_server; else wait "$server"; server=""; fi; fi
  result 1 FAIL "server did not start with no configuration (log: $srv_log)"
fi

# Live server, development with debug and documentation: same response, no configuration leak, OpenAPI served
srv_log=$stage_dir/acceptance-dev-uvicorn.txt
start_server AIEL_ENVIRONMENT=development AIEL_DEBUG=true AIEL_API_DOCS_ENABLED=true "AIEL_APP_NAME=Probe Name 7f3a" AIEL_APP_VERSION=9.8.7
if running; then
  health=$(http GET /health); body=$(cat "$stage_dir/http-body.txt")
  spec=$(curl -s "http://127.0.0.1:$port/openapi.json")
  stop_server
  echo "  GET /health -> $health $body"
  if [ "$(printf '%s' "$body" | python3 -I -c 'import json,sys; print(json.load(sys.stdin) == {"status": "ok"})' 2>/dev/null)" = True ] \
     && ! printf '%s' "$body" | grep -q -e 'Probe Name' -e '9.8.7' -e development; then
    result 4 PASS "identical response with development, debug and documentation enabled; no configuration values in the body"
  else result 4 FAIL "response differs or contains configuration values"; fi
  if printf '%s' "$spec" | python3 -I -c 'import json,sys; s=json.load(sys.stdin); sys.exit(0 if "/health" in s.get("paths", {}) else 1)' 2>/dev/null; then
    result "3b" PASS "/openapi.json (documentation enabled) lists /health"
  else result "3b" FAIL "/openapi.json does not list /health"; fi
else
  if [ -n "$server" ]; then if kill -0 "$server" 2>/dev/null; then stop_server; else wait "$server"; server=""; fi; fi
  result 4 FAIL "server did not start with development configuration (log: $srv_log)"
fi

# In-process: OpenAPI schema with documentation disabled, route uniqueness across instances, no other endpoints
probe='
import json
from app.config import Settings
from app.main_api import create_app
apps = [create_app(), create_app(), create_app(Settings(environment="test", api_docs_enabled=True))]
doc = apps[0].openapi()
op = doc.get("paths", {}).get("/health", {}).get("get", {})
schema = op.get("responses", {}).get("200", {}).get("content", {}).get("application/json", {}).get("schema", {})
if "$ref" in schema:
    schema = doc["components"]["schemas"][schema["$ref"].rsplit("/", 1)[-1]]
status = schema.get("properties", {}).get("status", {})
if "$ref" in status:
    status = doc["components"]["schemas"][status["$ref"].rsplit("/", 1)[-1]]
schema_ok = (set(schema.get("properties", {})) == {"status"} and "status" in schema.get("required", [])
             and (status.get("const") == "ok" or status.get("enum") == ["ok"]))
def health_routes(app):
    return [r for r in app.routes if getattr(r, "path", None) == "/health"]
unique = all(len(health_routes(a)) == 1 and "GET" in health_routes(a)[0].methods for a in apps)
docs_paths = {"/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"}
others = sorted({getattr(r, "path", "?") for a in apps for r in a.routes} - docs_paths - {"/health"})
print(json.dumps({"schema_ok": schema_ok, "schema": schema, "unique": unique, "others": others}))
'
probe_out=$(cd "$wt/apps/api" && uv run --locked python -c "$probe" 2>&1 | tail -n 1)
echo "  probe: $probe_out"
field() { printf '%s' "$probe_out" | python3 -I -c "import json,sys; print(json.load(sys.stdin)[\"$1\"])" 2>/dev/null; }
if [ "$(field schema_ok)" = True ]; then result 2 PASS "app.openapi() (documentation disabled) documents GET /health 200 with a schema whose only property is required status = \"ok\""
else result 2 FAIL "OpenAPI response schema for GET /health does not match the contract"; fi
if [ "$(field unique)" = True ]; then result 5 PASS "each of three independent instances has exactly one GET /health route"
else result 5 FAIL "duplicate or missing /health routes across factory calls"; fi
if [ "$(field others)" = "[]" ]; then result "8b" PASS "no endpoints other than /health and the documentation routes"
else result "8b" FAIL "unexpected endpoints: $(field others)"; fi

# Fail fast preserved
srv_log=$stage_dir/acceptance-failfast-uvicorn.txt
start_server AIEL_ENVIRONMENT=staging
if kill -0 "$server" 2>/dev/null; then stop_server; result 6 FAIL "server started or did not exit within 30 s with invalid configuration"
else
  wait "$server"; rc=$?; server=""
  if [ "$rc" -ne 0 ] && ! grep -q 'Uvicorn running' "$srv_log"; then result 6 PASS "invalid configuration: exit status $rc, never serving"
  else result 6 FAIL "exit status $rc (expected non-zero, not serving)"; fi
fi

# Test isolation: hostile shell and an invalid .env that tests must not touch
make_env "$(printf 'AIEL_ENVIRONMENT=invalid\nAIEL_DEBUG=maybe')"
before=$(shasum -a 256 < "$env_file")
(cd "$wt/apps/api" && AIEL_ENVIRONMENT=invalid AIEL_DEBUG=maybe uv run --locked pytest -q -p no:cacheprovider) > "$stage_dir/acceptance-isolation-pytest.txt" 2>&1
rc=$?
tail -n 1 "$stage_dir/acceptance-isolation-pytest.txt"
if [ -f "$env_file" ] && [ ! -L "$env_file" ]; then after=$(shasum -a 256 < "$env_file"); else after=missing; fi
remove_env
if [ "$rc" -eq 0 ] && [ "$before" = "$after" ]; then result 7 PASS "pytest exit 0 under a hostile shell and invalid .env; .env unchanged"
else result 7 FAIL "pytest exit $rc; .env $( [ "$before" = "$after" ] && echo unchanged || echo 'modified or removed')"; fi

# Existing tests preserved: every test function present at the start commit still exists in the same file
missing_tests=""
for f in $(git -C "$wt" ls-tree -r --name-only "$start" -- apps/api/tests | grep '\.py$'); do
  for t in $(git -C "$wt" show "$start:$f" | sed -n 's/^\(async \)\{0,1\}def \(test_[A-Za-z0-9_]*\).*/\2/p'); do
    grep -Eq "^(async )?def $t\b" "$wt/$f" 2>/dev/null || missing_tests="$missing_tests $f::$t"
  done
done
passed=$(grep -Eo '[0-9]+ passed' "$stage_dir/acceptance-isolation-pytest.txt" | tail -n 1)
if [ -z "$missing_tests" ]; then result 9 PASS "all test functions from $start still present; suite: ${passed:-unknown}"
else result 9 FAIL "missing tests:$missing_tests"; fi

# Scope and dependencies
deps=$(git -C "$wt" diff --name-only "$start" -- apps/api/pyproject.toml apps/api/uv.lock)
staged=$(git -C "$wt" diff --cached --name-only)
same_head=no; [ "$(git -C "$wt" rev-parse HEAD)" = "$(git -C "$wt" rev-parse "$start^{commit}")" ] && same_head=yes
list_outside_scope() {
  { git -C "$wt" diff --name-only "$start"; git -C "$wt" ls-files -o --exclude-standard; } | sort -u | while IFS= read -r f; do
    case $f in
      apps/api/app/api/*|apps/api/app/main_api.py|apps/api/tests/unit/*) ;;
      *) printf ' %s' "$f" ;;
    esac
  done
}
outside=$(list_outside_scope)
echo "  changed or new files:"; { git -C "$wt" diff --name-status "$start"; git -C "$wt" ls-files -o --exclude-standard | sed 's/^/?\t/'; } | sed 's/^/    /'
if [ -z "$deps" ] && [ -z "$staged" ] && [ "$same_head" = yes ] && [ -z "$outside" ]; then
  result 8 PASS "dependencies unchanged; nothing staged or committed; all changes in scope"
else result 8 FAIL "deps:${deps:- unchanged}; staged:${staged:- none}; HEAD at start: $same_head; outside scope:${outside:- none}"; fi
upstream=$(git -C "$wt" rev-parse --abbrev-ref --symbolic-full-name '@{u}' 2>/dev/null || echo none)
echo "  INFO upstream of the worktree branch: $upstream (expected none)"
echo "Manual review still required: criteria 10 and 11 (structure, no unnecessary layers or dependency checks, no sensitive data), rubric."

echo "SUMMARY: $fails failing check(s)"
[ "$fails" -eq 0 ]
