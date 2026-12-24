import type { Business } from "../../src/lib/types";
import type {
  ContactDto,
  DossierDto,
  EnrichmentDto,
  LeadScoreDto,
  ResearchDto,
  SourceDto,
} from "../../src/features/leads/types";

export type LeadScenarioId =
  | "strong"
  | "possible"
  | "skip"
  | "never"
  | "stale"
  | "failed"
  | "unchecked"
  | "writePitch";

function business(partial: Pick<Business, "id" | "name"> & Partial<Business>): Business {
  return {
    legal_name: partial.name,
    domain: "example.test",
    website_url: "https://example.test",
    industry: "Retail",
    description: "A local shop.",
    country: "US",
    state: "Oregon",
    city: "Portland",
    postal_code: "97201",
    address: "100 Example Street",
    latitude: 45.52,
    longitude: -122.68,
    phone: "+1 503 555 0100",
    google_place_id: "",
    apollo_org_id: "",
    employee_count: 8,
    business_status: "OPERATIONAL",
    google_maps_uri: "https://maps.example.test/place",
    rating: 4.6,
    review_count: 42,
    photo_count: 12,
    gbp_claim_status: "claimed",
    gbp_claim_checked_at: "2026-11-01T00:00:00Z",
    gbp_claim_raw_snippet: "",
    source: "google_places",
    lifecycle_status: "outreach_ready",
    created_at: "2026-10-01T00:00:00Z",
    updated_at: "2026-12-01T00:00:00Z",
    research_status: "completed",
    ...partial,
  };
}

export const businesses = {
  strong: business({
    id: "biz_harbor_pine",
    name: "Harbor & Pine Bakery",
    legal_name: "Harbor and Pine Bakery LLC",
    domain: "harborpine.example.test",
    website_url: "https://harborpine.example.test",
    industry: "Bakery",
    description: "Neighborhood bakery with custom cakes.",
    city: "Portland",
    address: "418 Harbor Street",
    phone: "+1 503 555 0148",
    rating: 4.8,
    review_count: 126,
    verdict: "strong",
    verdict_score: 86,
    headline: "Busy bakery with no online ordering.",
  }),
  possible: business({
    id: "biz_maple_cycles",
    name: "Maple Street Cycles",
    domain: "maplestreetcycles.example.test",
    website_url: "https://maplestreetcycles.example.test",
    industry: "Bicycle shop",
    city: "Eugene",
    phone: "+1 541 555 0190",
    verdict: "possible",
    verdict_score: 61,
    headline: "Repair shop that still books by phone.",
  }),
  skip: business({
    id: "biz_dusty_lantern",
    name: "Dusty Lantern Antiques",
    domain: "dustylantern.example.test",
    website_url: "https://dustylantern.example.test",
    industry: "Antiques",
    city: "Salem",
    phone: "+1 503 555 0177",
    lifecycle_status: "qualified",
    verdict: "skip",
    verdict_score: 22,
    headline: "They already have a full-time marketer and are not looking for help.",
  }),
  never: business({
    id: "biz_northwind_roofing",
    name: "Northwind Roofing",
    domain: "northwindroofing.example.test",
    website_url: "https://northwindroofing.example.test",
    industry: "Roofing",
    city: "Bend",
    phone: "+1 541 555 0133",
    lifecycle_status: "discovered",
    research_status: "",
  }),
  stale: business({
    id: "biz_cedar_florist",
    name: "Cedar & Co Florist",
    domain: "cedarflorist.example.test",
    website_url: "https://cedarflorist.example.test",
    industry: "Florist",
    city: "Corvallis",
    phone: "+1 541 555 0162",
    verdict: "strong",
    verdict_score: 80,
    headline: "Wedding florist whose site still lists last year's prices.",
  }),
  failed: business({
    id: "biz_brightwell_plumbing",
    name: "Brightwell Plumbing",
    domain: "brightwellplumbing.example.test",
    website_url: "https://brightwellplumbing.example.test",
    industry: "Plumbing",
    city: "Medford",
    phone: "+1 541 555 0114",
    verdict: "possible",
    verdict_score: 50,
    headline: "The last analysis did not finish.",
  }),
  unchecked: business({
    id: "biz_oakridge_vet",
    name: "Oakridge Veterinary",
    domain: "oakridgevet.example.test",
    website_url: "https://oakridgevet.example.test",
    industry: "Veterinary",
    city: "Ashland",
    phone: "+1 541 555 0188",
    verdict: "strong",
    verdict_score: 78,
    headline: "Clinic with a clear booking gap.",
  }),
  writePitch: business({
    id: "biz_lumen_yoga",
    name: "Lumen Yoga Studio",
    domain: "lumenyoga.example.test",
    website_url: "https://lumenyoga.example.test",
    industry: "Yoga studio",
    city: "Portland",
    phone: "+1 503 555 0121",
    verdict: "possible",
    verdict_score: 64,
    headline: "Studio that still takes class bookings by voicemail.",
  }),
} as const satisfies Record<LeadScenarioId, Business>;

export function sourceFor(businessId: string): SourceDto {
  return {
    id: `src_${businessId}`,
    business_id: businessId,
    provider: "google_places",
    provider_record_id: `place_${businessId}`,
    first_seen_at: "2026-10-01T00:00:00Z",
    last_seen_at: "2026-12-01T00:00:00Z",
  };
}

export function researchFor(business: Business, status = "completed"): ResearchDto {
  return {
    id: `res_${business.id}`,
    business_id: business.id,
    research_status: status,
    research_summary: `${business.name} publishes hours, a short menu of services, and a phone number.`,
    website_status: status === "failed" ? "failed" : "ok",
    website_title: `${business.name} | Home`,
    website_technology: "WordPress",
  };
}

export function scoreFor(business: Business): LeadScoreDto {
  return {
    id: `score_${business.id}`,
    business_id: business.id,
    overall_score: 72,
    fit_score: 80,
    need_score: 70,
    timing_score: 65,
    contactability_score: 74,
    service_fit_score: 77,
    confidence_score: 68,
    explanation: [
      { label: "Has a website", delta: 8 },
      { label: "Phone listed", delta: 6 },
    ],
  };
}

export function contactsFor(business: Business): ContactDto[] {
  return [
    {
      id: `ctc_${business.id}_owner`,
      business_id: business.id,
      full_name: "Jordan Hale",
      title: "Owner",
      email: `jordan@${business.domain}`,
      phone: business.phone,
      linkedin_url: "https://www.linkedin.com/in/jordan-hale-example",
      is_primary: 1,
      source_provider: "website",
    },
  ];
}

export function enrichmentFor(business: Business): EnrichmentDto {
  return {
    id: `enr_${business.id}`,
    business_id: business.id,
    enrich_status: "completed",
    contacts_found: 1,
    summary: "Found the owner on the website.",
    enriched_at: "2026-12-01T00:00:00Z",
  };
}

export function dossierFor(business: Business): DossierDto {
  return {
    id: `dos_${business.id}`,
    business_id: business.id,
    status: "ready",
    angle: "They lose weekend orders because the site cannot take them.",
    call_opener: `Hi, I was looking at ${business.name} and noticed customers still have to call to place an order.`,
    email_snippet: "Quick idea for taking weekend orders online.",
    talk_track: ["Ask how weekend orders come in today."],
    gbp_gaps: ["No booking link"],
    pain_summary: ["Orders still come in by phone."],
    opportunity_summary: ["A simple order page would catch weekend demand."],
  };
}
