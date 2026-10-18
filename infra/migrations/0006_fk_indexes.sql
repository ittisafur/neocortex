-- Soft FK helpers for unified Scout ↔ Atlas ↔ Voice model.
-- campaigns.icp_id points at icps.id (real row) while atlas_icp_* remain
-- the imported snapshot / legacy Scout columns. call_tasks.business_id
-- already exists (+ index) from 0005_voice.sql.

ALTER TABLE campaigns ADD COLUMN icp_id TEXT NOT NULL DEFAULT '';

CREATE INDEX IF NOT EXISTS idx_campaigns_icp_id ON campaigns (icp_id);
