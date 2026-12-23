-- Re-enrichment merges into existing contacts instead of wiping them.
--   manual_override: set when a person edits a contact by hand; enrichment
--                    never modifies such a row.
--   stale:           the latest enrichment run did not see this contact; it
--                    stays visible (sorted last) rather than being deleted.

ALTER TABLE contacts ADD COLUMN manual_override INTEGER NOT NULL DEFAULT 0;
ALTER TABLE contacts ADD COLUMN stale INTEGER NOT NULL DEFAULT 0;

-- Remove duplicate (business, email) rows (keep the oldest) so the unique
-- index below can be created on databases that already have some.
DELETE FROM contacts
WHERE email <> ''
  AND rowid NOT IN (
    SELECT MIN(rowid) FROM contacts WHERE email <> '' GROUP BY business_id, email
  );

CREATE UNIQUE INDEX IF NOT EXISTS ux_contacts_business_email
  ON contacts (business_id, email) WHERE email <> '';
