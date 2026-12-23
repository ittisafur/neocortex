-- Calling compliance: a suppression ("do not contact") list that is checked
-- before every outbound AI call, and a per-task record of the documented
-- consent that allows calling a number other than the business's main line.

CREATE TABLE IF NOT EXISTS suppressions (
  id TEXT PRIMARY KEY NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('phone', 'email', 'domain')),
  value TEXT NOT NULL,
  reason TEXT NOT NULL DEFAULT '',
  source TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  UNIQUE (kind, value)
);

-- Free-text reference to the consent record (e.g. "inbound form 2026-12-01").
-- Empty = no consent on file, so only the business's main line may be called.
ALTER TABLE call_tasks ADD COLUMN consent_ref TEXT NOT NULL DEFAULT '';
