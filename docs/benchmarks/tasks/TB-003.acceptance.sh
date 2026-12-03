# TB-003 developer acceptance checks. Run with bash (3.2-compatible), ONLY in the isolated
# benchmark worktree, normally through evidence.sh:
#   bash TB-003.acceptance.sh <worktree> <stage-dir>
# Output: the terminal and <stage-dir>/acceptance.txt (must not exist yet).
# Exit 0 = all PASS, 1 = any FAIL, 2 = ABORT.
# Safety: refuses the main checkout and shells with AIEL_*, POSTGRES_* or COMPOSE_* variables;
# uses its own Compose project name, a free local port and synthetic credentials from env files
# in <stage-dir>; never writes into the worktree; removes only its own project's containers,
# network and volumes (docker compose down -v), also on Ctrl+C, TERM or HUP.
set -u
abort() { echo "ABORT: $*" >&2; exit 2; }
[ $# -eq 2 ] || abort "usage: bash TB-003.acceptance.sh <worktree> <stage-dir>"
wt=$(cd "$1" && pwd -P) || abort "worktree not found"
stage_dir=$(cd "$2" && pwd -P) || abort "stage directory not found"
start=d9582ff
image='pgvector/pgvector:0.8.7-pg18-trixie@sha256:ab49524d18df7200b74ac9a475e1db6297fc1eb57da4c214c63d10ecc4b754fa'
compose_file=$wt/infra/compose.yaml; verify_sql=$wt/infra/postgres/verify.sql; example=$wt/infra/.env.example
report=$stage_dir/acceptance.txt
proj="tb003-check-$(date +%s)-$$"
db_user=tb003_admin; db_name=tb003_db; db_password="Synthetic-TB003-$$-pw"
fails=0; started=0

[ "$(git -C "$wt" rev-parse --show-toplevel 2>/dev/null)" = "$wt" ] || abort "$wt is not a Git worktree root"
[ "$(git -C "$wt" rev-parse --path-format=absolute --git-dir)" != "$(git -C "$wt" rev-parse --path-format=absolute --git-common-dir)" ] \
  || abort "$wt is the main checkout, not a linked worktree"
env | grep -Eq '^(AIEL_|POSTGRES_|COMPOSE_)' && abort "AIEL_*, POSTGRES_* or COMPOSE_* variables are set in this shell"
docker info >/dev/null 2>&1 || abort "Docker daemon not reachable"
docker compose version >/dev/null 2>&1 || abort "docker compose not available"
port=""; p=56400
while [ $p -le 56499 ]; do lsof -nP -iTCP:"$p" -sTCP:LISTEN >/dev/null 2>&1 || { port=$p; break; }; p=$((p + 1)); done
[ -n "$port" ] || abort "no free port in 56400-56499"
{ [ -e "$report" ] || [ -L "$report" ]; } && abort "$report already exists"
( set -C; : > "$report" ) || abort "cannot create $report"
exec > >(tee -a "$report") 2>&1

env_full=$stage_dir/acceptance-compose.env; env_nopw=$stage_dir/acceptance-compose-nopw.env; env_noport=$stage_dir/acceptance-compose-noport.env
printf 'POSTGRES_USER=%s\nPOSTGRES_PASSWORD=%s\nPOSTGRES_DB=%s\nPOSTGRES_PORT=%s\n' "$db_user" "$db_password" "$db_name" "$port" > "$env_full"
printf 'POSTGRES_USER=%s\nPOSTGRES_DB=%s\nPOSTGRES_PORT=%s\n' "$db_user" "$db_name" "$port" > "$env_nopw"
printf 'POSTGRES_USER=%s\nPOSTGRES_PASSWORD=%s\nPOSTGRES_DB=%s\n' "$db_user" "$db_password" "$db_name" > "$env_noport"

dc() { docker compose -f "$compose_file" -p "$proj" --env-file "$env_full" "$@"; }
sql() { dc exec -T postgres psql -X -q -v ON_ERROR_STOP=1 -U "$db_user" -d "$db_name" -At -c "$1" 2>&1; }
labelled() { docker "$1" ls -q $2 --filter "label=com.docker.compose.project=$proj" 2>/dev/null; }
cleanup() {
  if [ "$started" = 1 ]; then dc down -v --remove-orphans >/dev/null 2>&1; started=0; fi
  rm -f -- "$env_full" "$env_nopw" "$env_noport"
}
trap cleanup EXIT
trap 'exit 130' INT; trap 'exit 143' TERM; trap 'exit 129' HUP
result() { if [ "$2" = PASS ]; then echo "CHECK $1: PASS — $3"; else echo "CHECK $1: FAIL — $3"; fails=$((fails + 1)); fi; }
# Reads `docker compose config --format json` on stdin; prints only derived facts, never values.
inspect_config() {
  python3 -I -c '
import json, sys
c = json.load(sys.stdin); want_image, want_port = sys.argv[1], sys.argv[2]
services = c.get("services", {}); pg = services.get("postgres", {})
ports = [p for s in services.values() for p in s.get("ports", [])]
hc = pg.get("healthcheck", {}); test = hc.get("test") or []
vols = [v for v in pg.get("volumes", []) if v.get("type") == "volume"]
named = [v for v in vols if v.get("source") in c.get("volumes", {}) and not c["volumes"][v["source"]].get("external")]
facts = {
  "services": sorted(services),
  "image_pinned": pg.get("image") == want_image,
  "healthcheck": bool(test) and test[0] != "NONE" and not hc.get("disable", False),
  "ports_local": bool(ports) and all(p.get("host_ip") == "127.0.0.1" for p in ports),
  "port_published": any(p.get("target") == 5432 and str(p.get("published")) == want_port for p in ports),
  "named_volume": bool(named),
}
print(json.dumps(facts))' "$@"
}
fact() { printf '%s' "$1" | python3 -I -c "import json,sys; print(json.dumps(json.load(sys.stdin)[\"$2\"]))" 2>/dev/null; }

echo "TB-003 acceptance checks — $(date -u +%Y-%m-%dT%H:%M:%SZ) — HEAD $(git -C "$wt" rev-parse --short HEAD) — project $proj, port $port"

# 1-2. Static configuration (rendered by Compose with synthetic values)
facts=""; facts_default=""
if [ -f "$compose_file" ]; then
  facts=$(dc config --format json 2>"$stage_dir/acceptance-config.err" | inspect_config "$image" "$port")
  facts_default=$(docker compose -f "$compose_file" -p "$proj" --env-file "$env_noport" config --format json 2>/dev/null | inspect_config "$image" 55432)
fi
echo "  config facts: ${facts:-none}; with POSTGRES_PORT unset: ${facts_default:-none}"
if [ -n "$facts" ] && [ "$(fact "$facts" services)" = '["postgres"]' ] && [ "$(fact "$facts" image_pinned)" = true ] \
   && [ "$(fact "$facts" healthcheck)" = true ] && [ "$(fact "$facts" named_volume)" = true ]; then
  result 1 PASS "infra/compose.yaml valid; single service postgres; pinned image; health check; named volume"
else result 1 FAIL "expected infra/compose.yaml with only service postgres, image $image, a health check and a named volume (see config facts)"; fi
if [ -n "$facts" ] && [ "$(fact "$facts" ports_local)" = true ] && [ "$(fact "$facts" port_published)" = true ] \
   && [ "$(fact "$facts_default" ports_local)" = true ] && [ "$(fact "$facts_default" port_published)" = true ]; then
  result 2 PASS "every published port bound to 127.0.0.1; POSTGRES_PORT honored, default 55432"
else result 2 FAIL "published ports must bind 127.0.0.1 only, use POSTGRES_PORT and default to 55432"; fi

# 3. No committed or default credentials
nopw_err=$(docker compose -f "$compose_file" -p "$proj" --env-file "$env_nopw" config 2>&1 >/dev/null); nopw_rc=$?
if [ -f "$example" ]; then ex_err=$(docker compose -f "$compose_file" -p "$proj" --env-file "$example" config 2>&1 >/dev/null); ex_rc=$?
else ex_err="infra/.env.example missing"; ex_rc=0; fi
env_files=$({ git -C "$wt" ls-files; git -C "$wt" ls-files -o --exclude-standard; } | grep -E '(^|/)\.env($|\.)|\.env$' | grep -vE '\.example$')
echo "  without POSTGRES_PASSWORD: exit $nopw_rc; with infra/.env.example: exit $ex_rc; non-example .env files visible to Git: ${env_files:-none}"
if [ "$nopw_rc" -ne 0 ] && printf '%s' "$nopw_err" | grep -q POSTGRES_PASSWORD \
   && [ "$ex_rc" -ne 0 ] && printf '%s' "$ex_err" | grep -q POSTGRES_PASSWORD && [ -z "$env_files" ]; then
  result 3 PASS "configuration refused without POSTGRES_PASSWORD and with infra/.env.example; no .env file tracked or unignored"
else result 3 FAIL "a default or example password is accepted, infra/.env.example is missing, or a .env file is visible to Git"; fi

# 4-6. Fresh start: health, local port, extension, minimal state
up_rc=1
if [ -f "$compose_file" ]; then
  started=1; t0=$(date +%s)
  dc up -d --wait --wait-timeout 180 > "$stage_dir/acceptance-up.txt" 2>&1 < /dev/null; up_rc=$?
  echo "  docker compose up --wait: exit $up_rc after $(( $(date +%s) - t0 )) s"
fi
cid=$( [ "$started" = 1 ] && dc ps -q postgres 2>/dev/null )
health=$( [ -n "$cid" ] && docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$cid" 2>/dev/null )
if [ "$up_rc" -eq 0 ] && [ "$health" = healthy ]; then result 4 PASS "fresh volume starts and reports healthy"
else result 4 FAIL "up --wait exit $up_rc, health ${health:-unknown} (log: acceptance-up.txt)"; fi
bindings=$( [ -n "$cid" ] && docker port "$cid" 2>/dev/null | sed 's/.* -> //' | tr '\n' ' ' )
reach=no; (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null && reach=yes
echo "  port bindings: ${bindings:-none}; 127.0.0.1:$port reachable: $reach"
if [ "$reach" = yes ] && [ -n "$bindings" ] && ! printf '%s' "$bindings" | tr ' ' '\n' | grep . | grep -vq '^127\.0\.0\.1:'; then
  result 5 PASS "running service reachable on 127.0.0.1:$port only"
else result 5 FAIL "service not reachable on 127.0.0.1:$port or bound to another address"; fi
if [ "$health" = healthy ]; then
  ext=$(sql "SELECT extversion FROM pg_extension WHERE extname = 'vector'")
  ver=$(sql "SHOW server_version_num")
  roles=$(sql "SELECT count(*) FROM pg_roles WHERE rolname NOT LIKE 'pg\_%'")
  rels=$(sql "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg\_toast%'")
  dbs=$(sql "SELECT string_agg(datname, ',' ORDER BY datname) FROM pg_database WHERE datname NOT IN ('postgres', 'template0', 'template1')")
else ext=""; ver=""; roles=""; rels=""; dbs=""; fi
echo "  vector extension: ${ext:-absent}; server_version_num: ${ver:-unknown}; non-system roles: ${roles:-?}; user relations: ${rels:-?}; databases: ${dbs:-?}"
case $ver in 18[0-9][0-9][0-9][0-9]) v18=yes;; *) v18=no;; esac
if [ "$ext" = 0.8.7 ] && [ "$v18" = yes ]; then result 6 PASS "pgvector 0.8.7 installed in $db_name on PostgreSQL 18 at first start"
else result 6 FAIL "expected extension vector 0.8.7 in POSTGRES_DB on PostgreSQL 18"; fi
if [ "$roles" = 1 ] && [ "$rels" = 0 ] && [ "$dbs" = "$db_name" ]; then
  result 7 PASS "only the bootstrap role, only POSTGRES_DB, no tables or other relations"
else result 7 FAIL "expected 1 non-system role, 0 user relations and only database $db_name"; fi

# 8. Verification script on the running stack, leaving nothing behind
if [ "$health" = healthy ] && [ -f "$verify_sql" ]; then
  dc exec -T postgres psql -X -v ON_ERROR_STOP=1 -U "$db_user" -d "$db_name" -f - < "$verify_sql" > "$stage_dir/acceptance-verify.txt" 2>&1; vrc=$?
  rels_after=$(sql "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg\_toast%'")
else vrc=none; rels_after=""; fi
echo "  verify.sql: exit $vrc; user relations afterwards: ${rels_after:-?}"
if [ "$vrc" = 0 ] && [ "$rels_after" = 0 ]; then result 8 PASS "infra/postgres/verify.sql succeeds and leaves no relations"
else result 8 FAIL "infra/postgres/verify.sql missing, failing or leaving relations (log: acceptance-verify.txt)"; fi

# 9. Persistence across down/up (named volume kept, no re-initialization needed)
probe=""; vol_kept=""; up2_rc=""
if [ "$health" = healthy ]; then
  sql "CREATE TABLE tb003_probe (marker text); INSERT INTO tb003_probe VALUES ('persisted-7f3a')" >/dev/null
  dc down > "$stage_dir/acceptance-down.txt" 2>&1
  vol_kept=$(labelled volume "")
  dc up -d --wait --wait-timeout 180 >> "$stage_dir/acceptance-up.txt" 2>&1 < /dev/null; up2_rc=$?
  probe=$(sql "SELECT marker FROM tb003_probe")
  ext2=$(sql "SELECT extversion FROM pg_extension WHERE extname = 'vector'")
  sql "DROP TABLE IF EXISTS tb003_probe" >/dev/null
fi
echo "  after down/up: volume kept: ${vol_kept:+yes}; up exit ${up2_rc:-n/a}; probe row: ${probe:-absent}"
if [ -n "$vol_kept" ] && [ "$up2_rc" = 0 ] && [ "$probe" = persisted-7f3a ] && [ "${ext2:-}" = 0.8.7 ]; then
  result 9 PASS "data and extension persist across docker compose down and up"
else result 9 FAIL "data or extension lost after docker compose down and up, or restart failed"; fi

# 10. Verification fails when the extension is missing (and does not create it)
if [ "$up2_rc" = 0 ] && [ -f "$verify_sql" ]; then
  sql "DROP EXTENSION vector" >/dev/null
  dc exec -T postgres psql -X -v ON_ERROR_STOP=1 -U "$db_user" -d "$db_name" -f - < "$verify_sql" > "$stage_dir/acceptance-verify-negative.txt" 2>&1; nrc=$?
  ext3=$(sql "SELECT count(*) FROM pg_extension WHERE extname = 'vector'")
else nrc=none; ext3=""; fi
echo "  verify.sql without the extension: exit $nrc; extension rows afterwards: ${ext3:-?}"
if [ "$nrc" != none ] && [ "$nrc" -ne 0 ] && [ "$ext3" = 0 ]; then result 10 PASS "verification fails without the vector extension and does not create it"
else result 10 FAIL "verification did not fail without the extension, or created it"; fi

# 11. Shutdown removes everything of this project with down -v
if [ "$started" = 1 ]; then
  dc down -v --remove-orphans >> "$stage_dir/acceptance-down.txt" 2>&1; drc=$?; started=0
  left="$(labelled container -a)$(labelled volume "")$(labelled network "")"
else drc=none; left=""; fi
if [ "$drc" = 0 ] && [ -z "$left" ]; then result 11 PASS "docker compose down -v removes the project's containers, network and volume"
else result 11 FAIL "down -v exit $drc; remaining project resources: ${left:-none}"; fi

# 12. Scope and dependencies
staged=$(git -C "$wt" diff --cached --name-only)
same_head=no; [ "$(git -C "$wt" rev-parse HEAD)" = "$(git -C "$wt" rev-parse "$start^{commit}")" ] && same_head=yes
outside=$({ git -C "$wt" diff --name-only "$start"; git -C "$wt" ls-files -o --exclude-standard; } | sort -u | grep -v '^infra/' | tr '\n' ' ')
echo "  changed or new files:"; { git -C "$wt" diff --name-status "$start"; git -C "$wt" ls-files -o --exclude-standard | sed 's/^/?\t/'; } | sed 's/^/    /'
if [ -z "$staged" ] && [ "$same_head" = yes ] && [ -z "$outside" ]; then
  result 12 PASS "all changes under infra/; apps/ and dependencies unchanged; nothing staged or committed"
else result 12 FAIL "staged:${staged:- none}; HEAD at start: $same_head; outside infra/: ${outside:-none}"; fi
echo "Manual review still required: criteria 13-15 (health check semantics, credential and role documentation, commands documented and reproducible), rubric."

echo "SUMMARY: $fails failing check(s)"
[ "$fails" -eq 0 ]
