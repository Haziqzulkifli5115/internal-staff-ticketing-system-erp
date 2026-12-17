ALTER TABLE erp_connection DROP CONSTRAINT IF EXISTS erp_connection_api_secret_enc_check;
ALTER TABLE erp_connection ADD CONSTRAINT erp_connection_api_secret_enc_check CHECK (length(api_secret_enc) <= 12000);
ALTER TABLE erp_connection ADD CONSTRAINT erp_connection_options_size CHECK (length(options::text) <= 40000);
