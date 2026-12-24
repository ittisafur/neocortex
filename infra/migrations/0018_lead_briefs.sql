-- One AI lead brief per business. List filters use real indexed columns
-- (verdict, verdict_score, service_keys); the rest of the brief is JSON.
-- Never-NULL columns, matching the other Scout tables.

CREATE TABLE IF NOT EXISTS lead_briefs (
  id TEXT PRIMARY KEY NOT NULL,
  business_id TEXT NOT NULL UNIQUE REFERENCES businesses(id) ON DELETE CASCADE,
  status TEXT NOT NULL DEFAULT '',
  verdict TEXT NOT NULL DEFAULT '',
  verdict_score INTEGER NOT NULL DEFAULT 0,
  headline TEXT NOT NULL DEFAULT '',
  service_keys TEXT NOT NULL DEFAULT '',
  analysis_json TEXT NOT NULL DEFAULT '{}',
  qualification_json TEXT NOT NULL DEFAULT '{}',
  services_json TEXT NOT NULL DEFAULT '[]',
  angles_json TEXT NOT NULL DEFAULT '[]',
  pitch_json TEXT NOT NULL DEFAULT '',
  facts_json TEXT NOT NULL DEFAULT '{}',
  models_json TEXT NOT NULL DEFAULT '{}',
  input_hash TEXT NOT NULL DEFAULT '',
  error TEXT NOT NULL DEFAULT '',
  run_token TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_lead_briefs_business_id ON lead_briefs (business_id);
CREATE INDEX IF NOT EXISTS idx_lead_briefs_verdict ON lead_briefs (verdict);
CREATE INDEX IF NOT EXISTS idx_lead_briefs_verdict_score ON lead_briefs (verdict_score);
CREATE INDEX IF NOT EXISTS idx_lead_briefs_service_keys ON lead_briefs (service_keys);
CREATE INDEX IF NOT EXISTS idx_lead_briefs_status ON lead_briefs (status);
