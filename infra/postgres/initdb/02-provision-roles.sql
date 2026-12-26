-- Least-privilege roles and the application schemas (Task 1.3.5, ADR-0007).
--
-- SCOPE: only for the dedicated AIEL local PostgreSQL instance of infra/compose.yaml.
-- It changes database-level PUBLIC privileges across the whole instance (CONNECT
-- and TEMPORARY on every other database). Never run it against a shared or
-- managed PostgreSQL instance; production provisioning and role management need a
-- separate, deployment-specific policy (Stage 10).
--
-- Idempotent. Runs as the bootstrap superuser against POSTGRES_DB:
-- - automatically on first initialization (empty data volume), after
--   01-create-vector-extension.sql;
-- - explicitly on an existing volume, as documented in infra/README.md
--   ("Provision roles"). Re-running it sets the passwords again from the
--   container environment and re-applies the role, schema and default-privilege
--   configuration. It never drops data and never changes privileges on existing
--   tables or sequences.
--
-- Passwords come from the container environment (AIEL_APP_DB_PASSWORD,
-- AIEL_MIGRATOR_DB_PASSWORD, AIEL_WORKER_DB_PASSWORD), read with \getenv and bound as quoted literals
-- (:'name'), never placed on a command line or into this file. Statement
-- logging is switched off for this session and psql echoes no statements, so
-- the server log and the command output do not contain them.
--
-- Result (policy: infra/README.md, "Roles and privileges"):
--   aiel_migrator  LOGIN; owns schemas aiel (application objects) and
--                  aiel_migrations (Alembic version table)
--   aiel_app       LOGIN; USAGE on aiel; by default privileges SELECT, INSERT,
--                  UPDATE, DELETE on tables and USAGE, SELECT on sequences that
--                  aiel_migrator creates in aiel; nothing on aiel_migrations;
--                  owns nothing
--   aiel_worker    LOGIN (Block 4.3, ADR-0010 D3); USAGE on aiel and nothing
--                  else here: no default privileges, so it can touch only the
--                  tables and columns that a migration grants it explicitly;
--                  nothing on aiel_migrations; owns nothing
--   none of them   superuser, CREATEDB, CREATEROLE, REPLICATION, BYPASSRLS,
--                  role memberships, CREATE or TEMPORARY on any database
--   PUBLIC         no privileges on this database or the aiel schemas;
--                  CONNECT and TEMPORARY revoked on the other databases
--
-- Privilege ownership (ADR-0007): this script owns role and schema configuration
-- and the baseline default privileges for future objects. Migrations own
-- object-specific privileges: a migration that restricts (or extends) the
-- runtime's access to an existing table or sequence does so explicitly, and
-- re-running this script preserves it.

\set ON_ERROR_STOP on
\set ECHO none
\set QUIET on
-- Error output without statement excerpts (LINE ...) or context.
\set VERBOSITY terse
\set SHOW_CONTEXT never

-- Keep statements of this session out of the server log, including the
-- statement text that is logged with an error.
SET log_statement = 'none';
SET log_min_error_statement = 'panic';
SET log_min_duration_statement = -1;
SET log_duration = off;
SET password_encryption = 'scram-sha-256';
SET client_min_messages = warning;

\getenv app_password AIEL_APP_DB_PASSWORD
\getenv migrator_password AIEL_MIGRATOR_DB_PASSWORD
\getenv worker_password AIEL_WORKER_DB_PASSWORD
\getenv bootstrap_password POSTGRES_PASSWORD

\if :{?app_password}
\else
DO $$ BEGIN RAISE EXCEPTION 'provision: AIEL_APP_DB_PASSWORD is not set in the container environment'; END $$;
\endif
\if :{?migrator_password}
\else
DO $$ BEGIN RAISE EXCEPTION 'provision: AIEL_MIGRATOR_DB_PASSWORD is not set in the container environment'; END $$;
\endif
\if :{?worker_password}
\else
DO $$ BEGIN RAISE EXCEPTION 'provision: AIEL_WORKER_DB_PASSWORD is not set in the container environment'; END $$;
\endif
\if :{?bootstrap_password}
\else
DO $$ BEGIN RAISE EXCEPTION 'provision: POSTGRES_PASSWORD is not set in the container environment'; END $$;
\endif

