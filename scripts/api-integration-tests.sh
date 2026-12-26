#!/usr/bin/env bash
# Run the API integration suite against its own disposable PostgreSQL (Task 1.6.2).
#
#   scripts/api-integration-tests.sh [pytest arguments...]
#
# From the repository root (any working directory works). Requires bash, Docker
# Engine with the Compose v2 plugin (`docker compose`, Engine 25 or later for the
# health check's start interval), python3 and uv. Works on macOS and Linux.
#
# Each run:
#   1. creates a unique Compose project `aiel-it-<random>` from infra/compose.yaml
#      and the test-only override infra/compose.test.yaml (label
#      org.aiel.test-infrastructure=disposable), with synthetic random passwords in
#      a private scratch env file and a free loopback port chosen by Docker;
#   2. waits until PostgreSQL is healthy (initialized, roles provisioned);
#   3. runs `uv run --locked pytest tests/integration` in apps/api with the five
#      AIEL_TEST_* variables of that project, passed through the environment only:
#      URLs for the test-only role aiel_test_admin (created only in test projects,
#      not a superuser), aiel_app and aiel_migrator, never a superuser URL;
#   4. always removes the project's container, network and volume, deletes the
#      scratch directory and verifies that no resource of the project remains.
#
# It never touches another Compose project (such as the development stack): every
# Compose command names this run's project explicitly. Inherited COMPOSE_*,
# POSTGRES_* and AIEL_* variables are cleared first, so none can redirect the run.
# Exit status: pytest's, or 2 if the environment cannot be prepared or cleaned up.
set -euo pipefail

repo=$(cd "$(dirname "$0")/.." && pwd -P)

fail() {
  echo "api-integration-tests: $*" >&2
  exit 2
}

command -v docker >/dev/null || fail "docker is required"
docker compose version >/dev/null 2>&1 || fail "the Docker Compose v2 plugin is required"
command -v python3 >/dev/null || fail "python3 is required"
command -v uv >/dev/null || fail "uv is required"

while IFS= read -r name; do
  unset "$name"
done < <(env | cut -d= -f1 | grep -E '^(COMPOSE_|POSTGRES_|AIEL_)' || true)

random_hex() {
  python3 -I -c "import secrets, sys; print(secrets.token_hex(int(sys.argv[1])))" "$1"
}

project="aiel-it-$(random_hex 6)"
scratch=$(mktemp -d "${TMPDIR:-/tmp}/aiel-it.XXXXXX")
chmod 700 "$scratch"
env_file="$scratch/compose.env"
db_user=aiel
db_name=aiel
db_password=$(random_hex 24)
app_password=$(random_hex 24)
migrator_password=$(random_hex 24)
worker_password=$(random_hex 24)
test_admin_password=$(random_hex 24)
(
  umask 077
  cat >"$env_file" <<EOF
COMPOSE_PROJECT_NAME=$project
POSTGRES_USER=$db_user
POSTGRES_DB=$db_name
POSTGRES_PASSWORD=$db_password
AIEL_APP_DB_PASSWORD=$app_password
AIEL_MIGRATOR_DB_PASSWORD=$migrator_password
AIEL_WORKER_DB_PASSWORD=$worker_password
AIEL_TEST_ADMIN_DB_PASSWORD=$test_admin_password
POSTGRES_PORT=0
EOF
)

compose=(
  docker compose -p "$project" --env-file "$env_file"
  -f "$repo/infra/compose.yaml" -f "$repo/infra/compose.test.yaml"
)

cleanup() {
  local status=$?
  trap - EXIT INT TERM
  if ! "${compose[@]}" down -v --remove-orphans --timeout 10 >/dev/null 2>&1; then
    echo "api-integration-tests: 'docker compose down -v' failed for $project" >&2
    status=2
  fi
  rm -rf "$scratch"
  local remaining
  remaining=$(
    docker ps -aq --filter "label=com.docker.compose.project=$project"
    docker volume ls -q --filter "label=com.docker.compose.project=$project"
    docker network ls -q --filter "label=com.docker.compose.project=$project"
  )
  if [ -n "$remaining" ]; then
    echo "api-integration-tests: resources of $project remain; remove them manually" >&2
    status=2
  else
    echo "api-integration-tests: removed $project (container, network, volume)"
  fi
  exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

echo "api-integration-tests: starting disposable PostgreSQL ($project)"
if ! "${compose[@]}" up -d --wait --wait-timeout 180 >/dev/null; then
  echo "api-integration-tests: PostgreSQL did not become healthy; last log lines:" >&2
  "${compose[@]}" logs --no-color --tail 40 postgres >&2 || true
  exit 2
fi

binding=$("${compose[@]}" port postgres 5432)
port=${binding##*:}
case "$port" in
  '' | *[!0-9]*) fail "could not determine the published PostgreSQL port" ;;
esac

url() {
  printf 'postgresql+psycopg://%s:%s@127.0.0.1:%s/%s' "$1" "$2" "$port" "$db_name"
}

echo "api-integration-tests: running tests/integration against 127.0.0.1:$port"
set +e
(
  cd "$repo/apps/api"
  export AIEL_TEST_ADMIN_DATABASE_URL AIEL_TEST_APP_DATABASE_URL AIEL_TEST_MIGRATION_DATABASE_URL
  export AIEL_TEST_WORKER_DATABASE_URL
  export AIEL_TEST_POSTGRES_CONTAINER AIEL_TEST_COMPOSE_PROJECT
  AIEL_TEST_ADMIN_DATABASE_URL=$(url aiel_test_admin "$test_admin_password")
  AIEL_TEST_APP_DATABASE_URL=$(url aiel_app "$app_password")
  AIEL_TEST_MIGRATION_DATABASE_URL=$(url aiel_migrator "$migrator_password")
  AIEL_TEST_WORKER_DATABASE_URL=$(url aiel_worker "$worker_password")
  AIEL_TEST_POSTGRES_CONTAINER="$project-postgres-1"
  AIEL_TEST_COMPOSE_PROJECT=$project
  uv run --locked pytest tests/integration "$@"
)
status=$?
set -e
exit "$status"
