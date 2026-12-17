ALTER TABLE documents
    ADD COLUMN processing_state text NOT NULL DEFAULT 'pending'
        CHECK (processing_state IN ('pending', 'processing', 'ready', 'failed')),
    ADD COLUMN processing_error text CHECK (length(processing_error) <= 2000),
    ADD COLUMN chunk_count integer NOT NULL DEFAULT 0 CHECK (chunk_count >= 0),
    ADD COLUMN warnings jsonb NOT NULL DEFAULT '[]';

UPDATE documents d SET processing_state = 'ready',
       chunk_count = (SELECT count(*) FROM document_chunks c WHERE c.document_id = d.id)
WHERE EXISTS (SELECT 1 FROM document_chunks c WHERE c.document_id = d.id);
UPDATE documents SET status = 'pending_approval' WHERE status = 'approved' AND processing_state <> 'ready';

ALTER TABLE documents ADD CONSTRAINT documents_approved_when_ready
    CHECK (status <> 'approved' OR processing_state = 'ready');

ALTER TABLE document_chunks ADD COLUMN flagged boolean NOT NULL DEFAULT false;
