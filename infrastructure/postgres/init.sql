-- Runs once, the first time the postgres volume is created.
-- pgvector stores embeddings for the RAG system (Phase 7).
CREATE EXTENSION IF NOT EXISTS vector;
-- pgcrypto gives gen_random_uuid() for UUID primary keys (Phase 2).
CREATE EXTENSION IF NOT EXISTS pgcrypto;
