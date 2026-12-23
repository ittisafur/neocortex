/** Local shapes for Scout API responses (snake_case from Python repos). */

export type CampaignStatsDto = {
  businesses_discovered: number;
  websites_found: number;
  researched: number;
  analyzed: number;
  qualified_leads: number;
  contacts_found: number;
  jobs_pending: number;
  jobs_failed: number;
  needs_review?: number;
};

export type ResearchDto = {
  id: string;
  business_id: string;
  research_status: string;
  research_summary: string;
  website_status: string;
  website_title: string;
  website_technology: string;
  evidence_json?: string;
};

export type LeadScoreDto = {
  id: string;
  business_id: string;
  overall_score: number;
  fit_score: number;
  need_score: number;
  timing_score: number;
  contactability_score: number;
  service_fit_score: number;
  confidence_score: number;
  explanation: Array<{ label: string; delta: number }>;
};

export type ContactDto = {
  id: string;
  business_id: string;
  full_name: string;
  title: string;
  email: string;
  phone: string;
  linkedin_url: string;
  is_primary: number | boolean;
  source_provider: string;
};

export type EnrichmentDto = {
  id: string;
  business_id: string;
  enrich_status: string;
  contacts_found: number;
  summary: string;
  enriched_at: string;
};

export type DossierDto = {
  id: string;
  business_id: string;
  status: string;
  angle: string;
  call_opener: string;
  email_snippet: string;
  talk_track: string[];
  gbp_gaps: string[];
  pain_summary: string[];
  opportunity_summary: string[];
};

export type SourceDto = {
  id: string;
  business_id: string;
  provider: string;
  provider_record_id: string;
  raw_reference?: string;
  first_seen_at?: string;
  last_seen_at?: string;
};
