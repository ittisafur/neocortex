-- Rows imported from the previous app carry UPPERCASE statuses, but every
-- query compares lowercase, so those leads read as "not researched".
--
-- campaigns.status is deliberately NOT normalised: it would switch autopilot
-- (paid searches every 6 hours) back on for the imported campaigns.

UPDATE businesses SET lifecycle_status = lower(lifecycle_status)
  WHERE lifecycle_status <> lower(lifecycle_status);
UPDATE business_research SET research_status = lower(research_status)
  WHERE research_status <> lower(research_status);
UPDATE business_enrichment SET enrich_status = lower(enrich_status)
  WHERE enrich_status <> lower(enrich_status);
UPDATE campaign_leads SET status = lower(status)
  WHERE status <> lower(status);
