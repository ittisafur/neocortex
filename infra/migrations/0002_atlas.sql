-- Neocortex Atlas vertical: company knowledge + versioned ICPs.
-- Ported from atlas-legacy/migrations/0001_init.sql (the pre-merge Atlas
-- Worker), with one deliberate change: every optional column that was
-- nullable there is NOT NULL DEFAULT '' / DEFAULT 0 here. D1 bind() cannot
-- accept Python None under the current workers-py + D1 FFI path (see the
-- KNOWN BUG comment above D1Error in src/neocortex/db/d1.py) — "no value"
-- is represented as '' for TEXT and 0 for INTEGER throughout this schema,
-- never NULL. Repo code must follow the same convention.

CREATE TABLE IF NOT EXISTS company_profiles (
  id TEXT PRIMARY KEY NOT NULL,
  name TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  service_areas TEXT NOT NULL DEFAULT '',
  pricing TEXT NOT NULL DEFAULT '',
  hours TEXT NOT NULL DEFAULT '',
  guarantees TEXT NOT NULL DEFAULT '',
  benefits TEXT NOT NULL DEFAULT '',
  booking_rules TEXT NOT NULL DEFAULT '',
  prohibited_claims TEXT NOT NULL DEFAULT '',
  sales_tone TEXT NOT NULL DEFAULT '',
  services_json TEXT NOT NULL DEFAULT '[]',
  faqs_json TEXT NOT NULL DEFAULT '[]',
  qualification_questions_json TEXT NOT NULL DEFAULT '[]',
  objection_responses_json TEXT NOT NULL DEFAULT '[]',
  escalation_phone TEXT NOT NULL DEFAULT '',
  escalation_email TEXT NOT NULL DEFAULT '',
  website_url TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_company_profiles_updated
  ON company_profiles (updated_at DESC);

CREATE TABLE IF NOT EXISTS knowledge_documents (
  id TEXT PRIMARY KEY NOT NULL,
  profile_id TEXT NOT NULL REFERENCES company_profiles(id) ON DELETE CASCADE,
  filename TEXT NOT NULL,
  r2_key TEXT NOT NULL,
  content_type TEXT NOT NULL DEFAULT 'application/pdf',
  byte_size INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'pending', -- pending | processing | ready | error
  version INTEGER NOT NULL DEFAULT 1,
  active INTEGER NOT NULL DEFAULT 1, -- SQLite boolean convention: 0/1
  error TEXT NOT NULL DEFAULT '',
  uploaded_at TEXT NOT NULL,
  processed_at TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_knowledge_documents_profile
  ON knowledge_documents (profile_id, uploaded_at DESC);

-- Plaintext chunks for local/fallback search + Vectorize id mapping.
-- `id` here is also used as the Vectorize vector id for the matching chunk.
CREATE TABLE IF NOT EXISTS knowledge_chunks (
  id TEXT PRIMARY KEY NOT NULL,
  document_id TEXT NOT NULL REFERENCES knowledge_documents(id) ON DELETE CASCADE,
  profile_id TEXT NOT NULL REFERENCES company_profiles(id) ON DELETE CASCADE,
  chunk_index INTEGER NOT NULL,
  text TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_knowledge_chunks_profile
  ON knowledge_chunks (profile_id);
CREATE INDEX IF NOT EXISTS idx_knowledge_chunks_document
  ON knowledge_chunks (document_id);

CREATE TABLE IF NOT EXISTS icps (
  id TEXT PRIMARY KEY NOT NULL,
  profile_id TEXT NOT NULL REFERENCES company_profiles(id) ON DELETE CASCADE,
  version INTEGER NOT NULL DEFAULT 1,
  status TEXT NOT NULL DEFAULT 'draft', -- draft | approved | archived
  title TEXT NOT NULL DEFAULT '',
  prompt TEXT NOT NULL DEFAULT '',
  icp_json TEXT NOT NULL DEFAULT '{}',
  approved_at TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_icps_profile
  ON icps (profile_id, version DESC);
CREATE INDEX IF NOT EXISTS idx_icps_status
  ON icps (status, updated_at DESC);