-- Independent, non-empty credentials. The comparison result is a boolean; the
-- values themselves are never printed.
SELECT :'app_password' <> ''
   AND :'migrator_password' <> ''
   AND :'worker_password' <> ''
   AND :'app_password' <> :'migrator_password'
   AND :'app_password' <> :'worker_password'
   AND :'migrator_password' <> :'worker_password'
   AND :'app_password' <> :'bootstrap_password'
   AND :'migrator_password' <> :'bootstrap_password'
   AND :'worker_password' <> :'bootstrap_password' AS passwords_independent
\gset
\if :passwords_independent
\else
DO $$ BEGIN RAISE EXCEPTION 'provision: AIEL_APP_DB_PASSWORD, AIEL_MIGRATOR_DB_PASSWORD, AIEL_WORKER_DB_PASSWORD and POSTGRES_PASSWORD must be non-empty and pairwise different'; END $$;
\endif
\unset bootstrap_password

BEGIN;

-- Serialize concurrent runs.
SELECT pg_advisory_xact_lock(hashtext('aiel-provision-roles')) \gset aiel_lock_

-- Roles -----------------------------------------------------------------------

SELECT NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'aiel_migrator') AS create_migrator,
       NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'aiel_app') AS create_app,
       NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'aiel_worker') AS create_worker
\gset
\if :create_migrator
CREATE ROLE aiel_migrator;
\endif
\if :create_app
CREATE ROLE aiel_app;
\endif
\if :create_worker
CREATE ROLE aiel_worker;
\endif

-- Attributes are set on every run, so an existing role is corrected too.
ALTER ROLE aiel_migrator WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOREPLICATION NOBYPASSRLS INHERIT PASSWORD :'migrator_password';
ALTER ROLE aiel_app WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOREPLICATION NOBYPASSRLS INHERIT PASSWORD :'app_password';
ALTER ROLE aiel_worker WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOREPLICATION NOBYPASSRLS INHERIT PASSWORD :'worker_password';
\unset app_password
\unset migrator_password
\unset worker_password

-- Databases: no implicit access through PUBLIC ------------------------------------

REVOKE ALL ON DATABASE :"DBNAME" FROM PUBLIC;
GRANT CONNECT ON DATABASE :"DBNAME" TO aiel_migrator, aiel_app, aiel_worker;

-- PUBLIC can connect to and create temporary tables in every other database by
-- default; the application roles need neither.
SELECT format('REVOKE CONNECT, TEMPORARY ON DATABASE %I FROM PUBLIC', datname)
FROM pg_catalog.pg_database
WHERE datallowconn AND datname <> current_database()
ORDER BY datname
\gexec

-- Schemas -------------------------------------------------------------------------

-- public keeps PostgreSQL 15+ defaults (PUBLIC: USAGE only), so every role can
-- use the vector type; nobody but its owner creates objects there.
REVOKE CREATE ON SCHEMA public FROM PUBLIC;

CREATE SCHEMA IF NOT EXISTS aiel AUTHORIZATION aiel_migrator;
ALTER SCHEMA aiel OWNER TO aiel_migrator;
CREATE SCHEMA IF NOT EXISTS aiel_migrations AUTHORIZATION aiel_migrator;
ALTER SCHEMA aiel_migrations OWNER TO aiel_migrator;

REVOKE ALL ON SCHEMA aiel, aiel_migrations FROM PUBLIC;
REVOKE ALL ON SCHEMA aiel_migrations FROM aiel_app, aiel_worker;
GRANT USAGE ON SCHEMA aiel TO aiel_app, aiel_worker;

-- Unqualified names resolve to aiel first, then public (extension types).
ALTER ROLE aiel_migrator IN DATABASE :"DBNAME" SET search_path = aiel, public;
ALTER ROLE aiel_app IN DATABASE :"DBNAME" SET search_path = aiel, public;
ALTER ROLE aiel_worker IN DATABASE :"DBNAME" SET search_path = aiel, public;

-- Table and sequence privileges ---------------------------------------------------

