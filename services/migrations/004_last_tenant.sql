-- Signing in opens the organisation the person worked in last, not the first by name.
ALTER TABLE users ADD COLUMN last_tenant_id TEXT REFERENCES tenants(id) ON DELETE SET NULL;
