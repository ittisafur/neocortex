import type { Profile } from "../../src/lib/types";

function profile(partial: Pick<Profile, "id" | "name" | "kind">): Profile {
  return {
    description: "Independent studio that builds sites for local shops.",
    service_areas: "Portland, Oregon",
    pricing: "Fixed project fees",
    hours: "Weekdays 9 to 5",
    guarantees: "",
    benefits: "",
    booking_rules: "",
    prohibited_claims: "",
    sales_tone: "Plain and friendly",
    services_json: [],
    faqs_json: [],
    qualification_questions_json: [],
    objection_responses_json: [],
    escalation_phone: "",
    escalation_email: "",
    website_url: "https://studio.example.test",
    created_at: "2026-02-01T00:00:00Z",
    updated_at: "2026-02-01T00:00:00Z",
    ...partial,
  };
}

export const studioProfile = profile({
  id: "profile_studio",
  name: "Rivera Studio",
  kind: "freelancer",
});

export const agencyProfile = profile({
  id: "profile_agency",
  name: "North Desk Agency",
  kind: "agency",
});

export const profiles: Profile[] = [studioProfile, agencyProfile];
