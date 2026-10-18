-- Tiny synthetic Scout dump for transform unit tests (not production data).
INSERT INTO campaigns (id, workspace_id, name, description, industry, geography_json, filters_json, status, atlas_icp_id, atlas_icp_json, atlas_profile_id, autopilot_enabled, autopilot_target_leads, autopilot_min_score, created_at, updated_at) VALUES
  ('camp_1', 'ws_default', 'Austin HVAC', NULL, 'hvac', '{}', '{}', 'active', NULL, NULL, 'cp_1', 0, 40, 0.55, '2024-01-01T00:00:00Z', '2024-01-01T00:00:00Z');

INSERT INTO businesses (id, workspace_id, name, legal_name, domain, website_url, industry, description, country, state, city, postal_code, address, latitude, longitude, phone, google_place_id, apollo_org_id, employee_count, business_status, google_maps_uri, rating, review_count, photo_count, gbp_claim_status, gbp_claim_checked_at, gbp_claim_raw_snippet, source, lifecycle_status, created_at, updated_at) VALUES
  ('biz_1', 'ws_default', 'Cool Air Co', NULL, 'coolair.example', 'https://coolair.example', 'hvac', NULL, 'US', 'TX', 'Austin', NULL, NULL, 30.27, -97.74, '5125550100', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, 'google_places', 'discovered', '2024-01-01T00:00:00Z', '2024-01-01T00:00:00Z');

INSERT INTO business_sources (id, business_id, provider, provider_record_id, raw_reference, first_seen_at, last_seen_at) VALUES
  ('bs_1', 'biz_1', 'google_places', 'place_1', NULL, '2024-01-01T00:00:00Z', '2024-01-01T00:00:00Z');

INSERT INTO campaign_leads (id, campaign_id, business_id, status, added_at) VALUES
  ('cl_1', 'camp_1', 'biz_1', 'discovered', '2024-01-01T00:00:00Z');

INSERT INTO business_research (id, business_id, website_status, website_title, website_technology, ssl_enabled, mobile_score, performance_score, seo_score, conversion_score, lead_capture_score, technical_score, has_contact_form, has_booking, has_chat, has_online_payment, has_analytics, has_social_links, has_phone_cta, has_email_cta, has_google_profile, signals_json, evidence_json, pages_json, research_summary, content_hash, research_status, researched_at, created_at, updated_at) VALUES
  ('br_1', 'biz_1', 'ok', 'Cool Air', NULL, 1, NULL, NULL, NULL, NULL, NULL, NULL, 1, 0, 0, 0, 0, 0, 1, 0, 1, '{}', '[]', '[]', NULL, NULL, 'completed', '2024-01-02T00:00:00Z', '2024-01-01T00:00:00Z', '2024-01-02T00:00:00Z');

INSERT INTO contacts (id, business_id, full_name, first_name, last_name, title, email, email_status, phone, linkedin_url, source_provider, confidence, is_primary, verified_at, enriched_at, created_at, updated_at) VALUES
  ('ct_1', 'biz_1', 'Pat Lee', 'Pat', 'Lee', 'Owner', NULL, 'unknown', '5125550100', NULL, 'manual', NULL, 1, NULL, '2024-01-02T00:00:00Z', '2024-01-02T00:00:00Z', '2024-01-02T00:00:00Z');

INSERT INTO business_enrichment (id, business_id, enrich_status, contacts_found, summary, content_hash, enriched_at, created_at, updated_at) VALUES
  ('be_1', 'biz_1', 'completed', 1, NULL, NULL, '2024-01-02T00:00:00Z', '2024-01-02T00:00:00Z', '2024-01-02T00:00:00Z');

INSERT INTO pain_points (id, business_id, category, title, description, evidence, confidence, source, created_at) VALUES
  ('pp_1', 'biz_1', 'web', 'Weak CTA', NULL, NULL, 0.8, 'ai', '2024-01-02T00:00:00Z');

INSERT INTO opportunities (id, business_id, service_category, title, description, estimated_value_low, estimated_value_high, confidence, evidence, created_at) VALUES
  ('op_1', 'biz_1', 'seo', 'Local SEO', NULL, NULL, NULL, 0.7, NULL, '2024-01-02T00:00:00Z');

INSERT INTO lead_scores (id, business_id, overall_score, fit_score, need_score, timing_score, contactability_score, service_fit_score, confidence_score, explanation_json, model_version, scored_at) VALUES
  ('ls_1', 'biz_1', 0.72, 0.7, 0.8, 0.6, 0.75, 0.7, 0.65, NULL, NULL, '2024-01-02T00:00:00Z');

INSERT INTO lead_dossiers (id, workspace_id, business_id, campaign_id, status, angle, call_opener, email_snippet, talk_track_json, gbp_gaps_json, pain_summary_json, opportunity_summary_json, contact_json, icp_snapshot_json, raw_json, created_at, updated_at) VALUES
  ('ld_1', 'ws_default', 'biz_1', 'camp_1', 'draft', NULL, 'Hi Pat', NULL, '[]', '[]', '[]', '[]', NULL, NULL, NULL, '2024-01-02T00:00:00Z', '2024-01-02T00:00:00Z');

-- Must be ignored by transform
INSERT INTO outreach_handoffs (id, workspace_id, business_id, campaign_id, dossier_id, channel, status, created_at, updated_at) VALUES
  ('oh_1', 'ws_default', 'biz_1', 'camp_1', 'ld_1', 'voice', 'queued', '2024-01-02T00:00:00Z', '2024-01-02T00:00:00Z');
