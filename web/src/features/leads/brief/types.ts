/** Stored lead brief from GET /api/businesses/{id}/brief. */

export type BriefStatus = "ready" | "stale" | "failed";
export type BriefVerdict = "strong" | "possible" | "skip";
export type CheckRating = "good" | "mixed" | "poor" | "unknown";

export type BriefFact = {
  label: string;
  value: string;
  source: string;
};

export type BriefClaim = {
  text: string;
  evidence: string[];
};

export type BriefCheck = {
  rating: CheckRating | string;
  reason: string;
  evidence: string[];
};

export type BriefService = {
  key: string;
  label: string;
  reason: string;
  evidence: string[];
  confidence: number;
  offered: boolean;
  profile_service: string;
};

export type BriefAngle = {
  id: string;
  title: string;
  hook: string;
  cost: string;
  why_now: string;
  service_key: string;
  evidence: string[];
  avoid: string;
};

export type BriefObjection = {
  objection: string;
  answer: string;
};

export type BriefPitch = {
  angle_id: string;
  call_opener: string;
  email_subject: string;
  email_body: string;
  follow_up: string;
  objections: BriefObjection[];
  next_step: string;
};

export type BriefAnalysis = {
  what_they_do: BriefClaim;
  who_they_serve: BriefClaim;
  how_customers_reach_them: BriefClaim;
  working: BriefClaim[];
  missing: BriefClaim[];
  unknown: string[];
  first_job?: { offer: string; why: string; then: string; evidence: string[] };
};

export type BriefQualification = {
  fit: BriefCheck;
  need: BriefCheck;
  ability_to_pay: BriefCheck;
  reachable: BriefCheck;
  timing: BriefCheck;
  blockers: BriefClaim[];
  questions: string[];
};

export type LeadBrief = {
  id: string;
  business_id: string;
  status: BriefStatus | string;
  verdict: BriefVerdict | string;
  verdict_score: number;
  headline: string;
  analysis: BriefAnalysis;
  qualification: BriefQualification;
  services: BriefService[];
  angles: BriefAngle[];
  pitch: BriefPitch | null;
  facts: Record<string, BriefFact>;
  models: { brief?: string; check?: string; pitch?: string };
  input_hash: string;
  error: string;
  created_at: string;
  updated_at: string;
};

export type ListService = {
  key: string;
  label: string;
  reason: string;
  offered: boolean;
};

export const SERVICE_OPTIONS: { key: string; label: string }[] = [
  { key: "website", label: "Website" },
  { key: "seo", label: "SEO" },
  { key: "google_profile", label: "Google profile" },
  { key: "reviews", label: "Reviews" },
  { key: "booking", label: "Online booking" },
  { key: "lead_capture", label: "Lead capture" },
  { key: "chatbot", label: "Chatbot" },
  { key: "automation", label: "Automation" },
  { key: "crm", label: "CRM" },
  { key: "voice_agent", label: "AI phone agent" },
];

export const CHECK_ORDER: { key: keyof Omit<BriefQualification, "blockers" | "questions">; label: string }[] =
  [
    { key: "fit", label: "Fit" },
    { key: "need", label: "Need" },
    { key: "ability_to_pay", label: "Ability to pay" },
    { key: "reachable", label: "Reachable" },
    { key: "timing", label: "Timing" },
  ];
