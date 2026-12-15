-- 011: room for each ERP's own settings (Step 9, all ERPs).
-- Non-secret settings now live in `options` (address, database, tenant, mapping ...); all secrets of a
-- connection are stored together, encrypted, in `api_secret_enc`. The old base_url and api_key columns are
-- still read for connections saved before this change.

ALTER TABLE erp_connection DROP CONSTRAINT IF EXISTS erp_connection_api_secret_enc_check;
ALTER TABLE erp_connection ADD CONSTRAINT erp_connection_api_secret_enc_check CHECK (length(api_secret_enc) <= 12000);
ALTER TABLE erp_connection ADD CONSTRAINT erp_connection_options_size CHECK (length(options::text) <= 40000);
