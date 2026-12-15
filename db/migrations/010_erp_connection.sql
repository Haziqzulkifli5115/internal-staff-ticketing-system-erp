-- 010: the ERP connection, chosen by the admin in the web app (Step 9).
--
-- One row at most: which ERP this PartsDesk installation reads from (or 'none'), its address and its
-- read-only login. The password is stored encrypted with ERP_SECRET_KEY from .env (app/security/secrets.py),
-- so the database alone never reveals it. Without a row, the ERP settings in .env are used.

CREATE TABLE erp_connection (
    id               smallint PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    provider         text NOT NULL CHECK (provider ~ '^[a-z0-9_]{2,30}$'),
    base_url         text CHECK (length(base_url) <= 300),
    api_key          text CHECK (length(api_key) <= 200),
    api_secret_enc   text CHECK (length(api_secret_enc) <= 2000),
    options          jsonb NOT NULL DEFAULT '{}',
    updated_by       uuid REFERENCES users(id),
    updated_at       timestamptz NOT NULL DEFAULT now(),
    last_test_at     timestamptz,
    last_test_ok     boolean,
    last_test_detail text CHECK (length(last_test_detail) <= 1000)
);

-- Only the backend acting as the system reads or changes it (the admin page goes through admin checks
-- first). Users, the AI and department staff never see it.
ALTER TABLE erp_connection ENABLE ROW LEVEL SECURITY;
CREATE POLICY erp_connection_system ON erp_connection FOR ALL USING (app_is_system()) WITH CHECK (app_is_system());
