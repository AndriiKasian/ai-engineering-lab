-- Smoke check for the local PostgreSQL + pgvector service.
--
-- Run from the repository root (see infra/README.md):
--   docker compose -f infra/compose.yaml exec -T postgres \
--     psql -X -v ON_ERROR_STOP=1 -U <user> -d <db> -f - < infra/postgres/verify.sql
--
-- Exits 0 when the vector extension is installed and an exact
-- nearest-neighbor query over synthetic vectors returns the expected row;
-- exits non-zero otherwise. Read-only: it creates, alters or drops no
-- extension, role or other object (the transaction is READ ONLY and rolled back).

\set ON_ERROR_STOP on

BEGIN TRANSACTION READ ONLY;

DO $verify$
DECLARE
    nearest_l2     text;
    nearest_cosine text;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_extension WHERE extname = 'vector') THEN
        RAISE EXCEPTION 'verify: the vector extension is not installed in database %',
            current_database();
    END IF;

    -- Synthetic 3-dimensional vectors; the query vector [0.9, 0.1, 0] is
    -- closest to "alpha" by both L2 and cosine distance.
    SELECT v.label INTO nearest_l2
    FROM (VALUES
        ('alpha', '[1, 0, 0]'),
        ('beta',  '[0, 1, 0]'),
        ('gamma', '[0, 0, 1]'),
        ('delta', '[-1, -1, 0]')
    ) AS v(label, embedding)
    ORDER BY v.embedding::vector <-> '[0.9, 0.1, 0]'::vector, v.label
    LIMIT 1;

    SELECT v.label INTO nearest_cosine
    FROM (VALUES
        ('alpha', '[1, 0, 0]'),
        ('beta',  '[0, 1, 0]'),
        ('gamma', '[0, 0, 1]'),
        ('delta', '[-1, -1, 0]')
    ) AS v(label, embedding)
    ORDER BY v.embedding::vector <=> '[0.9, 0.1, 0]'::vector, v.label
    LIMIT 1;

    IF nearest_l2 IS DISTINCT FROM 'alpha' OR nearest_cosine IS DISTINCT FROM 'alpha' THEN
        RAISE EXCEPTION 'verify: unexpected nearest neighbor (l2=%, cosine=%), expected alpha',
            nearest_l2, nearest_cosine;
    END IF;

    RAISE NOTICE 'verify: OK (vector extension %, nearest neighbor alpha)',
        (SELECT extversion FROM pg_catalog.pg_extension WHERE extname = 'vector');
END
$verify$;

ROLLBACK;
