import type {
  BriefAnalysis,
  BriefAngle,
  BriefPitch,
  BriefQualification,
  BriefService,
  LeadBrief,
} from "../../src/features/leads/brief/types";
import { businesses, type LeadScenarioId } from "./businesses";

export const STRONG_PROOF_LABEL = "Hours listed on the homepage";
export const STRONG_PROOF_VALUE = "Open Tuesday to Sunday, 7am to 3pm.";
export const STRONG_FIRST_JOB = "A weekend cake pre-order page";
export const STRONG_QUESTION = "How do weekend cake orders come in today?";
export const STRONG_OPENER =
  "Hi Jordan, I saw Harbor and Pine still takes weekend cake orders by phone.";
export const STRONG_EMAIL_SUBJECT = "Weekend cake orders without the phone tag";
export const STRONG_EMAIL_BODY =
  "Jordan, a simple pre-order page would let customers reserve cakes while you bake.";
export const STRONG_FOLLOW_UP = "Checking whether a short call next week would help.";
export const STRONG_OBJECTION = "We already get orders by phone.";
export const STRONG_OBJECTION_ANSWER =
  "Phone orders work until the line is busy. A page catches the ones you miss.";
export const STRONG_NEXT_STEP = "A 15-minute call to sketch the pre-order page.";
export const WRITE_PITCH_ANGLE_ID = "angle_voicemail";
export const WRITE_PITCH_OPENER =
  "Hi, I tried to book a class at Lumen and reached voicemail.";

const factsStrong = {
  "site.hours": {
    label: STRONG_PROOF_LABEL,
    value: STRONG_PROOF_VALUE,
    source: "Website",
  },
  "site.order": {
    label: "Ordering",
    value: "The homepage asks customers to call for custom cakes.",
    source: "Website",
  },
};

function qualification(overrides?: Partial<BriefQualification>): BriefQualification {
  return {
    fit: {
      rating: "good",
      reason: "Independent local shop that sells to nearby customers.",
      evidence: ["site.hours"],
    },
    need: {
      rating: "good",
      reason: "Customers cannot place an order without calling.",
      evidence: ["site.order"],
    },
    ability_to_pay: {
      rating: "mixed",
      reason: "Busy shop, but budget is not stated.",
      evidence: ["site.hours"],
    },
    reachable: {
      rating: "good",
      reason: "Owner name, phone, and email are listed.",
      evidence: ["site.hours"],
    },
    timing: {
      rating: "good",
      reason: "Weekend demand is already there.",
      evidence: ["site.order"],
    },
    blockers: [
      {
        text: "They may want to keep orders personal.",
        evidence: ["site.order"],
      },
    ],
    questions: [STRONG_QUESTION, "Who answers the phone on Saturday mornings?"],
    ...overrides,
  };
}

function analysis(firstJobOffer: string | undefined, extras?: Partial<BriefAnalysis>): BriefAnalysis {
  return {
    what_they_do: {
      text: "They bake bread and custom cakes for neighborhood customers.",
      evidence: ["site.hours"],
    },
    who_they_serve: {
      text: "Local families and weekend event hosts.",
      evidence: ["site.hours"],
    },
    how_customers_reach_them: {
      text: "Walk-in, phone, and a simple website.",
      evidence: ["site.order"],
    },
    working: [{ text: "Loyal weekend crowd.", evidence: ["site.hours"] }],
    missing: [{ text: "No way to reserve a cake online.", evidence: ["site.order"] }],
    unknown: ["Whether they want online payment."],
    first_job: firstJobOffer
      ? {
          offer: firstJobOffer,
          why: "Weekend orders already exist and currently depend on the phone.",
          then: "A fuller online shop once pre-orders work.",
          evidence: ["site.order"],
        }
      : undefined,
    ...extras,
  };
}

function websiteService(): BriefService {
  return {
    key: "website",
    label: "Website",
    reason: "The current site cannot take an order.",
    evidence: ["site.order"],
    confidence: 0.86,
    offered: true,
    profile_service: "Website",
  };
}

function bookingService(): BriefService {
  return {
    key: "booking",
    label: "Online booking",
    reason: "Customers still have to call to reserve.",
    evidence: ["site.order"],
    confidence: 0.74,
    offered: true,
    profile_service: "Online booking",
  };
}

function cakeAngle(): BriefAngle {
  return {
    id: "angle_cake_orders",
    title: "Weekend cake orders",
    hook: "You already sell out weekend cakes, but people still have to call.",
    cost: "Missed orders when the line is busy.",
    why_now: "Holiday weekends are coming.",
    service_key: "website",
    evidence: ["site.order"],
    avoid: "Do not say their baking is the problem.",
  };
}

function bookingAngle(): BriefAngle {
  return {
    id: "angle_booking",
    title: "Phone-only reservations",
    hook: "Regulars still leave a message to reserve a cake.",
    cost: "Staff time spent returning calls.",
    why_now: "The shop is busiest when nobody can pick up.",
    service_key: "booking",
    evidence: ["site.hours"],
    avoid: "Do not promise same-day delivery.",
  };
}

export function strongPitch(): BriefPitch {
  return {
    angle_id: "angle_cake_orders",
    call_opener: STRONG_OPENER,
    email_subject: STRONG_EMAIL_SUBJECT,
    email_body: STRONG_EMAIL_BODY,
    follow_up: STRONG_FOLLOW_UP,
    objections: [{ objection: STRONG_OBJECTION, answer: STRONG_OBJECTION_ANSWER }],
    next_step: STRONG_NEXT_STEP,
  };
}