-- Objects that aiel_migrator creates in aiel from now on.
ALTER DEFAULT PRIVILEGES FOR ROLE aiel_migrator IN SCHEMA aiel
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO aiel_app;
ALTER DEFAULT PRIVILEGES FOR ROLE aiel_migrator IN SCHEMA aiel
    GRANT USAGE, SELECT ON SEQUENCES TO aiel_app;
-- Functions are not executable by PUBLIC by default; a migration that needs the
-- runtime to call a function grants EXECUTE explicitly.
ALTER DEFAULT PRIVILEGES FOR ROLE aiel_migrator
    REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;

-- aiel_worker receives no default privileges at all (ADR-0010 D3): a migration
-- grants it exactly the tables and columns the worker needs.

-- Existing tables and sequences are deliberately not granted here: they receive
-- the default privileges above when aiel_migrator creates them, and later changes
-- come only from explicit, reviewed migrations. Re-running this script therefore
-- never restores a privilege that a migration revoked.

-- Invariants: fail (and roll back) instead of leaving a weaker configuration ----

DO $check$
DECLARE
    problem text;
BEGIN
    SELECT string_agg(rolname, ', ') INTO problem
    FROM pg_catalog.pg_roles
    WHERE rolname IN ('aiel_app', 'aiel_migrator', 'aiel_worker')
      AND (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication
           OR rolbypassrls OR NOT rolcanlogin);
    IF problem IS NOT NULL THEN
        RAISE EXCEPTION 'provision: unexpected role attributes: %', problem;
    END IF;

    -- No inherited privileges: the roles are members of no role (predefined
    -- pg_* roles included) and have no members.
    IF EXISTS (
        SELECT FROM pg_catalog.pg_auth_members
        WHERE member IN ('aiel_app'::regrole, 'aiel_migrator'::regrole, 'aiel_worker'::regrole)
           OR roleid IN ('aiel_app'::regrole, 'aiel_migrator'::regrole, 'aiel_worker'::regrole)
    ) THEN
        RAISE EXCEPTION 'provision: aiel_app, aiel_migrator and aiel_worker must have no role memberships';
    END IF;

    -- The runtime role owns nothing, in any database or among shared objects.
    IF EXISTS (
        SELECT FROM pg_catalog.pg_shdepend
        WHERE refclassid = 'pg_catalog.pg_authid'::regclass
          AND refobjid IN ('aiel_app'::regrole, 'aiel_worker'::regrole)
          AND deptype = 'o'
    ) THEN
        RAISE EXCEPTION 'provision: aiel_app and aiel_worker must not own any object';
    END IF;

    SELECT string_agg(format('%I.%I', n.nspname, c.relname), ', ') INTO problem
    FROM pg_catalog.pg_class c
    JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname IN ('aiel', 'aiel_migrations')
      AND c.relowner <> 'aiel_migrator'::regrole;
    IF problem IS NOT NULL THEN
        RAISE EXCEPTION 'provision: objects in the aiel schemas not owned by aiel_migrator: %', problem;
    END IF;

    IF has_schema_privilege('aiel_worker', 'aiel_migrations', 'USAGE')
       OR has_schema_privilege('aiel_worker', 'aiel', 'CREATE')
       OR has_schema_privilege('aiel_worker', 'public', 'CREATE')
       OR has_database_privilege('aiel_worker', current_database(), 'CREATE')
       OR has_database_privilege('aiel_worker', current_database(), 'TEMPORARY')
       OR has_schema_privilege('aiel_app', 'aiel_migrations', 'USAGE')
       OR has_schema_privilege('aiel_app', 'aiel', 'CREATE')
       OR has_schema_privilege('aiel_app', 'public', 'CREATE')
       OR has_schema_privilege('aiel_migrator', 'public', 'CREATE')
       OR has_database_privilege('aiel_app', current_database(), 'CREATE')
       OR has_database_privilege('aiel_app', current_database(), 'TEMPORARY')
       OR has_database_privilege('aiel_migrator', current_database(), 'CREATE')
       OR has_database_privilege('aiel_migrator', current_database(), 'TEMPORARY')
    THEN
        RAISE EXCEPTION 'provision: unexpected schema or database privileges';
    END IF;
END
$check$;

COMMIT;

\echo provision: OK (roles aiel_migrator, aiel_app and aiel_worker; schemas aiel and aiel_migrations)
