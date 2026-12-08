-- TEST-ONLY role for the API integration suite (Task 1.6.2, Security SE-01
-- narrowing). Never part of development or production provisioning.
--
-- Runs only in disposable test projects: infra/compose.test.yaml mounts
-- infra/postgres/test-initdb (this file plus links to the regular scripts in
-- infra/postgres/initdb) as /docker-entrypoint-initdb.d. The development stack
-- (infra/compose.yaml alone) never mounts it, so the role never exists there.
-- Runs as the bootstrap superuser against POSTGRES_DB on first initialization,
-- after 01-create-vector-extension.sql and 02-provision-roles.sql.
--
-- Result:
--   aiel_test_admin  LOGIN, CREATEDB; CONNECT and CREATE on POSTGRES_DB only.
--                    Not superuser; no CREATEROLE, REPLICATION or BYPASSRLS; no
--                    role memberships (no pg_signal_backend); NOINHERIT; owns
--                    nothing at creation.
-- It lets the suite create and drop its own schemas (aiel_it_<hex>) in
-- POSTGRES_DB and its own databases (aiel_it_mig_<hex>), and read the catalog.
-- It has no privileges on the aiel and aiel_migrations schemas or their objects.
--
-- The password comes from the container environment (AIEL_TEST_ADMIN_DB_PASSWORD,
-- generated per run by scripts/api-integration-tests.sh), read with \getenv and
-- bound as a quoted literal; statement logging is off for this session.

\set ON_ERROR_STOP on
\set ECHO none
\set QUIET on
\set VERBOSITY terse
\set SHOW_CONTEXT never

SET log_statement = 'none';
SET log_min_error_statement = 'panic';
SET log_min_duration_statement = -1;
SET log_duration = off;
SET password_encryption = 'scram-sha-256';
SET client_min_messages = warning;

\getenv test_admin_password AIEL_TEST_ADMIN_DB_PASSWORD
\getenv app_password AIEL_APP_DB_PASSWORD
\getenv migrator_password AIEL_MIGRATOR_DB_PASSWORD
\getenv bootstrap_password POSTGRES_PASSWORD

\if :{?test_admin_password}
\else
DO $$ BEGIN RAISE EXCEPTION 'test-admin: AIEL_TEST_ADMIN_DB_PASSWORD is not set in the container environment'; END $$;
\endif

-- Independent of every other credential; only the boolean is ever printed.
SELECT :'test_admin_password' <> ''
   AND :'test_admin_password' <> :'app_password'
   AND :'test_admin_password' <> :'migrator_password'
   AND :'test_admin_password' <> :'bootstrap_password' AS password_independent
\gset
\if :password_independent
\else
DO $$ BEGIN RAISE EXCEPTION 'test-admin: AIEL_TEST_ADMIN_DB_PASSWORD must be non-empty and differ from the other passwords'; END $$;
\endif
\unset app_password
\unset migrator_password
\unset bootstrap_password

BEGIN;

CREATE ROLE aiel_test_admin WITH LOGIN NOSUPERUSER CREATEDB NOCREATEROLE
    NOREPLICATION NOBYPASSRLS NOINHERIT PASSWORD :'test_admin_password';
\unset test_admin_password

GRANT CONNECT, CREATE ON DATABASE :"DBNAME" TO aiel_test_admin;

-- Invariants: fail (and roll back) unless the role is exactly as intended.
DO $$
BEGIN
    IF EXISTS (
        SELECT FROM pg_catalog.pg_roles
        WHERE rolname = 'aiel_test_admin'
          AND (rolsuper OR rolcreaterole OR rolreplication OR rolbypassrls
               OR NOT rolcreatedb OR NOT rolcanlogin)
    ) THEN
        RAISE EXCEPTION 'test-admin: unexpected role attributes';
    END IF;
    IF EXISTS (
        SELECT FROM pg_catalog.pg_auth_members
        WHERE member = 'aiel_test_admin'::regrole OR roleid = 'aiel_test_admin'::regrole
    ) THEN
        RAISE EXCEPTION 'test-admin: aiel_test_admin must have no role memberships';
    END IF;
    IF has_schema_privilege('aiel_test_admin', 'aiel', 'USAGE')
       OR has_schema_privilege('aiel_test_admin', 'aiel_migrations', 'USAGE')
       OR has_database_privilege('aiel_test_admin', current_database(), 'TEMPORARY')
    THEN
        RAISE EXCEPTION 'test-admin: unexpected schema or database privileges';
    END IF;
END
$$;

COMMIT;

\echo 'test-admin: OK'
