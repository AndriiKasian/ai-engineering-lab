# Local infrastructure

`infra/compose.yaml` defines the local development stack. It currently contains a single
service, `postgres`: PostgreSQL 18 with the pgvector extension, using the image
`pgvector/pgvector:0.8.7-pg18-trixie`, pinned by tag and digest.

| Item | Value |
|---|---|
| Compose project | `COMPOSE_PROJECT_NAME` (required, unique per checkout) |
| Service | `postgres` |
| Host address | `127.0.0.1` only, port `POSTGRES_PORT` (default `55432`) |
| Data | named volume `<COMPOSE_PROJECT_NAME>_postgres-data`, mounted at `/var/lib/postgresql` |
| First initialization | `postgres/initdb/01-create-vector-extension.sql` creates the `vector` extension in `POSTGRES_DB` |
| Health check | healthy only after first-time initialization has finished, the server accepts TCP connections and the `vector` extension exists in `POSTGRES_DB` |
| Verification | `postgres/verify.sql` (read-only nearest-neighbor check on synthetic vectors) |

The stack creates no tables, schemas, sample data, application roles or grants.

All commands below run from the repository root of the checkout you are working in, and
always pass `-f infra/compose.yaml`. Every command reads that checkout's `infra/.env` and
acts only on the Compose project named there.

## Project isolation

Each checkout of the repository (the main checkout and every Git worktree) must use its own
`COMPOSE_PROJECT_NAME`. The project name prefixes every Docker resource the stack owns:

| Resource | Name |
|---|---|
| Container | `<COMPOSE_PROJECT_NAME>-postgres-1` |
| Network | `<COMPOSE_PROJECT_NAME>_default` |
| Data volume | `<COMPOSE_PROJECT_NAME>_postgres-data` |

Two checkouts with different project names never share a container or a volume, so
stopping or resetting one cannot affect the other's database. Two checkouts with the
*same* project name share the volume, and a reset in either deletes both checkouts' data.
For that reason the project name has no default: the directory-based Compose default would
be `infra` in every checkout. Compose commands fail with an error until it is set.

Isolation is a convention, not something Docker enforces. It holds only while every
checkout has a unique `COMPOSE_PROJECT_NAME`, commands run from that checkout's repository
root with `-f infra/compose.yaml`, no `-p`/`--project-name` option is passed and no
`COMPOSE_*` or `POSTGRES_*` variable exported in the shell overrides `infra/.env`. Compose
does not warn when two checkouts use the same name.

Choose a name derived from the checkout, for example `aiel-main` for the main checkout and
`aiel-` followed by the worktree directory name for a worktree (lowercase letters, digits,
`-` and `_`, starting with a letter or digit). To run several checkouts' stacks at the same
time, also give each a different `POSTGRES_PORT`.

### Check which project the commands act on

Variables exported in the shell take precedence over `infra/.env`, for
`COMPOSE_PROJECT_NAME` as for the `POSTGRES_*` values, so do not export them globally. List
the names (never the values) of any that are set in the current shell; normally there are
none:

```sh
env | cut -d= -f1 | grep -E '^(COMPOSE_|POSTGRES_)' || echo "none set in this shell"
```

Show the resolved project name and the volumes that belong to it. The configuration is
parsed as JSON and only the project name is printed; requires `python3`:

```sh
project=$(docker compose -f infra/compose.yaml config --format json \
  | python3 -I -c 'import json, sys; print(json.load(sys.stdin)["name"])') \
  && echo "Compose project: $project" \
  && docker volume ls --filter "label=com.docker.compose.project=$project"
```

The volume list is empty until the stack has been started once. Do not print the plain
output of `docker compose config`: it contains the resolved values, including
`POSTGRES_PASSWORD`.

## Configure

Create `infra/.env` from the template only if it does not exist yet; an existing file is
never overwritten, so the command is safe to repeat:

```sh
if [ -e infra/.env ]; then
  echo "infra/.env already exists; edit it instead of recreating it"
else
  (umask 077 && cp infra/.env.example infra/.env)
fi
```

Then edit `infra/.env` (the file is created readable by your user only) and set:

