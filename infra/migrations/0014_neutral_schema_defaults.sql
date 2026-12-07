-- Neutral column defaults for the workspace / CRM tables.
--
-- The live database has eight tables created by migrations that are not in
-- this repo (applied 2026-10-19): workspaces, workspace_memberships,
-- workspace_invites, outreach_handoffs, deals, activities, sales_reports and
-- proposals. Two of their column defaults still carry an old product name:
-- workspaces.brand_name and workspace_id in the five CRM tables. SQLite
-- cannot ALTER a column default, so the tables are rebuilt with
-- brand_name DEFAULT 'Neocortex' and workspace_id DEFAULT 'ws_default'.
-- Every other column, constraint and index is kept exactly as it was
-- (checked against the live sqlite_master on 2026-12-08: no triggers or
-- views touch these tables, and only workspace_memberships and
-- workspace_invites hold a foreign key, both to workspaces(id)).
--
-- Why the child tables are stashed: D1 always enforces foreign keys, and
-- DROP TABLE workspaces runs an implicit DELETE that fires ON DELETE CASCADE
-- even with defer_foreign_keys on, so it would empty both child tables. Their
-- rows are copied to FK-less stash tables first. The children are dropped,
-- workspaces is rebuilt, then the children are recreated from their original
-- DDL and refilled from the stash. defer_foreign_keys makes the commit fail if
-- any restored child row no longer resolves to a workspace.
--
-- Fresh databases (scripts/setup_local.sh) never had these tables, so section
-- 0 creates them, already with the neutral defaults. On the live database
-- they all exist and section 0 does nothing. It cannot mask a failed rebuild:
-- every later statement is unconditional and lists its columns by name.

PRAGMA defer_foreign_keys = true;

-- 0. Bootstrap for databases that never had these tables. ------------------

