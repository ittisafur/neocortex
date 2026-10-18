-- Neocortex Scout vertical: campaign-driven lead discovery + website research.
-- Ported from scout-legacy (apps/api/src/db/schema.ts), with two
-- deliberate changes vs. the original:
--   1. No `workspace_id` anywhere. The original Scout was already
--      single-tenant in practice (WORKSPACE_ID = "ws_default" was a
--      hardcoded constant, never a real multi-tenant key) — neocortex is
--      explicitly single-tenant, so the column is dropped rather than
--      carried forward as permanent dead weight.
--   2. Every optional column is NOT NULL DEFAULT '' / DEFAULT 0, never
--      nullable — same convention as 0002_atlas.sql, required by the
--      "never bind Python None" D1 FFI bug documented in
--      src/neocortex/db/d1.py. Repo code must follow the same convention.
--
-- Durable job tracking for discovery/research reuses the existing generic
-- `jobs` table + `JobsRepo` + `_WORKFLOW_BINDINGS` registry from
-- Phase 0e/1 (src/neocortex/jobs/routes.py) — no separate Scout jobs table.

CREATE TABLE IF NOT EXISTS campaigns (
  id TEXT PRIMARY KEY NOT NULL,
  name TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  industry TEXT NOT NULL,
  geography_json TEXT NOT NULL DEFAULT '{}', -- {country, states: [], cities: []}
  filters_json TEXT NOT NULL DEFAULT '{}', -- {companySizeMin?, companySizeMax?, targetDecisionMakers: [], targetServices: [], maxResults}
  status TEXT NOT NULL DEFAULT 'draft', -- draft | active | paused | completed | archived
  atlas_icp_id TEXT NOT NULL DEFAULT '',
  atlas_icp_json TEXT NOT NULL DEFAULT '',
  atlas_profile_id TEXT NOT NULL DEFAULT '',
  autopilot_enabled INTEGER NOT NULL DEFAULT 0,
  autopilot_target_leads INTEGER NOT NULL DEFAULT 40,
  autopilot_min_score REAL NOT NULL DEFAULT 0.55,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_campaigns_status ON campaigns (status);
CREATE INDEX IF NOT EXISTS idx_campaigns_atlas_icp_id ON campaigns (atlas_icp_id);

CREATE TABLE IF NOT EXISTS businesses (
  id TEXT PRIMARY KEY NOT NULL,
  name TEXT NOT NULL,
  legal_name TEXT NOT NULL DEFAULT '',
  domain TEXT NOT NULL DEFAULT '',
  website_url TEXT NOT NULL DEFAULT '',
  industry TEXT NOT NULL DEFAULT '',
  description TEXT NOT NULL DEFAULT '',
  country TEXT NOT NULL DEFAULT '',
  state TEXT NOT NULL DEFAULT '',
  city TEXT NOT NULL DEFAULT '',
  postal_code TEXT NOT NULL DEFAULT '',
  address TEXT NOT NULL DEFAULT '',
  latitude REAL NOT NULL DEFAULT 0,
  longitude REAL NOT NULL DEFAULT 0,
  phone TEXT NOT NULL DEFAULT '',
  google_place_id TEXT NOT NULL DEFAULT '',
  apollo_org_id TEXT NOT NULL DEFAULT '',
  employee_count INTEGER NOT NULL DEFAULT 0,
  business_status TEXT NOT NULL DEFAULT '',
  google_maps_uri TEXT NOT NULL DEFAULT '',
  rating REAL NOT NULL DEFAULT 0,
  review_count INTEGER NOT NULL DEFAULT 0,
  photo_count INTEGER NOT NULL DEFAULT 0,
  gbp_claim_status TEXT NOT NULL DEFAULT '', -- '' | claimed | unclaimed | unknown
  gbp_claim_checked_at TEXT NOT NULL DEFAULT '',
  gbp_claim_raw_snippet TEXT NOT NULL DEFAULT '',
  source TEXT NOT NULL DEFAULT 'manual', -- google_places | manual | csv
  lifecycle_status TEXT NOT NULL DEFAULT 'discovered',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_businesses_domain ON businesses (domain);
CREATE INDEX IF NOT EXISTS idx_businesses_google_place_id ON businesses (google_place_id);
CREATE INDEX IF NOT EXISTS idx_businesses_industry ON businesses (industry);
CREATE INDEX IF NOT EXISTS idx_businesses_country ON businesses (country);
CREATE INDEX IF NOT EXISTS idx_businesses_state ON businesses (state);
CREATE INDEX IF NOT EXISTS idx_businesses_phone ON businesses (phone);
CREATE INDEX IF NOT EXISTS idx_businesses_lifecycle_status ON businesses (lifecycle_status);
CREATE INDEX IF NOT EXISTS idx_businesses_name ON businesses (name);

CREATE TABLE IF NOT EXISTS business_sources (
  id TEXT PRIMARY KEY NOT NULL,
  business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
  provider TEXT NOT NULL,
  provider_record_id TEXT NOT NULL,
  raw_reference TEXT NOT NULL DEFAULT '',
  first_seen_at TEXT NOT NULL,
  last_seen_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_business_sources_business_id ON business_sources (business_id);
CREATE UNIQUE INDEX IF NOT EXISTS business_sources_provider_record_uidx
  ON business_sources (provider, provider_record_id);

CREATE TABLE IF NOT EXISTS campaign_leads (
  id TEXT PRIMARY KEY NOT NULL,
  campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
  business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
  status TEXT NOT NULL DEFAULT 'discovered',
  added_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_campaign_leads_campaign_id ON campaign_leads (campaign_id);
CREATE INDEX IF NOT EXISTS idx_campaign_leads_business_id ON campaign_leads (business_id);
CREATE INDEX IF NOT EXISTS idx_campaign_leads_status ON campaign_leads (status);
CREATE UNIQUE INDEX IF NOT EXISTS campaign_leads_campaign_business_uidx
  ON campaign_leads (campaign_id, business_id);

-- One row per business — latest website research snapshot (overwritten on
-- re-research, not versioned). TTL-based freshness check happens in
-- application code (neocortex.scout.research), not here.
CREATE TABLE IF NOT EXISTS business_research (
  id TEXT PRIMARY KEY NOT NULL,
  business_id TEXT NOT NULL UNIQUE REFERENCES businesses(id) ON DELETE CASCADE,
  website_status TEXT NOT NULL DEFAULT '', -- '' | ok | error
  website_title TEXT NOT NULL DEFAULT '',
  website_technology TEXT NOT NULL DEFAULT '',
  ssl_enabled INTEGER NOT NULL DEFAULT 0,
  mobile_score REAL NOT NULL DEFAULT 0,
  performance_score REAL NOT NULL DEFAULT 0,
  seo_score REAL NOT NULL DEFAULT 0,
  conversion_score REAL NOT NULL DEFAULT 0,
  lead_capture_score REAL NOT NULL DEFAULT 0,
  technical_score REAL NOT NULL DEFAULT 0,
  has_contact_form INTEGER NOT NULL DEFAULT 0,
  has_booking INTEGER NOT NULL DEFAULT 0,
  has_chat INTEGER NOT NULL DEFAULT 0,
  has_online_payment INTEGER NOT NULL DEFAULT 0,
  has_analytics INTEGER NOT NULL DEFAULT 0,
  has_social_links INTEGER NOT NULL DEFAULT 0,
  has_phone_cta INTEGER NOT NULL DEFAULT 0,
  has_email_cta INTEGER NOT NULL DEFAULT 0,
  has_google_profile INTEGER NOT NULL DEFAULT 0,
  signals_json TEXT NOT NULL DEFAULT '{}',
  evidence_json TEXT NOT NULL DEFAULT '[]',
  pages_json TEXT NOT NULL DEFAULT '[]',
  research_summary TEXT NOT NULL DEFAULT '',
  content_hash TEXT NOT NULL DEFAULT '',
  research_status TEXT NOT NULL DEFAULT 'pending', -- pending | completed | failed
  researched_at TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_business_research_business_id ON business_research (business_id);
CREATE INDEX IF NOT EXISTS idx_business_research_status ON business_research (research_status);