export function writtenPitch(): BriefPitch {
  return {
    angle_id: WRITE_PITCH_ANGLE_ID,
    call_opener: WRITE_PITCH_OPENER,
    email_subject: "Class bookings without voicemail",
    email_body: "A booking page would let students reserve a mat without leaving a message.",
    follow_up: "Happy to send a one-page sketch.",
    objections: [{ objection: "Voicemail is fine.", answer: "Voicemail loses the people who will not wait." }],
    next_step: "A short call after the evening class.",
  };
}

function brief(partial: {
  businessId: string;
  status: LeadBrief["status"];
  verdict: LeadBrief["verdict"];
  headline: string;
  score: number;
  models: LeadBrief["models"];
  error?: string;
  analysis?: BriefAnalysis;
  qualification?: BriefQualification;
  services?: BriefService[];
  angles?: BriefAngle[];
  pitch?: BriefPitch | null;
  facts?: LeadBrief["facts"];
}): LeadBrief {
  return {
    id: `brief_${partial.businessId}`,
    business_id: partial.businessId,
    status: partial.status,
    verdict: partial.verdict,
    verdict_score: partial.score,
    headline: partial.headline,
    analysis: partial.analysis ?? analysis(undefined),
    qualification: partial.qualification ?? qualification(),
    services: partial.services ?? [],
    angles: partial.angles ?? [],
    pitch: partial.pitch ?? null,
    facts: partial.facts ?? factsStrong,
    models: partial.models,
    input_hash: `hash_${partial.businessId}`,
    error: partial.error ?? "",
    created_at: "2026-11-20T12:00:00Z",
    updated_at: "2026-12-10T12:00:00Z",
  };
}

export function briefFor(scenario: LeadScenarioId): LeadBrief | null {
  const biz = businesses[scenario];
  if (scenario === "never") return null;

  if (scenario === "strong") {
    return brief({
      businessId: biz.id,
      status: "ready",
      verdict: "strong",
      headline: biz.headline ?? "",
      score: 86,
      models: { brief: "writer-a", check: "checker-b", pitch: "writer-a" },
      analysis: analysis(STRONG_FIRST_JOB),
      services: [websiteService(), bookingService()],
      angles: [cakeAngle(), bookingAngle()],
      pitch: strongPitch(),
    });
  }

  if (scenario === "possible") {
    return brief({
      businessId: biz.id,
      status: "ready",
      verdict: "possible",
      headline: biz.headline ?? "",
      score: 61,
      models: { brief: "writer-a", check: "checker-b" },
      analysis: analysis("A repair booking form"),
      qualification: qualification({
        timing: {
          rating: "mixed",
          reason: "They are busy, but no deadline was stated.",
          evidence: ["site.hours"],
        },
      }),
      services: [bookingService()],
      angles: [
        {
          id: "angle_repair_booking",
          title: "Repair booking by phone",
          hook: "Customers still call to book a repair slot.",
          cost: "Missed bookings after hours.",
          why_now: "The shop is turning away evening callers.",
          service_key: "booking",
          evidence: ["site.hours"],
          avoid: "Do not criticise the mechanics.",
        },
      ],
      pitch: null,
    });
  }

  if (scenario === "skip") {
    return brief({
      businessId: biz.id,
      status: "ready",
      verdict: "skip",
      headline: biz.headline ?? "",
      score: 22,
      models: { brief: "writer-a", check: "checker-b" },
      analysis: analysis(undefined, {
        first_job: undefined,
        missing: [],
      }),
      qualification: qualification({
        fit: {
          rating: "poor",
          reason: "They already employ a marketer.",
          evidence: ["site.hours"],
        },
        questions: [],
        blockers: [{ text: "They are not looking for outside help.", evidence: ["site.hours"] }],
      }),
      services: [],
      angles: [],
      pitch: null,
    });
  }

  if (scenario === "stale") {
    return brief({
      businessId: biz.id,
      status: "stale",
      verdict: "strong",
      headline: biz.headline ?? "",
      score: 80,
      models: { brief: "writer-a", check: "checker-b" },
      analysis: analysis("A holiday order form"),
      services: [websiteService()],
      angles: [cakeAngle()],
      pitch: null,
    });
  }

  if (scenario === "failed") {
    return brief({
      businessId: biz.id,
      status: "failed",
      verdict: "possible",
      headline: biz.headline ?? "",
      score: 50,
      models: { brief: "writer-a" },
      error: "The website timed out.",
      analysis: analysis(undefined),
      services: [],
      angles: [],
      pitch: null,
    });
  }

  if (scenario === "unchecked") {
    return brief({
      businessId: biz.id,
      status: "ready",
      verdict: "strong",
      headline: biz.headline ?? "",
      score: 78,
      models: { brief: "writer-a" },
      analysis: analysis("An appointment request form"),
      services: [bookingService()],
      angles: [bookingAngle()],
      pitch: null,
    });
  }

  return brief({
    businessId: biz.id,
    status: "ready",
    verdict: "possible",
    headline: biz.headline ?? "",
    score: 64,
    models: { brief: "writer-a", check: "checker-b" },
    analysis: analysis("A class booking page"),
    services: [bookingService()],
    angles: [
      {
        id: WRITE_PITCH_ANGLE_ID,
        title: "Voicemail bookings",
        hook: "Students still leave a message to reserve a class.",
        cost: "Empty mats when callers give up.",
        why_now: "The new term starts next month.",
        service_key: "booking",
        evidence: ["site.hours"],
        avoid: "Do not promise a custom app.",
      },
    ],
    pitch: null,
  });
}
