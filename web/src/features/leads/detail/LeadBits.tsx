import type { ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { PanelSkeleton } from "@/components/ui/skeleton";
import type { LeadDetail } from "@/features/leads/detail/useLeadDetail";
import type { LeadBrief } from "@/features/leads/brief/types";
import type { ResearchDto } from "@/features/leads/types";

const STAGE_LABELS: Record<string, string> = {
  discovered: "New",
  researching: "Reading the website",
  analyzing: "Checking the old score",
  enriching: "Finding contacts",
  contact_found: "Contact found",
  qualified: "Qualified",
  outreach_ready: "Ready to contact",
  contacted: "Contacted",
  replied: "Replied",
  meeting_booked: "Meeting booked",
  won: "Won",
};

export const CHECKS: {
  key: "fit" | "need" | "ability_to_pay" | "reachable" | "timing";
  label: string;
}[] = [
  { key: "fit", label: "Fit" },
  { key: "need", label: "Need" },
  { key: "ability_to_pay", label: "Can they pay" },
  { key: "reachable", label: "Can I reach them" },
  { key: "timing", label: "Why now" },
];

export function stageLabel(status?: string | null): string {
  const key = (status || "").trim().toLowerCase();
  return STAGE_LABELS[key] || "Unknown stage";
}

export function placeLabel(parts: {
  city?: string;
  state?: string;
  country?: string;
  address?: string;
}): string {
  const place = [parts.city, parts.state, parts.country].filter(Boolean).join(", ");
  return place || parts.address || "Place unknown";
}

/**
 * Outside links built from stored data. Only http: and https: survive.
 * Bare domains get https://. Anything else is not a link.
 */
export function outsideHref(raw?: string | null): string | null {
  const value = (raw || "").trim();
  if (!value) return null;

  const withScheme = /^[a-z][a-z0-9+.-]*:/i.test(value);
  if (withScheme) {
    try {
      const parsed = new URL(value);
      if (parsed.protocol === "http:" || parsed.protocol === "https:") return parsed.href;
    } catch {
      return null;
    }
    return null;
  }

  if (!value.includes(".")) return null;
  try {
    const parsed = new URL(`https://${value}`);
    if (parsed.protocol !== "https:") return null;
    if (!parsed.hostname.includes(".")) return null;
    return parsed.href;
  } catch {
    return null;
  }
}

export function phoneHref(phone: string): string {
  return `tel:${phone.replace(/[^\d+]/g, "")}`;
}

export function isSkip(brief: LeadBrief | null | undefined): boolean {
  return (brief?.verdict || "").toLowerCase() === "skip";
}

export function briefStatus(brief: LeadBrief | null | undefined): string {
  return (brief?.status || "").toLowerCase();
}

export function notDoubleChecked(brief: LeadBrief | null | undefined): boolean {
  return briefStatus(brief) === "ready" && Boolean(brief?.models?.brief) && !brief?.models?.check;
}

const WEAK_RANK: Record<string, number> = {
  poor: 0,
  mixed: 1,
  unknown: 2,
  good: 3,
};

const OPEN_QUESTION: Record<(typeof CHECKS)[number]["key"], string> = {
  fit: "whether they are a fit",
  need: "whether they need help",
  ability_to_pay: "whether they can pay",
  reachable: "whether you can reach them",
  timing: "whether now is the right time",
};

export function weakestCheck(
  qualification: LeadBrief["qualification"] | undefined,
): { key: (typeof CHECKS)[number]["key"]; label: string; rating: string } | null {
  if (!qualification) return null;
  let weakest: { key: (typeof CHECKS)[number]["key"]; label: string; rating: string; rank: number } | null =
    null;
  for (const check of CHECKS) {
    const rating = (qualification[check.key]?.rating || "unknown").toLowerCase();
    const rank = WEAK_RANK[rating] ?? 2;
    if (!weakest || rank < weakest.rank) {
      weakest = { key: check.key, label: check.label, rating, rank };
    }
  }
  return weakest;
}

export function verdictSentence(
  verdict?: string | null,
  headline?: string | null,
  qualification?: LeadBrief["qualification"],
): string {
  const v = (verdict || "").toLowerCase();
  const line = (headline || "").trim();
  const weakest = weakestCheck(qualification);
  const open =
    weakest && weakest.rating !== "good" ? OPEN_QUESTION[weakest.key] : null;

  if (v === "skip") {
    return line ? `Skip this lead. ${line}` : "Skip this lead.";
  }
  if (v === "strong") {
    return open ? `Worth your time. The open question is ${open}.` : "Worth your time. Every check looks solid.";
  }
  if (v === "possible") {
    return open
      ? `Maybe worth your time. The open question is ${open}.`
      : "Maybe worth your time. Read the checks before you spend a call.";
  }
  return open
    ? `No verdict yet. The open question is ${open}.`
    : "No verdict yet. Read the checks below before you decide.";
}

export function siteCouldNotBeRead(
  brief: LeadBrief | null | undefined,
  research?: ResearchDto | null,
): boolean {
  const fact = (brief?.facts?.["site.read"]?.value || "").trim().toLowerCase();
  if (fact.startsWith("unread") || fact.includes("could not be read") || fact.includes("not read")) {
    return true;
  }
  const unknown = brief?.analysis?.unknown ?? [];
  if (unknown.some((note) => /site was not read|could not be read/i.test(note))) {
    return true;
  }
  const researchStatus = (research?.research_status || "").toLowerCase();
  const websiteStatus = (research?.website_status || "").toLowerCase();
  return (
    researchStatus === "failed" ||
    researchStatus === "error" ||
    websiteStatus === "error" ||
    websiteStatus === "failed"
  );
}

export const UNREAD_SITE_NEXT = "Update lead reads the website again.";

export function LeadGate({
  lead,
  brief,
  emptyAction,
  emptyLabel,
  children,
}: {
  lead: LeadDetail;
  brief: LeadBrief | null;
  emptyAction: () => void;
  emptyLabel: string;
  children: ReactNode;
}) {
  if (lead.briefLoading) {
    return (
      <div className="space-y-3">
        <p className="text-sm text-muted-foreground">Loading the analysis…</p>
        <PanelSkeleton lines={6} />
      </div>
    );
  }

  if (lead.briefError) {
    return (
      <section className="border border-border bg-card p-4">
        <h2 className="font-display text-lg font-semibold">Could not load the analysis</h2>
        <p className="mt-2 text-sm text-destructive">{lead.briefError}</p>
        {lead.canSpend ? (
          <Button
            type="button"
            variant="outline"
            className="mt-3"
            disabled={lead.busy}
            onClick={emptyAction}
          >
            {lead.busy ? "Working…" : emptyLabel}
          </Button>
        ) : null}
      </section>
    );
  }

  if (!brief) {
    return (
      <section className="border border-border bg-card p-4">
        <h2 className="font-display text-lg font-semibold">Not analysed yet</h2>
        <p className="mt-2 text-sm text-muted-foreground">
          This lead has not been analysed, so there is nothing to judge yet.
        </p>
        {lead.canSpend ? (
          <Button
            type="button"
            variant="outline"
            className="mt-3"
            disabled={lead.busy}
            onClick={emptyAction}
          >
            {lead.busy ? "Working…" : emptyLabel}
          </Button>
        ) : null}
      </section>
    );
  }

  return children;
}
