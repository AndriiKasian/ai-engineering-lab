-- First-time initialization only (empty data volume).
-- The image's entrypoint runs this file as POSTGRES_USER against POSTGRES_DB.
-- Creates the pgvector extension; no roles, grants, schemas or tables.
CREATE EXTENSION IF NOT EXISTS vector;
