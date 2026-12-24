/** Hand-written API entity shapes (no OpenAPI). Matches D1 + route mappers. */

export type UserRole = "operator" | "admin" | "superadmin" | "demo";

export type User = {
  id: string;
  email: string;
  name: string;
  role: UserRole | string;
  expires_at?: string;
  created_at?: string;
};

export type CampaignGeography = {
  country?: string;
  states?: string[];
  cities?: string[];
  /** City name -> state name, when known. */
  city_states?: Record<string, string>;
};

export type CampaignFilters = {
  companySizeMin?: number;
  companySizeMax?: number;
  targetDecisionMakers?: string[];
  targetServices?: string[];
  maxResults?: number;
};

export type Campaign = {
  id: string;
  name: string;
  description: string;
  industry: string;
  industries: string[];
  geography: CampaignGeography;
  filters: CampaignFilters;
  status: string;
  atlas_icp_id: string;
  atlas_icp_json: Record<string, unknown> | string;
  atlas_profile_id: string;
  autopilot_enabled: boolean;
  autopilot_target_leads: number;
  autopilot_min_score: number;
  created_at: string;
  updated_at: string;
};

export type CampaignStats = {
  total: number;
  by_status?: Record<string, number>;
};

export type Business = {
  id: string;
  name: string;
  legal_name: string;
  domain: string;
  website_url: string;
  industry: string;
  description: string;
  country: string;
  state: string;
  city: string;
  postal_code: string;
  address: string;
  latitude: number;
  longitude: number;
  phone: string;
  google_place_id: string;
  apollo_org_id: string;
  employee_count: number;
  business_status: string;
  google_maps_uri: string;
  rating: number;
  review_count: number;
  photo_count: number;
  gbp_claim_status: string;
  gbp_claim_checked_at: string;
  gbp_claim_raw_snippet: string;
  source: string;
  lifecycle_status: string;
  created_at: string;
  updated_at: string;
  research_status?: string;
  verdict?: string;
  verdict_score?: number;
  headline?: string;
  services?: Array<{ key: string; label: string; reason: string; offered: boolean }>;
  overall_score?: number;
  score_explanation?: Array<{ label: string; delta: number }>;
  has_email?: boolean;
};

/** company_profiles row (Atlas knowledge profile). */
/** Who the profile sells as: an independent freelancer ("I") or an agency ("we"). */
export type ProfileKind = "freelancer" | "agency";

export const PROFILE_KIND_LABELS: Record<ProfileKind, string> = {
  freelancer: "Freelancer",
  agency: "Agency",
};

export type Profile = {
  id: string;
  name: string;
  kind: ProfileKind;
  description: string;
  service_areas: string;
  pricing: string;
  hours: string;
  guarantees: string;
  benefits: string;
  booking_rules: string;
  prohibited_claims: string;
  sales_tone: string;
  services_json: string | unknown[];
  faqs_json: string | unknown[];
  qualification_questions_json: string | unknown[];
  objection_responses_json: string | unknown[];
  escalation_phone: string;
  escalation_email: string;
  website_url: string;
  created_at: string;
  updated_at: string;
};

export type KnowledgeDocument = {
  id: string;
  profile_id: string;
  filename: string;
  r2_key: string;
  content_type: string;
  byte_size: number;
  status: string;
  version: number;
  active: number;
  error: string;
  uploaded_at: string;
  processed_at: string;
};

export type Icp = {
  id: string;
  profile_id: string;
  version: number;
  status: string;
  title: string;
  prompt: string;
  icp_json: string | Record<string, unknown>;
  approved_at: string;
  created_at: string;
  updated_at: string;
};

export type CallTask = {
  id: string;
  phone: string;
  lead_name: string;
  company_name: string;
  company_profile_id: string;
  business_id: string;
  call_opener: string;
  messaging_angle: string;
  pain_points_json: string | unknown[];
  qualification_questions_json: string | unknown[];
  scout_handoff_id: string;
  scout_callback_url: string;
  scout_callback_secret: string;
  status: string;
  room: string;
  outcome: string;
  error: string;
  created_at: string;
  updated_at: string;
};

export type CallLog = {
  id: string;
  phone_number: string;
  lead_name: string;
  outcome: string;
  reason: string;
  duration_seconds: number;
  timestamp: string;
  transcript: string;
  room: string;
};

export type Appointment = {
  id: string;
  name: string;
  phone: string;
  date: string;
  time: string;
  service: string;
  status: string;
  created_at: string;
  timezone: string;
};

export type Job = {
  id: string;
  type: string;
  status: string;
  entity_type: string | null;
  entity_id: string | null;
  workflow_instance_id: string | null;
  payload_json: string | Record<string, unknown>;
  error: string | null;
  created_at: string;
  updated_at: string;
};

export type FunnelStage = {
  stage: string;
  count: number;
};

export type FunnelInsight = {
  lifecycle: FunnelStage[];
  handoffs: unknown[];
  campaignId: string | null;
};

export type SegmentByIndustry = {
  industry: string;
  leads: number;
  engaged: number;
  booked: number;
};

export type SegmentByGeo = {
  state: string;
  city: string;
  leads: number;
  booked: number;
};

export type SegmentByGbp = {
  gbp_claim_status: string;
  leads: number;
  booked: number;
};

export type SegmentByScore = {
  score_band: string;
  leads: number;
  booked: number;
};

export type SegmentsInsight = {
  byIndustry: SegmentByIndustry[];
  byGeo: SegmentByGeo[];
  byGbp: SegmentByGbp[];
  byScore: SegmentByScore[];
};

export type DigestInsight = {
  generatedAt: string;
  funnel: FunnelInsight;
  segments: SegmentsInsight;
  angles: { angles: Array<{ angle: string; dossiers: number; engaged: number; booked: number }> };
  costs: {
    providerUsage: Array<{
      provider: string;
      units: number;
      cost_usd: number;
      events: number;
    }>;
    qualifiedLeads: number;
    bookedCalls: number;
    manyReachPushes: number;
    notes: Record<string, number>;
  };
  learnings: string[];
  atlasFeedbackHint: string;
};

/** Convenience alias for insight payloads siblings may import. */
export type Insight = FunnelInsight | SegmentsInsight | DigestInsight;
