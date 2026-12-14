-- 007: document processing state, and flags for text that tries to instruct the AI.

ALTER TABLE documents
    ADD COLUMN processing_state text NOT NULL DEFAULT 'pending'
        CHECK (processing_state IN ('pending', 'processing', 'ready', 'failed')),
    ADD COLUMN processing_error text CHECK (length(processing_error) <= 2000),
    ADD COLUMN chunk_count integer NOT NULL DEFAULT 0 CHECK (chunk_count >= 0),
    -- Warnings the department head sees before approving, e.g. "contains text that tries to instruct the AI"
    ADD COLUMN warnings jsonb NOT NULL DEFAULT '[]';

-- Documents from before this migration: ready if they already have chunks, otherwise back to waiting
UPDATE documents d SET processing_state = 'ready',
       chunk_count = (SELECT count(*) FROM document_chunks c WHERE c.document_id = d.id)
WHERE EXISTS (SELECT 1 FROM document_chunks c WHERE c.document_id = d.id);
UPDATE documents SET status = 'pending_approval' WHERE status = 'approved' AND processing_state <> 'ready';

-- A head can only approve a document that was read successfully
ALTER TABLE documents ADD CONSTRAINT documents_approved_when_ready
    CHECK (status <> 'approved' OR processing_state = 'ready');

-- Chunks that look like prompt injection are kept for review but never given to the AI
ALTER TABLE document_chunks ADD COLUMN flagged boolean NOT NULL DEFAULT false;
