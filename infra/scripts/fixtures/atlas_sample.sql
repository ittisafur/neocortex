-- Tiny synthetic Atlas dump for transform unit tests (not production data).
INSERT INTO company_profiles (id, name, description, service_areas, pricing, hours, guarantees, benefits, booking_rules, prohibited_claims, sales_tone, services_json, faqs_json, qualification_questions_json, objection_responses_json, escalation_phone, escalation_email, website_url, created_at, updated_at) VALUES
  ('cp_1', 'Acme HVAC', NULL, '', '', '', '', '', '', '', '', '[]', '[]', '[]', '[]', NULL, '', 'https://acme.example', '2024-01-01T00:00:00Z', '2024-01-02T00:00:00Z');

INSERT INTO knowledge_documents (id, profile_id, filename, r2_key, content_type, byte_size, status, version, active, error, uploaded_at, processed_at) VALUES
  ('kd_1', 'cp_1', 'guide.pdf', 'r2/guide.pdf', 'application/pdf', 1024, 'ready', 1, 1, NULL, '2024-01-01T00:00:00Z', NULL);

INSERT INTO knowledge_chunks (id, document_id, profile_id, chunk_index, text, created_at) VALUES
  ('kc_1', 'kd_1', 'cp_1', 0, 'Acme services residential HVAC.', '2024-01-01T00:00:00Z');

INSERT INTO icps (id, profile_id, version, status, title, prompt, icp_json, approved_at, created_at, updated_at) VALUES
  ('icp_1', 'cp_1', 1, 'draft', 'Homeowners', '', '{}', NULL, '2024-01-01T00:00:00Z', '2024-01-01T00:00:00Z');
