-- A company profile describes either an independent freelancer or a small
-- agency. Prompts use this to pick first-person singular ("I") vs team ("we")
-- framing. Existing rows read as 'freelancer' via the column default.
-- Checked against the live schema on 2026-12-07: company_profiles has no
-- column that already encodes this, so a new one is added. Plain ADD COLUMN
-- (no IF NOT EXISTS-style guard): if the column somehow already exists the
-- migration fails loudly instead of silently no-op'ing.
ALTER TABLE company_profiles
  ADD COLUMN kind TEXT NOT NULL DEFAULT 'freelancer'
  CHECK (kind IN ('freelancer', 'agency'));