CREATE TABLE IF NOT EXISTS workspaces (
  id TEXT PRIMARY KEY NOT NULL,
  name TEXT NOT NULL DEFAULT '',
  slug TEXT NOT NULL DEFAULT '',
  invoice_app_url TEXT NOT NULL DEFAULT '',
  brand_name TEXT NOT NULL DEFAULT 'Neocortex',
  brand_accent TEXT NOT NULL DEFAULT '#1463FF',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS workspace_memberships (
  id TEXT PRIMARY KEY NOT NULL,
  workspace_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
  user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  role TEXT NOT NULL DEFAULT 'ops',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS workspace_invites (
  id TEXT PRIMARY KEY NOT NULL,
  workspace_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
  email TEXT NOT NULL DEFAULT '',
  role TEXT NOT NULL DEFAULT 'seller',
  token TEXT NOT NULL UNIQUE,
  invited_by TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'pending',
  expires_at TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS outreach_handoffs (
  id TEXT PRIMARY KEY NOT NULL,
  workspace_id TEXT NOT NULL DEFAULT 'ws_default',
  business_id TEXT NOT NULL,
  campaign_id TEXT NOT NULL DEFAULT '',
  dossier_id TEXT NOT NULL DEFAULT '',
  channel TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'queued',
  external_id TEXT NOT NULL DEFAULT '',
  payload_json TEXT NOT NULL DEFAULT '{}',
  result_json TEXT NOT NULL DEFAULT '{}',
  error TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS deals (
  id TEXT PRIMARY KEY NOT NULL,
  workspace_id TEXT NOT NULL DEFAULT 'ws_default',
  business_id TEXT NOT NULL,
  title TEXT NOT NULL DEFAULT '',
  stage TEXT NOT NULL DEFAULT 'qualified',
  value_cents INTEGER NOT NULL DEFAULT 0,
  currency TEXT NOT NULL DEFAULT 'USD',
  owner_user_id TEXT NOT NULL DEFAULT '',
  notes TEXT NOT NULL DEFAULT '',
  proposal_id TEXT NOT NULL DEFAULT '',
  invoice_url TEXT NOT NULL DEFAULT '',
  closed_at TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS activities (
  id TEXT PRIMARY KEY NOT NULL,
  workspace_id TEXT NOT NULL DEFAULT 'ws_default',
  business_id TEXT NOT NULL DEFAULT '',
  deal_id TEXT NOT NULL DEFAULT '',
  actor_user_id TEXT NOT NULL DEFAULT '',
  kind TEXT NOT NULL,
  summary TEXT NOT NULL DEFAULT '',
  meta_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sales_reports (
  id TEXT PRIMARY KEY NOT NULL,
  workspace_id TEXT NOT NULL DEFAULT 'ws_default',
  business_id TEXT NOT NULL,
  title TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'ready',
  r2_key TEXT NOT NULL DEFAULT '',
  public_path TEXT NOT NULL DEFAULT '',
  html_body TEXT NOT NULL DEFAULT '',
  brand_name TEXT NOT NULL DEFAULT '',
  created_by TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS proposals (
  id TEXT PRIMARY KEY NOT NULL,
  workspace_id TEXT NOT NULL DEFAULT 'ws_default',
  business_id TEXT NOT NULL,
  deal_id TEXT NOT NULL DEFAULT '',
  report_id TEXT NOT NULL DEFAULT '',
  title TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'draft',
  -- draft | sent | viewed | signed | declined | void
  body_html TEXT NOT NULL DEFAULT '',
  r2_key TEXT NOT NULL DEFAULT '',
  sign_token TEXT NOT NULL DEFAULT '',
  esign_provider TEXT NOT NULL DEFAULT 'local',
  esign_external_id TEXT NOT NULL DEFAULT '',
  signed_at TEXT NOT NULL DEFAULT '',
  signer_name TEXT NOT NULL DEFAULT '',
  signer_email TEXT NOT NULL DEFAULT '',
  created_by TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

-- 1. Stash the children of workspaces (no FK, so no cascade can reach them).

CREATE TABLE workspace_memberships_stash AS
  SELECT id, workspace_id, user_id, role, created_at, updated_at
  FROM workspace_memberships;

CREATE TABLE workspace_invites_stash AS
  SELECT id, workspace_id, email, role, token, invited_by, status,
         expires_at, created_at, updated_at
  FROM workspace_invites;

DROP TABLE workspace_invites;
DROP TABLE workspace_memberships;

-- 2. workspaces: brand_name default. ---------------------------------------

CREATE TABLE workspaces_new (
  id TEXT PRIMARY KEY NOT NULL,
  name TEXT NOT NULL DEFAULT '',
  slug TEXT NOT NULL DEFAULT '',
  invoice_app_url TEXT NOT NULL DEFAULT '',
  brand_name TEXT NOT NULL DEFAULT 'Neocortex',
  brand_accent TEXT NOT NULL DEFAULT '#1463FF',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

INSERT INTO workspaces_new (
  id, name, slug, invoice_app_url, brand_name, brand_accent,
  created_at, updated_at
)
SELECT
  id, name, slug, invoice_app_url, brand_name, brand_accent,
  created_at, updated_at
FROM workspaces;

DROP TABLE workspaces;
ALTER TABLE workspaces_new RENAME TO workspaces;

CREATE UNIQUE INDEX idx_workspaces_slug ON workspaces (slug);

-- 3. Recreate the children from their original DDL and restore their rows.

CREATE TABLE workspace_memberships (
  id TEXT PRIMARY KEY NOT NULL,
  workspace_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
  user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  role TEXT NOT NULL DEFAULT 'ops',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

INSERT INTO workspace_memberships (
  id, workspace_id, user_id, role, created_at, updated_at
)
SELECT id, workspace_id, user_id, role, created_at, updated_at
FROM workspace_memberships_stash;

DROP TABLE workspace_memberships_stash;

CREATE UNIQUE INDEX idx_memberships_workspace_user
  ON workspace_memberships (workspace_id, user_id);
CREATE INDEX idx_memberships_user ON workspace_memberships (user_id);

CREATE TABLE workspace_invites (
  id TEXT PRIMARY KEY NOT NULL,
  workspace_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
  email TEXT NOT NULL DEFAULT '',
  role TEXT NOT NULL DEFAULT 'seller',
  token TEXT NOT NULL UNIQUE,
  invited_by TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'pending',
  expires_at TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

INSERT INTO workspace_invites (
  id, workspace_id, email, role, token, invited_by, status,
  expires_at, created_at, updated_at
)
SELECT
  id, workspace_id, email, role, token, invited_by, status,
  expires_at, created_at, updated_at
FROM workspace_invites_stash;

DROP TABLE workspace_invites_stash;

CREATE INDEX idx_invites_workspace ON workspace_invites (workspace_id, status);
CREATE INDEX idx_invites_token ON workspace_invites (token);

-- 4. outreach_handoffs: workspace_id default. ------------------------------

CREATE TABLE outreach_handoffs_new (
  id TEXT PRIMARY KEY NOT NULL,
  workspace_id TEXT NOT NULL DEFAULT 'ws_default',
  business_id TEXT NOT NULL,
  campaign_id TEXT NOT NULL DEFAULT '',
  dossier_id TEXT NOT NULL DEFAULT '',
  channel TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'queued',
  external_id TEXT NOT NULL DEFAULT '',
  payload_json TEXT NOT NULL DEFAULT '{}',
  result_json TEXT NOT NULL DEFAULT '{}',
  error TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

INSERT INTO outreach_handoffs_new (
  id, workspace_id, business_id, campaign_id, dossier_id, channel, status,
  external_id, payload_json, result_json, error, created_at, updated_at
)
SELECT
  id, workspace_id, business_id, campaign_id, dossier_id, channel, status,
  external_id, payload_json, result_json, error, created_at, updated_at
FROM outreach_handoffs;

DROP TABLE outreach_handoffs;
ALTER TABLE outreach_handoffs_new RENAME TO outreach_handoffs;

CREATE INDEX idx_outreach_handoffs_business
  ON outreach_handoffs (business_id, created_at);
CREATE INDEX idx_outreach_handoffs_channel_status
  ON outreach_handoffs (channel, status);
CREATE INDEX idx_outreach_handoffs_workspace
  ON outreach_handoffs (workspace_id, created_at);

-- 5. deals: workspace_id default. ------------------------------------------

CREATE TABLE deals_new (
  id TEXT PRIMARY KEY NOT NULL,
  workspace_id TEXT NOT NULL DEFAULT 'ws_default',
  business_id TEXT NOT NULL,
  title TEXT NOT NULL DEFAULT '',
  stage TEXT NOT NULL DEFAULT 'qualified',
  value_cents INTEGER NOT NULL DEFAULT 0,
  currency TEXT NOT NULL DEFAULT 'USD',
  owner_user_id TEXT NOT NULL DEFAULT '',
  notes TEXT NOT NULL DEFAULT '',
  proposal_id TEXT NOT NULL DEFAULT '',
  invoice_url TEXT NOT NULL DEFAULT '',
  closed_at TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

INSERT INTO deals_new (
  id, workspace_id, business_id, title, stage, value_cents, currency,
  owner_user_id, notes, proposal_id, invoice_url, closed_at,
  created_at, updated_at
)
SELECT
  id, workspace_id, business_id, title, stage, value_cents, currency,
  owner_user_id, notes, proposal_id, invoice_url, closed_at,
  created_at, updated_at
FROM deals;

DROP TABLE deals;
ALTER TABLE deals_new RENAME TO deals;

CREATE INDEX idx_deals_workspace_stage ON deals (workspace_id, stage);
CREATE INDEX idx_deals_business ON deals (business_id, updated_at);
CREATE INDEX idx_deals_owner ON deals (owner_user_id, stage);

-- 6. activities: workspace_id default. -------------------------------------

CREATE TABLE activities_new (
  id TEXT PRIMARY KEY NOT NULL,
  workspace_id TEXT NOT NULL DEFAULT 'ws_default',
  business_id TEXT NOT NULL DEFAULT '',
  deal_id TEXT NOT NULL DEFAULT '',
  actor_user_id TEXT NOT NULL DEFAULT '',
  kind TEXT NOT NULL,
  summary TEXT NOT NULL DEFAULT '',
  meta_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);

INSERT INTO activities_new (
  id, workspace_id, business_id, deal_id, actor_user_id, kind, summary,
  meta_json, created_at
)
SELECT
  id, workspace_id, business_id, deal_id, actor_user_id, kind, summary,
  meta_json, created_at
FROM activities;

DROP TABLE activities;
ALTER TABLE activities_new RENAME TO activities;

CREATE INDEX idx_activities_business ON activities (business_id, created_at);
CREATE INDEX idx_activities_deal ON activities (deal_id, created_at);
CREATE INDEX idx_activities_workspace ON activities (workspace_id, created_at);

-- 7. sales_reports: workspace_id default. ----------------------------------

CREATE TABLE sales_reports_new (
  id TEXT PRIMARY KEY NOT NULL,
  workspace_id TEXT NOT NULL DEFAULT 'ws_default',
  business_id TEXT NOT NULL,
  title TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'ready',
  r2_key TEXT NOT NULL DEFAULT '',
  public_path TEXT NOT NULL DEFAULT '',
  html_body TEXT NOT NULL DEFAULT '',
  brand_name TEXT NOT NULL DEFAULT '',
  created_by TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

INSERT INTO sales_reports_new (
  id, workspace_id, business_id, title, status, r2_key, public_path,
  html_body, brand_name, created_by, created_at, updated_at
)
SELECT
  id, workspace_id, business_id, title, status, r2_key, public_path,
  html_body, brand_name, created_by, created_at, updated_at
FROM sales_reports;

DROP TABLE sales_reports;
ALTER TABLE sales_reports_new RENAME TO sales_reports;

CREATE INDEX idx_sales_reports_business
  ON sales_reports (business_id, created_at);

-- 8. proposals: workspace_id default. --------------------------------------

CREATE TABLE proposals_new (
  id TEXT PRIMARY KEY NOT NULL,
  workspace_id TEXT NOT NULL DEFAULT 'ws_default',
  business_id TEXT NOT NULL,
  deal_id TEXT NOT NULL DEFAULT '',
  report_id TEXT NOT NULL DEFAULT '',
  title TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'draft',
  -- draft | sent | viewed | signed | declined | void
  body_html TEXT NOT NULL DEFAULT '',
  r2_key TEXT NOT NULL DEFAULT '',
  sign_token TEXT NOT NULL DEFAULT '',
  esign_provider TEXT NOT NULL DEFAULT 'local',
  esign_external_id TEXT NOT NULL DEFAULT '',
  signed_at TEXT NOT NULL DEFAULT '',
  signer_name TEXT NOT NULL DEFAULT '',
  signer_email TEXT NOT NULL DEFAULT '',
  created_by TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

INSERT INTO proposals_new (
  id, workspace_id, business_id, deal_id, report_id, title, status,
  body_html, r2_key, sign_token, esign_provider, esign_external_id,
  signed_at, signer_name, signer_email, created_by, created_at, updated_at
)
SELECT
  id, workspace_id, business_id, deal_id, report_id, title, status,
  body_html, r2_key, sign_token, esign_provider, esign_external_id,
  signed_at, signer_name, signer_email, created_by, created_at, updated_at
FROM proposals;

DROP TABLE proposals;
ALTER TABLE proposals_new RENAME TO proposals;

CREATE INDEX idx_proposals_business ON proposals (business_id, created_at);
CREATE INDEX idx_proposals_deal ON proposals (deal_id, status);
CREATE UNIQUE INDEX idx_proposals_sign_token ON proposals (sign_token);
