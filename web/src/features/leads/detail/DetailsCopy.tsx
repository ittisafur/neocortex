import { useState } from "react";
import { Button } from "@/components/ui/button";
import { formatWhen } from "@/features/leads/brief/format";

export function formatDay(iso?: string | null): string {
  return formatWhen(iso);
}

export function LongText({ text, empty = "—" }: { text: string; empty?: string }) {
  const body = text.trim();
  const [open, setOpen] = useState(false);
  if (!body) return <p className="text-sm text-muted-foreground">{empty}</p>;
  const long = body.length > 280;
  return (
    <div>
      <p
        className={`whitespace-pre-wrap wrap-anywhere break-words text-sm text-foreground ${long && !open ? "sm:line-clamp-4" : ""}`}
      >
        {body}
      </p>
      {long ? (
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="mt-1 hidden h-8 px-0 sm:inline-flex"
          onClick={() => setOpen((v) => !v)}
        >
          {open ? "Show less" : "Show more"}
        </Button>
      ) : null}
    </div>
  );
}

export function OriginalMessage({ text }: { text: string }) {
  const [open, setOpen] = useState(false);
  const raw = text.trim();
  if (!raw) return null;
  return (
    <div className="mt-2">
      <Button
        type="button"
        variant="ghost"
        size="sm"
        className="h-8 px-0"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        {open ? "Hide the original message" : "Show the original message"}
      </Button>
      {open ? (
        <p className="mt-1 whitespace-pre-wrap break-words text-xs text-muted-foreground">{raw}</p>
      ) : null}
    </div>
  );
}

const SCORE_LABELS: Array<[RegExp, string]> = [
  [/does not match icp/i, "Does not match the kind of business you sell to"],
  [/matches icp/i, "Matches the kind of business you sell to"],
  [/icp fit not assessed/i, "Industry known; fit with your offer was not assessed"],
  [/low evidence confidence/i, "Few facts to go on"],
  [/\bicp\b/gi, "your offer"],
  [/\bevidence\b/gi, "proof"],
];

export function scoreReasonInWords(label: string, delta: number): string {
  let text = (label || "").trim() || "A scoring note";
  for (const [pattern, replacement] of SCORE_LABELS) {
    text = text.replace(pattern, replacement);
  }
  if (delta > 0) return `${text}. This raised the older score.`;
  if (delta < 0) return `${text}. This lowered the older score.`;
  return `${text}.`;
}

export function sourceName(provider: string): string {
  const key = (provider || "").toLowerCase();
  if (key === "google_places" || key === "google") return "Google";
  if (key === "geoapify") return "Geoapify";
  if (key === "foursquare") return "Foursquare";
  if (key === "apify") return "Google Maps";
  return provider || "Unknown source";
}

export function websiteOutcome(
  researchStatus: string,
  websiteStatus: string,
): { worked: boolean | null; label: string } {
  const research = researchStatus.toLowerCase();
  const website = websiteStatus.toLowerCase();
  if (!research && !website) return { worked: null, label: "The website has not been read yet." };
  if (research === "failed" || website === "error") {
    return { worked: false, label: "The website could not be read." };
  }
  if (research === "pending") {
    return { worked: null, label: "The website reading has not finished." };
  }
  if (research === "completed" || website === "ok") {
    return { worked: true, label: "The website was read." };
  }
  return { worked: null, label: "The website reading is unfinished." };
}