- `COMPOSE_PROJECT_NAME` to a name unique to this checkout (see
  [Project isolation](#project-isolation));
- `POSTGRES_PASSWORD` to a local password of your own (for example the output of
  `openssl rand -hex 24`).

Check the configuration (prints nothing on success, an error if a required value is
missing):

```sh
docker compose -f infra/compose.yaml config --quiet
```

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `COMPOSE_PROJECT_NAME` | yes | none | Compose project, unique per checkout; prefixes container, network and volume names |
| `POSTGRES_PASSWORD` | yes | none | Password of the bootstrap superuser |
| `POSTGRES_USER` | no | `aiel` | Name of the bootstrap superuser |
| `POSTGRES_DB` | no | `aiel` | Database created on first initialization, with the `vector` extension |
| `POSTGRES_PORT` | no | `55432` | Host port, bound to `127.0.0.1` |

Compose reads `infra/.env` automatically because it sits next to `compose.yaml`; variables
set in the shell take precedence. Without `POSTGRES_PASSWORD`, every Compose command fails
with an error instead of starting with a default password.

`POSTGRES_USER`, `POSTGRES_PASSWORD` and `POSTGRES_DB` take effect only when the data volume
is initialized for the first time. Changing them later does not change the existing
database; reset the volume (below) to apply new values.

## Start

```sh
docker compose -f infra/compose.yaml up -d --wait
```

`--wait` returns once the service is healthy (and fails if it does not become healthy).

## Status

```sh
docker compose -f infra/compose.yaml ps
```

The `STATUS` column shows `(healthy)` when the database is ready.

## Verify

Replace `aiel` with your `POSTGRES_USER` and `POSTGRES_DB` if you changed them:

```sh
docker compose -f infra/compose.yaml exec -T postgres \
  psql -X -v ON_ERROR_STOP=1 -U aiel -d aiel -f - < infra/postgres/verify.sql
```

It exits `0` and prints `verify: OK ...` when the `vector` extension is installed and an
exact nearest-neighbor query (L2 and cosine distance) over synthetic vectors returns the
expected row. It exits non-zero if the extension is missing or the result is unexpected.
The script runs in a read-only transaction that is rolled back; it creates, alters or drops
no extension, role or other object.

## Stop (keep data)

```sh
docker compose -f infra/compose.yaml down
```

The container and network are removed; the `<COMPOSE_PROJECT_NAME>_postgres-data` volume is
kept, and the next `up` reuses it without re-running initialization.

## Reset (delete data)

`down -v` removes this project's container and network and deletes its data volume with all
data in it. Volumes of other project names are not touched, but a checkout that shares the
project name shares the volume and loses its data too. The image is kept.

Run the reset only for the project you expect. The guarded form below resolves the project
name as in [Check which project the commands act on](#check-which-project-the-commands-act-on)
and refuses to run unless it equals `expected`; set `expected` to this checkout's
`COMPOSE_PROJECT_NAME` first:

```sh
expected=aiel-main
project=$(docker compose -f infra/compose.yaml config --format json \
  | python3 -I -c 'import json, sys; print(json.load(sys.stdin)["name"])')
if [ -n "$project" ] && [ "$project" = "$expected" ]; then
  docker compose -f infra/compose.yaml down -v
else
  echo "Reset not run: resolved project '${project:-unresolved}' is not '$expected'" >&2
fi
```

The next `up` initializes an empty volume again and recreates the `vector` extension.

## Credential handling

- `infra/.env` is git-ignored and must never be committed. `infra/.env.example` is the
  tracked template and contains no usable password.
- Create `infra/.env` with the non-overwriting command above; it is created with
  owner-only permissions.
- `POSTGRES_PASSWORD` has no default in any tracked file; choose a local value of your own.
  Use synthetic or random values only, never a password reused from elsewhere.
- The port is published on `127.0.0.1` only, so the database is not reachable from other
  machines on the network.
- The password is visible to anyone who can inspect the container locally (for example
  `docker inspect`); it is a local development credential, not a secret for any shared or
  deployed environment.
- If the password is exposed, change it in `infra/.env` and reset the volume.

## Bootstrap role (not the application credential)

Apart from PostgreSQL's predefined system roles (the built-in `pg_*` roles, such as
`pg_read_all_data`, which cannot log in), the only role in the database is the bootstrap
superuser named by `POSTGRES_USER`, created by the image on first initialization. This stack
creates no further roles and no grants. The bootstrap superuser is a **local administrative
credential** for operating and inspecting the
local database (initialization, verification, manual inspection).

It is **not** the application's runtime credential and **not** its migration credential.
The approved policy ([ADR-0005](../docs/adr/0005-async-database-access.md),
[Security T13](../docs/SECURITY.md#8-threats-controls-and-verification)) requires separate
runtime and migration roles with least privilege; later tasks introduce those roles. The
corresponding settings already exist: `AIEL_DATABASE_URL` for the API (Task 1.3.3) and
`AIEL_MIGRATION_DATABASE_URL` for Alembic (Task 1.3.4). Do not configure either of them with
the bootstrap superuser. Until the migration role exists, migrations are applied only to the
disposable test databases described below, not to this database.

Test-only exception (Task 1.3.3, accepted 2026-12-05 as [Security exception SE-01](../docs/SECURITY.md#9-residual-risks-and-security-exceptions)): the API integration suite
(`apps/api/tests/integration`) connects as the bootstrap superuser of a **separate,
disposable** Compose project with synthetic credentials, because it creates and drops its
own schemas and, for migration tests (Task 1.3.4), its own databases, and terminates its own
test connections. It is never run against this
checkout's development database. The exception is not an approved application runtime
role; once dedicated runtime and migration roles exist, least-privilege integration tests
are added for them.
