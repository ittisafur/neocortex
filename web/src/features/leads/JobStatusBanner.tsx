import { useState } from "react";
import { Button } from "@/components/ui/button";
import type { Job } from "@/lib/types";

function kindFrom(type: string, title?: string): string {
  const t = (type || "").toLowerCase();
  if (t) return t;
  const label = (title || "").toLowerCase();
  if (label.includes("website") || label.includes("research")) return "research_business";
  if (label.includes("pitch")) return "lead_pitch";
  if (label.includes("contact") || label.includes("enrich")) return "enrich_business";
  if (label.includes("analysis") || label.includes("brief")) return "lead_brief";
  if (label.includes("score") || label.includes("analy")) return "analyze_business";
  if (label.includes("dossier") || label.includes("note")) return "generate_dossier";
  if (label.includes("latest") || label.includes("discover") || label.includes("campaign")) {
    return "discover_campaign";
  }
  if (label.includes("document") || label.includes("knowledge")) return "knowledge_index";
  return "";
}

function progressCopy(kind: string, status: string): string {
  const running: Record<string, string> = {
    research_business: "Reading the website…",
    lead_pitch: "Writing the pitch…",
    lead_brief: "Writing the analysis…",
    enrich_business: "Finding contacts…",
    analyze_business: "Scoring this lead…",
    generate_dossier: "Writing the call note…",
    discover_campaign: "Finding businesses…",
    knowledge_index: "Reading the document…",
  };
  const waiting: Record<string, string> = {
    research_business: "Waiting to read the website…",
    lead_pitch: "Waiting to write the pitch…",
    lead_brief: "Waiting to write the analysis…",
    enrich_business: "Waiting to find contacts…",
    analyze_business: "Waiting to score this lead…",
    generate_dossier: "Waiting to write the call note…",
    discover_campaign: "Waiting to find businesses…",
    knowledge_index: "Waiting to read the document…",
  };
  const done: Record<string, string> = {
    research_business: "The website was read.",
    lead_pitch: "The pitch is ready.",
    lead_brief: "The analysis is ready.",
    enrich_business: "Contacts are ready.",
    analyze_business: "This lead is scored.",
    generate_dossier: "The call note is ready.",
    discover_campaign: "The search for businesses finished.",
    knowledge_index: "The document was read.",
  };
  const failed: Record<string, string> = {
    research_business: "The website could not be read.",
    lead_pitch: "The pitch could not be written.",
    lead_brief: "The analysis could not be written.",
    enrich_business: "Contacts could not be found.",
    analyze_business: "This lead could not be scored.",
    generate_dossier: "The call note could not be written.",
    discover_campaign: "The search for businesses did not finish.",
    knowledge_index: "The document could not be read.",
  };

  if (status === "failed") return failed[kind] || "This did not finish.";
  if (status === "completed") return done[kind] || "This finished.";
  if (status === "queued" || status === "pending") return waiting[kind] || "Waiting to start…";
  return running[kind] || "Working…";
}

function plainError(raw: string): string {
  const s = raw.toLowerCase();
  if (s.includes("timeout") || s.includes("timed out")) {
    return "This took too long and stopped.";
  }
  if (s.includes("not html") || s.includes("could not fetch") || s.includes("website")) {
    return "The website could not be read.";
  }
  if (s.includes("network") || s.includes("connect") || s.includes("unreachable")) {
    return "The connection failed.";
  }
  if (s.includes("not found") || s.includes("404")) {
    return "The page or record could not be found.";
  }
  return "This did not finish. You can try again.";
}

export function JobStatusBanner({
  job,
  title,
  onDismiss,
}: {
  job: Job;
  title?: string;
  onDismiss?: () => void;
}) {
  const status = (job.status || "").toLowerCase();
  const kind = kindFrom(job.type, title);
  const progress = progressCopy(kind, status);
  const failed = status === "failed";
  const completed = status === "completed";
  const rawError = (job.error || "").trim();
  const [showRaw, setShowRaw] = useState(false);

  return (
    <div
      role={failed ? "alert" : "status"}
      aria-live={failed ? "assertive" : "polite"}
      aria-atomic="true"
      className="min-w-0 border border-border bg-card px-4 py-3"
    >
      <p className="font-display text-base font-semibold text-foreground wrap-anywhere break-words">{progress}</p>
      {failed ? (
        <p className="mt-1 text-sm text-destructive">
          {rawError ? plainError(rawError) : "This did not finish. You can try again."}
        </p>
      ) : completed ? (
        <p className="mt-1 text-sm text-ok">Done</p>
      ) : status === "queued" || status === "pending" ? (
        <p className="mt-1 text-sm text-muted-foreground">Waiting</p>
      ) : (
        <p className="mt-1 text-sm text-muted-foreground">In progress</p>
      )}
      {failed && rawError ? (
        <div className="mt-2">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="h-8 px-0"
            aria-expanded={showRaw}
            onClick={() => setShowRaw((v) => !v)}
          >
            {showRaw ? "Hide the original message" : "Show the original message"}
          </Button>
          {showRaw ? (
            <p className="mt-1 whitespace-pre-wrap break-words text-xs text-muted-foreground">
              {rawError}
            </p>
          ) : (
            <p className="sr-only">{rawError}</p>
          )}
        </div>
      ) : null}
      {failed && onDismiss ? (
        <Button type="button" variant="outline" size="sm" className="mt-3" onClick={onDismiss}>
          Dismiss
        </Button>
      ) : null}
    </div>
  );
}
