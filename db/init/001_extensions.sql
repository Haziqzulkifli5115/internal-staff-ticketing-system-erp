-- Runs automatically the first time the database container starts (empty data volume).
-- To run it again: docker compose down -v (this deletes all data), then docker compose up -d.

CREATE EXTENSION IF NOT EXISTS vector;    -- pgvector: document embeddings for RAG search
CREATE EXTENSION IF NOT EXISTS citext;    -- case-insensitive text, used for e-mail addresses
CREATE EXTENSION IF NOT EXISTS pgcrypto;  -- gen_random_uuid() for ids
