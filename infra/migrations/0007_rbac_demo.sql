-- RBAC demo: user expiry + campaign ownership for daily quotas
ALTER TABLE users ADD COLUMN expires_at TEXT NOT NULL DEFAULT '';
ALTER TABLE campaigns ADD COLUMN created_by_user_id TEXT NOT NULL DEFAULT '';
CREATE INDEX IF NOT EXISTS idx_campaigns_created_by_created_at ON campaigns (created_by_user_id, created_at);
