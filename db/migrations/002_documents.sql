-- 002: department documents and the chunks the AI searches.

CREATE TABLE documents (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    department_id   uuid NOT NULL REFERENCES departments(id),
    title           text NOT NULL CHECK (length(btrim(title)) BETWEEN 3 AND 200),
    description     text CHECK (length(description) <= 2000),
    sensitivity     sensitivity_level NOT NULL DEFAULT 'department',
    -- Technical documents (specs, drawings, standards) can be read by engineers of any department
    is_technical    boolean NOT NULL DEFAULT false,
    status          document_status NOT NULL DEFAULT 'pending_approval',
    source          document_source NOT NULL DEFAULT 'upload',
    external_ref    text CHECK (length(external_ref) <= 1000),  -- id or link in SharePoint / Google Drive
    file_name       text CHECK (length(file_name) <= 255),
    mime_type       text CHECK (length(mime_type) <= 100),
    file_size_bytes bigint CHECK (file_size_bytes BETWEEN 0 AND 52428800),  -- 50 MB limit
    sha256          text CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    storage_path    text CHECK (length(storage_path) <= 500),
    version         integer NOT NULL DEFAULT 1 CHECK (version >= 1),
    replaces_id     uuid REFERENCES documents(id),
    effective_date  date,
    review_due      date,
    uploaded_by     uuid REFERENCES users(id),
    approved_by     uuid REFERENCES users(id),
    approved_at     timestamptz,
    rejected_reason text CHECK (length(rejected_reason) <= 1000),
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now(),
    CHECK (status <> 'approved' OR (approved_by IS NOT NULL AND approved_at IS NOT NULL)),
    CHECK (status <> 'rejected' OR rejected_reason IS NOT NULL)
);
-- The same file cannot be live twice in one department
CREATE UNIQUE INDEX documents_same_file_once ON documents (department_id, sha256)
    WHERE sha256 IS NOT NULL AND status <> 'archived';
CREATE INDEX documents_lookup ON documents (department_id, status, sensitivity);
CREATE TRIGGER documents_updated_at BEFORE UPDATE ON documents FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- Who may open a restricted document (named people only).
CREATE TABLE document_allowed_users (
    document_id uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    user_id     uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    granted_by  uuid REFERENCES users(id),
    created_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (document_id, user_id)
);

-- Pieces of each document with their embedding (OpenAI text-embedding-3-small = 1536 numbers).
CREATE TABLE document_chunks (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    chunk_index integer NOT NULL CHECK (chunk_index >= 0),
    content     text NOT NULL CHECK (length(content) BETWEEN 1 AND 20000),
    page_number integer CHECK (page_number > 0),
    section     text CHECK (length(section) <= 300),
    token_count integer CHECK (token_count >= 0),
    embedding   vector(1536),
    -- Keyword search alongside vector search (hybrid search finds part numbers like FG-BR-220 better)
    content_tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', content)) STORED,
    created_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (document_id, chunk_index)
);
CREATE INDEX document_chunks_embedding ON document_chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX document_chunks_keywords ON document_chunks USING gin (content_tsv);
