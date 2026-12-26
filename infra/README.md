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
| First initialization | `postgres/initdb/01-create-vector-extension.sql` creates the `vector` extension in `POSTGRES_DB`; `postgres/initdb/02-provision-roles.sql` creates the roles `aiel_migrator`, `aiel_app` and `aiel_worker` and the schemas `aiel` and `aiel_migrations` ([Roles and privileges](#roles-and-privileges)) |
| Health check | healthy only after first-time initialization has finished, the server accepts TCP connections and the `vector` extension exists in `POSTGRES_DB` |
| Verification | `postgres/verify.sql` (read-only nearest-neighbor check on synthetic vectors) |

The stack creates no tables and no sample data. Application tables are created only by the
Alembic migrations, as `aiel_migrator` ([Migrations](#migrations)).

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
`COMPOSE_PROJECT_NAME` as for the `POSTGRES_*` and role password values, so do not export
them globally. List
the names (never the values) of any that are set in the current shell; normally there are
none:

```sh
env | cut -d= -f1 | grep -E '^(COMPOSE_|POSTGRES_|AIEL_(APP|MIGRATOR)_DB_PASSWORD)' \
  || echo "none set in this shell"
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
`POSTGRES_PASSWORD` and the role passwords.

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
- `POSTGRES_PASSWORD`, `AIEL_APP_DB_PASSWORD`, `AIEL_MIGRATOR_DB_PASSWORD` and
  `AIEL_WORKER_DB_PASSWORD` to four different local passwords of your own (for example four separate outputs of
  `openssl rand -hex 24`). Hexadecimal values need no percent-encoding in the connection
  URLs below.

Check the configuration (prints nothing on success, an error if a required value is
missing):

```sh
docker compose -f infra/compose.yaml config --quiet
```

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `COMPOSE_PROJECT_NAME` | yes | none | Compose project, unique per checkout; prefixes container, network and volume names |
| `POSTGRES_PASSWORD` | yes | none | Password of the bootstrap superuser |
| `AIEL_APP_DB_PASSWORD` | yes | none | Password of the runtime role `aiel_app` |
| `AIEL_MIGRATOR_DB_PASSWORD` | yes | none | Password of the migration role `aiel_migrator` |
| `AIEL_WORKER_DB_PASSWORD` | yes | none | Password of the background-worker role `aiel_worker` (Block 4.3) |
| `POSTGRES_USER` | no | `aiel` | Name of the bootstrap superuser |
| `POSTGRES_DB` | no | `aiel` | Database created on first initialization, with the `vector` extension |
| `POSTGRES_PORT` | no | `55432` | Host port, bound to `127.0.0.1` |

Compose reads `infra/.env` automatically because it sits next to `compose.yaml`; variables
set in the shell take precedence. Without any of the four passwords, every Compose command
fails with an error instead of starting with a default password. An `infra/.env` created
before Task 1.3.5 lacks the role passwords, and one created before Block 4.3 lacks
`AIEL_WORKER_DB_PASSWORD` (every Compose command then fails until it is added): add them, then follow
[Provision roles on an existing volume](#provision-roles-on-an-existing-volume).

`POSTGRES_USER`, `POSTGRES_PASSWORD` and `POSTGRES_DB` take effect only when the data volume
is initialized for the first time. Changing them later does not change the existing
database; reset the volume (below) to apply new values. The role passwords are applied on
first initialization and again whenever the provisioning script is run explicitly, so they
can be changed without a reset ([Provision roles on an existing volume](#provision-roles-on-an-existing-volume)).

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

## Roles and privileges

`postgres/initdb/02-provision-roles.sql` (Task 1.3.5,
[ADR-0007](../docs/adr/0007-database-roles-schemas-and-privilege-ownership.md)) establishes
three roles with separate credentials. It runs as the bootstrap superuser against
`POSTGRES_DB`, automatically on first initialization and explicitly on an existing volume.
It is idempotent and transactional, and it never drops data or objects.

> **Scope:** the script is only for the dedicated AIEL local PostgreSQL instance of this
> Compose stack. It changes database-level `PUBLIC` privileges across the whole instance
> (`CONNECT` and `TEMPORARY` on every other database). Never run it against a shared or
> managed PostgreSQL instance. Production provisioning and role management need a separate,
> deployment-specific policy (Stage 10).

| Role | Purpose | Attributes | Owns |
|---|---|---|---|
| Bootstrap (`POSTGRES_USER`) | Provisioning, local administration and inspection only. Never the application's runtime or migration credential | Superuser (created by the image) | The database, the `vector` extension (in `public`) |
| `aiel_migrator` | Alembic migrations (`AIEL_MIGRATION_DATABASE_URL`) | `LOGIN`; not superuser; no `CREATEDB`, `CREATEROLE`, `REPLICATION` or `BYPASSRLS` | Schemas `aiel` and `aiel_migrations` and every object the migrations create |
| `aiel_app` | API runtime (`AIEL_DATABASE_URL`) | Same restrictions as `aiel_migrator` | Nothing |
| `aiel_worker` | Background worker (`AIEL_WORKER_DATABASE_URL`; Block 4.3, [ADR-0010](../docs/adr/0010-document-ingestion-and-durable-jobs.md) D3) | Same restrictions as `aiel_migrator` | Nothing. `USAGE` on `aiel` only: **no default privileges**; the migration that creates the jobs table grants it exactly the tables and columns it needs (the queue's lease and fencing columns, the document-version processing columns, chunks), and nothing on identity, conversation, usage, budget, quota or audit tables |

Neither application role is a member of any role (predefined `pg_*` roles included), and no
role is a member of them, so neither inherits privileges.

| Object | Privileges |
|---|---|
| Database `POSTGRES_DB` | Owned by the bootstrap role; `PUBLIC` has nothing. Both application roles get `CONNECT` only, without `CREATE` or `TEMPORARY` |
| Other databases (`postgres`, `template1`) | `CONNECT` and `TEMPORARY` revoked from `PUBLIC`, so the application roles cannot connect |
| Schema `public` | PostgreSQL 15+ default: owned by `pg_database_owner`; `PUBLIC` has `USAGE` (for extension types such as `vector`) but not `CREATE`. Holds the `vector` extension; no application objects |
| Schema `aiel` | Application tables. Owned by `aiel_migrator`. `aiel_app` has `USAGE` only; `PUBLIC` has nothing |
| Schema `aiel_migrations` | Alembic version table `alembic_version`. Owned by `aiel_migrator`. No access for `aiel_app` or `PUBLIC`, so the runtime can neither read nor change the migration history |
| Tables in `aiel` | `aiel_app`: `SELECT`, `INSERT`, `UPDATE`, `DELETE` (no `TRUNCATE`, `REFERENCES` or `TRIGGER`). Granted by default privileges when `aiel_migrator` creates a table; afterwards changed only by migrations ([Privilege ownership](#privilege-ownership)) |
| Sequences in `aiel` | `aiel_app`: `USAGE`, `SELECT` (`nextval`, `currval`; not `setval`). Same mechanism as tables |
| Functions created by `aiel_migrator` | Not executable by `PUBLIC` (default privilege revoked); a migration grants `EXECUTE` explicitly where the runtime needs it |
| Search path | `ALTER ROLE … IN DATABASE` sets `search_path = aiel, public` for both application roles. Migrations refuse to run unless the current schema is `aiel` |

Every run ends with checks inside the same transaction. The run fails, and is rolled back,
if any of these holds:

- either role has an administrative attribute or any role membership;
- `aiel_app` owns any object;
- an object in the `aiel` schemas is not owned by `aiel_migrator`;
- either role has `CREATE` or `TEMPORARY` on the database or `CREATE` on `public`;
- `aiel_app` has `CREATE` on `aiel` or any access to `aiel_migrations`.

### Privilege ownership

| Owner | Responsibility |
|---|---|
| Provisioning (this script) | Roles and their attributes, database and schema privileges, `search_path`, and the **baseline default privileges** that future tables and sequences created by `aiel_migrator` in `aiel` receive |
| Migrations (Alembic revisions, run as `aiel_migrator`) | Every **object-specific** privilege. A table or sequence that the runtime must not fully access, for example a sensitive table, is restricted by the migration that creates it (`REVOKE … FROM aiel_app`). Privilege changes on existing objects are made only by explicit, reviewed migrations. A sensitive data set may also need its own schema, introduced as a reviewed change |

The script never grants or revokes privileges on existing tables or sequences. Running it
again therefore preserves restrictions that migrations made. This is verified by
re-running the real script in the integration suite. For the same reason, it does not
remove additional grants that someone made by hand (for example `TRUNCATE` on a table); the
integration suite detects those in disposable environments.

Not covered by this policy: row-level security and application authorization (Identity, Stage
2), separate roles for the worker or the MCP server (when they are introduced), connection
limits, password rotation policy, and managed-database roles (Stage 10).

### Provision roles on an existing volume

A volume initialized before Task 1.3.5 has no application roles; initialization scripts never
run again on an existing volume. Provision it explicitly. These steps change roles, schemas and
grants but no data, and they do not reset the volume:

1. Add `AIEL_APP_DB_PASSWORD`, `AIEL_MIGRATOR_DB_PASSWORD` and `AIEL_WORKER_DB_PASSWORD` to `infra/.env`.
2. Recreate the container so that it receives the passwords. The data volume is kept:

   ```sh
   docker compose -f infra/compose.yaml up -d --wait
   ```

3. Run the provisioning script. `sh -c` expands the variables inside the container, so no
   password appears on a command line:

   ```sh
   docker compose -f infra/compose.yaml exec -T postgres sh -c \
     'psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
       -f /docker-entrypoint-initdb.d/02-provision-roles.sql'
   ```

It prints `provision: OK (...)` and exits `0`. It exits non-zero, and changes nothing, if a role
password is missing or equals another of the four passwords, or if a check fails. Run the
same command after changing a role password in `infra/.env`; repeat step 2 first. The
independence check compares the role passwords with the container's `POSTGRES_PASSWORD`,
which no longer matches the bootstrap password if that was changed after initialization.

If the script fails during **first** initialization, the container stops with an error. The
volume is then already initialized and the initialization scripts are not retried. Correct
`infra/.env`, then either reset the volume or provision it with the steps above.

**Block 4.3 (the worker role).** A volume provisioned before Block 4.3 has no `aiel_worker`
role. The migration `f6c9e4b2d857` refuses to run until the role exists, so provision it
**before** running `alembic upgrade head`:

1. Generate a password (for example `openssl rand -hex 24`) different from the other three
   and add it to `infra/.env` as `AIEL_WORKER_DB_PASSWORD`. Every Compose command fails
   until it is set.
2. Recreate the container (step 2 above; the volume is kept) and run the provisioning script
   (step 3 above). It creates and configures only the missing role; existing roles, data and
   migration-made privileges are untouched.
3. Add the worker's URL to `apps/api/.env` (see below), then migrate.

The development database is **not** provisioned or migrated by the repository's tests or
tasks; the Owner runs this procedure explicitly.

### Connection URLs

Format and rules: [`apps/api/.env.example`](../apps/api/.env.example). With the defaults
(`POSTGRES_DB=aiel`, `POSTGRES_PORT=55432`), the URLs in `apps/api/.env` are:

```text
AIEL_DATABASE_URL=postgresql+psycopg://aiel_app:<AIEL_APP_DB_PASSWORD>@localhost:55432/aiel
AIEL_MIGRATION_DATABASE_URL=postgresql+psycopg://aiel_migrator:<AIEL_MIGRATOR_DB_PASSWORD>@localhost:55432/aiel
AIEL_WORKER_DATABASE_URL=postgresql+psycopg://aiel_worker:<AIEL_WORKER_DB_PASSWORD>@localhost:55432/aiel
```

`AIEL_WORKER_DATABASE_URL` is read only by the worker (`python -m app.main_worker`, run from
`apps/api`); the API starts without it, and the worker never falls back to the API's URL. The
worker's other settings (all positive integers; the initial values are shown):
`AIEL_WORKER_CONCURRENCY=1`, `AIEL_WORKER_POLL_INTERVAL_SECONDS=1`,
`AIEL_WORKER_RECOVERY_INTERVAL_SECONDS=5` and `AIEL_WORKER_SHUTDOWN_TIMEOUT_SECONDS=30`.
The example files `infra/.env.example` and `apps/api/.env.example` are not changed by this
block (the repository's scope tool treats `.env*` files as protected): add the lines above
by hand.

### Migrations

From `apps/api`, with `AIEL_MIGRATION_DATABASE_URL` set:

```sh
uv run --locked alembic upgrade head
uv run --locked alembic check
```

Migrations create objects in `aiel` and record their revision in
`aiel_migrations.alembic_version`. Other commands are listed in
[Engineering Standards §3.9](../docs/ENGINEERING_STANDARDS.md#39-migrations-and-schema-evolution).

## Credential handling

- `infra/.env` is git-ignored and must never be committed. `infra/.env.example` is the
  tracked template and contains no usable password.
- Create `infra/.env` with the non-overwriting command above; it is created with
  owner-only permissions.
- The three passwords have no default in any tracked file; choose independent local values
  of your own. Use synthetic or random values only, never a password reused from elsewhere.
  The provisioning script refuses empty or identical values.
- The role passwords reach PostgreSQL only through the container environment. The
  provisioning script reads them with psql's `\getenv` and passes them as quoted literals
  (`:'name'`), never on a command line or by shell interpolation into SQL. It turns off
  statement logging for its session, including the statement text normally logged with an
  error, and psql echoes no statements. The server stores SCRAM-SHA-256 hashes.
- The port is published on `127.0.0.1` only, so the database is not reachable from other
  machines on the network.
- All three passwords are visible to anyone who can inspect the container locally (for example
  `docker inspect`), and in the server process while a provisioning statement runs (for
  example `pg_stat_activity`, visible to superusers). They are local development
  credentials, not secrets for any shared or deployed environment.
- If the bootstrap password is exposed, change it in `infra/.env` and reset the volume. If a
  role password is exposed, change it in `infra/.env`, recreate the container and run the
  provisioning script again.

## Bootstrap role (not the application credential)

The bootstrap superuser named by `POSTGRES_USER` is a **local administrative credential** for
provisioning, operating and inspecting the local database. It is **not** the application's
runtime or migration credential. Do not use it in `AIEL_DATABASE_URL` or
`AIEL_MIGRATION_DATABASE_URL`; use `aiel_app` and `aiel_migrator`
([ADR-0005](../docs/adr/0005-async-database-access.md),
[Security T13](../docs/SECURITY.md#8-threats-controls-and-verification)).

With the default name `aiel`, the bootstrap role's default `search_path` (`"$user", public`)
resolves to the `aiel` schema. Objects it creates without a schema name therefore land in
the application schema, owned by the bootstrap role. Always qualify names when working as the
bootstrap role.

The API integration suite never uses the bootstrap superuser's credentials (Security
exception SE-01 was retired in Task 1.6.2). Disposable test projects add a test-only role
`aiel_test_admin` (see [Test-only override](#test-only-override)). The suite re-runs the
provisioning script inside a guarded disposable container, through the image's own local
access ([Security §9](../docs/SECURITY.md#9-residual-risks-and-security-exceptions)).

### Test-only override

`compose.test.yaml` is used only for disposable test projects. Never add it to the
development stack. It:

- adds the label `org.aiel.test-infrastructure=disposable`;
- requires `AIEL_TEST_ADMIN_DB_PASSWORD`;
- mounts `postgres/test-initdb` as the initialization directory instead of `postgres/initdb`.
  That directory links to every regular script (relative symlinks; `postgres/initdb` is
  mounted at `/initdb`) and adds `90-provision-test-admin.sql`.

The script creates the test-only role `aiel_test_admin`. It has `LOGIN` and `CREATEDB`, plus
`CONNECT` and `CREATE` on `POSTGRES_DB`, and nothing else: not superuser, no `CREATEROLE`,
`REPLICATION` or `BYPASSRLS`, no memberships, no access to the `aiel` schemas. The
development stack never mounts the directory, so the role never exists there.

Start a test project with
`docker compose -f infra/compose.yaml -f infra/compose.test.yaml --env-file <scratch env file>`.
The integration suite runs only after a guard has accepted the container's label, project,
service, published port and database for every configured URL. It re-runs the provisioning
script only after the same container checks.

`scripts/api-integration-tests.sh` (Task 1.6.2) automates the whole cycle for the API
integration suite. It creates a uniquely named project with this override, synthetic
passwords and a free loopback port, runs the suite, and always removes that project with
`down -v`. It never acts on another project, including the development stack.
Details: [Engineering Standards §6.1](../docs/ENGINEERING_STANDARDS.md#61-test-types).
