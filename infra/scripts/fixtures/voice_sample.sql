-- Tiny synthetic sales-agent (legacy voice app) dump for transform unit tests.
INSERT INTO runtime_settings (key, value) VALUES
  ('outbound_enabled', 'true');

INSERT INTO prompt_templates (id, body, updated_at) VALUES
  ('default', 'You are Jake.', '2024-01-01T00:00:00Z');

INSERT INTO call_logs (id, phone_number, lead_name, outcome, reason, duration_seconds, timestamp, transcript, room) VALUES
  ('log_1', '+15125550100', NULL, 'no_answer', NULL, NULL, '2024-01-03T12:00:00Z', NULL, 'room_1');

INSERT INTO recordings (id, room, phone, kind, r2_key, created_at) VALUES
  ('rec_1', 'room_1', NULL, 'mix', 'r2/rec_1.ogg', '2024-01-03T12:05:00Z');

INSERT INTO appointments (id, name, phone, date, time, service, status, created_at, timezone) VALUES
  ('appt_1', 'Pat Lee', '+15125550100', '2024-01-10', '10:00', 'consult', 'booked', '2024-01-03T12:10:00Z', NULL);

INSERT INTO latency_metrics (id, type, reply_gap_ms, speech_ms, completion_tokens, prompt_tokens, recorded_at) VALUES
  ('lat_1', 'turn', NULL, NULL, NULL, NULL, '2024-01-03T12:00:01Z');

INSERT INTO error_logs (id, source, level, message, detail, timestamp) VALUES
  ('err_1', 'worker', 'error', 'dial failed', NULL, '2024-01-03T12:00:02Z');

INSERT INTO inbound_texts (id, from_number, to_number, body, received_at, provider) VALUES
  ('txt_1', '+15125550100', '+15125550999', 'STOP', '2024-01-03T13:00:00Z', 'zadarma');

-- Source call_tasks has no business_id column — transform must add ''.
INSERT INTO call_tasks (id, phone, lead_name, company_name, company_profile_id, call_opener, messaging_angle, pain_points_json, qualification_questions_json, scout_handoff_id, scout_callback_url, scout_callback_secret, status, room, outcome, error, created_at, updated_at) VALUES
  ('task_1', '+15125550100', 'Pat Lee', 'Cool Air Co', 'cp_1', 'Hi Pat', '', '[]', '[]', '', '', '', 'queued', '', '', '', '2024-01-03T11:00:00Z', '2024-01-03T11:00:00Z');

-- Must be ignored (Atlas is source of truth for profiles)
INSERT INTO company_profiles (id, name, description, created_at, updated_at) VALUES
  ('cp_sa_empty', 'Should Not Import', '', '2024-01-01T00:00:00Z', '2024-01-01T00:00:00Z');

-- Must be ignored (Better Auth)
INSERT INTO "user" (id, name, email, email_verified, created_at, updated_at) VALUES
  ('u_1', 'Ops', 'ops@example.com', 1, 0, 0);
