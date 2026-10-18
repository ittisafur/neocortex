-- Neocortex Voice vertical: Sales Agent control-plane tables for call
-- dispatch, bookings, recordings, and agent runtime config.
-- Ported from sales-agent/src/db/schema.ts plus the lazily-created
-- `call_tasks` DDL in sales-agent/src/call-tasks.ts, with two deliberate
-- changes vs. the original:
--   1. Every optional column that was nullable there is NOT NULL
--      DEFAULT '' / DEFAULT 0 here — same convention as 0002_atlas.sql /
--      0003_scout.sql, required by the "never bind Python None" D1 FFI
--      bug documented in src/neocortex/db/d1.py. Repo code must follow the
--      same convention.
--   2. `call_tasks` gains `business_id TEXT NOT NULL DEFAULT ''` for the
--      Scout handoff (sales-agent had no such column; Scout's businesses
--      table is the join key). No FK is declared — sales-agent also kept
--      `company_profile_id` as a plain TEXT with no REFERENCES clause,
--      and neocortex keeps that loose coupling so Voice rows can exist
--      before/without an Atlas profile.
--
-- No `workspace_id` anywhere (sales-agent never had one either).
-- company_profiles / knowledge_* already live in 0002_atlas.sql — not
-- re-declared here. No FK from voice tables into Atlas/Scout tables.

CREATE TABLE IF NOT EXISTS call_tasks (
  id TEXT PRIMARY KEY NOT NULL,
  phone TEXT NOT NULL,
  lead_name TEXT NOT NULL DEFAULT '',
  company_name TEXT NOT NULL DEFAULT '',
  company_profile_id TEXT NOT NULL,
  business_id TEXT NOT NULL DEFAULT '',
  call_opener TEXT NOT NULL DEFAULT '',
  messaging_angle TEXT NOT NULL DEFAULT '',
  pain_points_json TEXT NOT NULL DEFAULT '[]',
  qualification_questions_json TEXT NOT NULL DEFAULT '[]',
  scout_handoff_id TEXT NOT NULL DEFAULT '',
  scout_callback_url TEXT NOT NULL DEFAULT '',
  scout_callback_secret TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'queued', -- queued | dialing | done | failed | cancelled
  room TEXT NOT NULL DEFAULT '',
  outcome TEXT NOT NULL DEFAULT '',
  error TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_call_tasks_status
  ON call_tasks (status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_call_tasks_phone_status
  ON call_tasks (phone, status);
CREATE INDEX IF NOT EXISTS idx_call_tasks_business
  ON call_tasks (business_id);

CREATE TABLE IF NOT EXISTS call_logs (
  id TEXT PRIMARY KEY NOT NULL,
  phone_number TEXT NOT NULL,
  lead_name TEXT NOT NULL DEFAULT '',
  outcome TEXT NOT NULL DEFAULT '',
  reason TEXT NOT NULL DEFAULT '',
  duration_seconds INTEGER NOT NULL DEFAULT 0,
  timestamp TEXT NOT NULL,
  transcript TEXT NOT NULL DEFAULT '',
  room TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_call_logs_timestamp
  ON call_logs (timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_call_logs_room
  ON call_logs (room);
CREATE INDEX IF NOT EXISTS idx_call_logs_phone
  ON call_logs (phone_number);

CREATE TABLE IF NOT EXISTS appointments (
  id TEXT PRIMARY KEY NOT NULL,
  name TEXT NOT NULL,
  phone TEXT NOT NULL,
  date TEXT NOT NULL,
  time TEXT NOT NULL,
  service TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'booked',
  created_at TEXT NOT NULL,
  timezone TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_appointments_created
  ON appointments (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_appointments_slot
  ON appointments (date, time, status);

CREATE TABLE IF NOT EXISTS recordings (
  id TEXT PRIMARY KEY NOT NULL,
  room TEXT NOT NULL,
  phone TEXT NOT NULL DEFAULT '',
  kind TEXT NOT NULL, -- jake | lead | mix
  r2_key TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_recordings_room
  ON recordings (room, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_recordings_phone
  ON recordings (phone, created_at DESC);

CREATE TABLE IF NOT EXISTS inbound_texts (
  id TEXT PRIMARY KEY NOT NULL,
  from_number TEXT NOT NULL,
  to_number TEXT NOT NULL,
  body TEXT NOT NULL,
  received_at TEXT NOT NULL,
  provider TEXT NOT NULL DEFAULT 'zadarma'
);

CREATE INDEX IF NOT EXISTS idx_inbound_texts_received
  ON inbound_texts (received_at DESC);
CREATE INDEX IF NOT EXISTS idx_inbound_texts_from
  ON inbound_texts (from_number, received_at DESC);

CREATE TABLE IF NOT EXISTS latency_metrics (
  id TEXT PRIMARY KEY NOT NULL,
  type TEXT NOT NULL,
  reply_gap_ms REAL NOT NULL DEFAULT 0,
  speech_ms REAL NOT NULL DEFAULT 0,
  completion_tokens INTEGER NOT NULL DEFAULT 0,
  prompt_tokens INTEGER NOT NULL DEFAULT 0,
  recorded_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_latency_metrics_recorded
  ON latency_metrics (recorded_at DESC);

CREATE TABLE IF NOT EXISTS runtime_settings (
  key TEXT PRIMARY KEY NOT NULL,
  value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS prompt_templates (
  id TEXT PRIMARY KEY NOT NULL,
  body TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS error_logs (
  id TEXT PRIMARY KEY NOT NULL,
  source TEXT NOT NULL,
  level TEXT NOT NULL DEFAULT 'error',
  message TEXT NOT NULL,
  detail TEXT NOT NULL DEFAULT '',
  timestamp TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_error_logs_timestamp
  ON error_logs (timestamp DESC);
