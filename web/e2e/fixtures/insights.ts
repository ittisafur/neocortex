import type { DigestInsight, FunnelInsight, SegmentsInsight } from "../../src/lib/types";

export const funnelInsight: FunnelInsight = {
  lifecycle: [
    { stage: "discovered", count: 12 },
    { stage: "outreach_ready", count: 4 },
    { stage: "won", count: 1 },
  ],
  handoffs: [],
  campaignId: null,
};

export const segmentsInsight: SegmentsInsight = {
  byIndustry: [
    { industry: "Bakery", leads: 6, engaged: 2, booked: 1 },
    { industry: "Bicycle shop", leads: 1, engaged: 0, booked: 0 },
    { industry: "unknown", leads: 2, engaged: 0, booked: 0 },
  ],
  byGeo: [{ state: "Oregon", city: "Portland", leads: 8, booked: 1 }],
  byGbp: [{ gbp_claim_status: "claimed", leads: 7, booked: 1 }],
  byScore: [{ score_band: "70-100", leads: 4, booked: 1 }],
};

export const digestInsight: DigestInsight = {
  generatedAt: "2026-12-20T12:00:00Z",
  funnel: funnelInsight,
  segments: segmentsInsight,
  angles: { angles: [{ angle: "Weekend cake orders", dossiers: 3, engaged: 1, booked: 1 }] },
  costs: {
    providerUsage: [{ provider: "google_places", units: 20, cost_usd: 1.2, events: 4 }],
    qualifiedLeads: 4,
    bookedCalls: 1,
    manyReachPushes: 0,
    notes: {},
  },
  learnings: ["Bakeries that cannot take weekend orders are worth a call."],
  atlasFeedbackHint: "Keep looking at shops that still book by phone.",
};
