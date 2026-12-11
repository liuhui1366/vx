CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

CREATE TABLE IF NOT EXISTS users (
    id UUID PRIMARY KEY,
    identity TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS documents (
    id UUID PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES users(id),
    title VARCHAR(200) NOT NULL,
    file_size INTEGER NOT NULL,
    page_count INTEGER,
    status VARCHAR(8) NOT NULL CHECK (status IN ('PENDING', 'PARSING', 'READY', 'FAILED')),
    error_msg TEXT,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL,
    UNIQUE (user_id, id),
    CHECK (status <> 'READY' OR (page_count IS NOT NULL AND page_count > 0))
);

CREATE TABLE IF NOT EXISTS chunks (
    id SERIAL PRIMARY KEY,
    user_id UUID NOT NULL,
    doc_id UUID NOT NULL,
    page_num INTEGER NOT NULL CHECK (page_num >= 1),
    content TEXT NOT NULL,
    search_text TEXT NOT NULL,
    embedding VECTOR(1536),
    FOREIGN KEY (user_id, doc_id) REFERENCES documents(user_id, id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS ix_chunks_user_doc ON chunks (user_id, doc_id);
CREATE INDEX IF NOT EXISTS ix_chunks_search ON chunks USING GIN (to_tsvector('simple', search_text));
CREATE INDEX IF NOT EXISTS ix_chunks_embedding ON chunks USING HNSW (embedding vector_cosine_ops);
