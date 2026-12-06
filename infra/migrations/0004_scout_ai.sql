-- Scout Phase 2b: analysis, enrichment, dossiers.
-- Ported from the legacy Scout app (apps/api/src/db/schema.ts) with the same
-- conventions as 0003_scout.sql: no workspace_id, never-NULL columns.
-- outreach_handoffs is deferred to Phase 3 (voice handoff becomes a
-- direct call_tasks insert, not an HTTP/webhook handoff table).

CREATE TABLE IF NOT EXISTS pain_points (
  id TEXT PRIMARY KEY NOT NULL,
  business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
  category TEXT NOT NULL DEFAULT '',
  title TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  evidence TEXT NOT NULL DEFAULT '',
  confidence REAL NOT NULL DEFAULT 0,
  source TEXT NOT NULL DEFAULT 'ai',
  created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_pain_points_business_id ON pain_points (business_id);

CREATE TABLE IF NOT EXISTS opportunities (
  id TEXT PRIMARY KEY NOT NULL,
  business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
  service_category TEXT NOT NULL DEFAULT '',
  title TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  estimated_value_low REAL NOT NULL DEFAULT 0,
  estimated_value_high REAL NOT NULL DEFAULT 0,
  confidence REAL NOT NULL DEFAULT 0,
  evidence TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_opportunities_business_id ON opportunities (business_id);

CREATE TABLE IF NOT EXISTS lead_scores (
  id TEXT PRIMARY KEY NOT NULL,
  business_id TEXT NOT NULL UNIQUE REFERENCES businesses(id) ON DELETE CASCADE,
  overall_score REAL NOT NULL DEFAULT 0,
  fit_score REAL NOT NULL DEFAULT 0,
  need_score REAL NOT NULL DEFAULT 0,
  timing_score REAL NOT NULL DEFAULT 0,
  contactability_score REAL NOT NULL DEFAULT 0,
  service_fit_score REAL NOT NULL DEFAULT 0,
  confidence_score REAL NOT NULL DEFAULT 0,
  explanation_json TEXT NOT NULL DEFAULT '[]',
  model_version TEXT NOT NULL DEFAULT '',
  scored_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_lead_scores_business_id ON lead_scores (business_id);
CREATE INDEX IF NOT EXISTS idx_lead_scores_overall ON lead_scores (overall_score);

CREATE TABLE IF NOT EXISTS business_enrichment (
  id TEXT PRIMARY KEY NOT NULL,
  business_id TEXT NOT NULL UNIQUE REFERENCES businesses(id) ON DELETE CASCADE,
  enrich_status TEXT NOT NULL DEFAULT 'pending',
  contacts_found INTEGER NOT NULL DEFAULT 0,
  summary TEXT NOT NULL DEFAULT '',
  content_hash TEXT NOT NULL DEFAULT '',
  enriched_at TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_business_enrichment_business_id ON business_enrichment (business_id);
CREATE INDEX IF NOT EXISTS idx_business_enrichment_status ON business_enrichment (enrich_status);
CREATE INDEX IF NOT EXISTS idx_business_enrichment_enriched_at ON business_enrichment (enriched_at);

CREATE TABLE IF NOT EXISTS contacts (
  id TEXT PRIMARY KEY NOT NULL,
  business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
  full_name TEXT NOT NULL DEFAULT '',
  first_name TEXT NOT NULL DEFAULT '',
  last_name TEXT NOT NULL DEFAULT '',
  title TEXT NOT NULL DEFAULT '',
  email TEXT NOT NULL DEFAULT '',
  email_status TEXT NOT NULL DEFAULT 'unknown',
  phone TEXT NOT NULL DEFAULT '',
  linkedin_url TEXT NOT NULL DEFAULT '',
  source_provider TEXT NOT NULL,
  confidence REAL NOT NULL DEFAULT 0,
  is_primary INTEGER NOT NULL DEFAULT 0,
  verified_at TEXT NOT NULL DEFAULT '',
  enriched_at TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_contacts_business_id ON contacts (business_id);

CREATE TABLE IF NOT EXISTS lead_dossiers (
  id TEXT PRIMARY KEY NOT NULL,
  business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
  campaign_id TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'draft',
  angle TEXT NOT NULL DEFAULT '',
  call_opener TEXT NOT NULL DEFAULT '',
  email_snippet TEXT NOT NULL DEFAULT '',
  talk_track_json TEXT NOT NULL DEFAULT '[]',
  gbp_gaps_json TEXT NOT NULL DEFAULT '[]',
  pain_summary_json TEXT NOT NULL DEFAULT '[]',
  opportunity_summary_json TEXT NOT NULL DEFAULT '[]',
  contact_json TEXT NOT NULL DEFAULT '',
  icp_id TEXT NOT NULL DEFAULT '',
  icp_snapshot_json TEXT NOT NULL DEFAULT '',
  raw_json TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_lead_dossiers_business ON lead_dossiers (business_id);
CREATE INDEX IF NOT EXISTS idx_lead_dossiers_campaign ON lead_dossiers (campaign_id);
