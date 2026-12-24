import { Badge } from "@/components/ui/badge";
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { Evidence } from "@/features/leads/brief/Evidence";
import { formatConfidence, sentenceCase, serviceLabel } from "@/features/leads/brief/format";
import type { BriefAnalysis, BriefFact, BriefService } from "@/features/leads/brief/types";

export function sureWords(confidence: number | null | undefined): string {
  const n = Number(confidence);
  if (!Number.isFinite(n)) return "Not sure";
  if (n >= 0.85) return "Very sure";
  if (n >= 0.7) return "Fairly sure";
  if (n >= 0.5) return "Somewhat sure";
  if (n >= 0.3) return "Not very sure";
  return "Unsure";
}

export function sortServices(services: BriefService[]): BriefService[] {
  return [...services].sort((a, b) => {
    if (Boolean(a.offered) !== Boolean(b.offered)) return a.offered ? -1 : 1;
    return (Number(b.confidence) || 0) - (Number(a.confidence) || 0);
  });
}

function SureLabel({ confidence }: { confidence: number | null | undefined }) {
  const sure = sureWords(confidence);
  const pct = formatConfidence(confidence);
  if (pct === "—") {
    return <p className="shrink-0 whitespace-nowrap text-sm text-muted-foreground">{sure}</p>;
  }
  return (
    <TooltipProvider>
      <Tooltip>
        <TooltipTrigger asChild>
          <button
            type="button"
            className="shrink-0 whitespace-nowrap text-sm text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40"
          >
            {sure}
          </button>
        </TooltipTrigger>
        <TooltipContent>{pct}</TooltipContent>
      </Tooltip>
    </TooltipProvider>
  );
}

export function ServiceFirstJob({
  firstJob,
  facts,
  step,
}: {
  firstJob: NonNullable<BriefAnalysis["first_job"]>;
  facts: Record<string, BriefFact>;
  step: number;
}) {
  return (
    <li className="relative border border-border bg-card p-4">
      <p className="text-xs font-medium text-muted-foreground">Step {step} · Start small</p>
      <h3 className="font-display mt-1 text-xl font-semibold tracking-tight break-words">
        {sentenceCase(firstJob.offer)}
      </h3>
      <dl className="mt-3 space-y-3 text-sm">
        <div>
          <dt className="text-muted-foreground">Why this first</dt>
          <dd className="mt-0.5 break-words text-foreground/90">
            {sentenceCase(firstJob.why) || "No reason given."}
          </dd>
          <dd>
            <Evidence ids={firstJob.evidence} facts={facts} />
          </dd>
        </div>
        {firstJob.then ? (
          <div>
            <dt className="text-muted-foreground">What it can grow into</dt>
            <dd className="mt-0.5 break-words text-foreground/90">{sentenceCase(firstJob.then)}</dd>
          </div>
        ) : null}
      </dl>
    </li>
  );
}

export function ServiceOffer({
  service,
  facts,
  step,
}: {
  service: BriefService;
  facts: Record<string, BriefFact>;
  step?: number;
}) {
  const label = serviceLabel(service.key, service.label);

  return (
    <li className="border border-border bg-card p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          {step ? (
            <p className="text-xs font-medium text-muted-foreground">Step {step}</p>
          ) : null}
          <h3 className="font-display mt-1 text-lg font-semibold tracking-tight break-words">
            {label}
          </h3>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {!service.offered ? (
            <Badge variant="warn" className="normal-case tracking-normal">
              Not in your services
            </Badge>
          ) : null}
          <SureLabel confidence={service.confidence} />
        </div>
      </div>
      <p className="mt-2 max-h-40 overflow-y-auto break-words text-sm text-foreground/90">
        {sentenceCase(service.reason) || "No reason given."}
      </p>
      <Evidence ids={service.evidence} facts={facts} />
    </li>
  );
}
