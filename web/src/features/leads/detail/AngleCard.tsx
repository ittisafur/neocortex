import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Evidence } from "@/features/leads/brief/Evidence";
import { sentenceCase, serviceLabel } from "@/features/leads/brief/format";
import type { BriefAngle, BriefFact, BriefService } from "@/features/leads/brief/types";
import { cn } from "@/lib/utils";

export function AngleCard({
  angle,
  service,
  facts,
  leadAngle,
  number,
  canSpend,
  busy,
  writing,
  onWritePitch,
}: {
  angle: BriefAngle;
  service: BriefService | undefined;
  facts: Record<string, BriefFact>;
  leadAngle: boolean;
  number: number;
  canSpend: boolean;
  busy: boolean;
  writing: boolean;
  onWritePitch: () => void;
}) {
  const hook = sentenceCase(angle.hook);
  const cost = sentenceCase(angle.cost);
  const whyNow = sentenceCase(angle.why_now);
  const avoid = sentenceCase(angle.avoid);
  const title = sentenceCase(angle.title) || "Untitled angle";

  return (
    <Card className={cn(!leadAngle && "bg-card/60")}>
      <CardHeader className={cn("flex flex-row flex-wrap items-start justify-between gap-3", !leadAngle && "p-4 pb-0")}>
        <div className="min-w-0">
          <p className="text-sm text-muted-foreground">{number}</p>
          <CardTitle className={cn("mt-1 break-words", leadAngle ? "text-xl" : "text-base")}>
            {title}
          </CardTitle>
        </div>
        {canSpend ? (
          <Button
            type="button"
            size={leadAngle ? "default" : "sm"}
            variant={leadAngle ? "default" : "outline"}
            disabled={busy}
            onClick={onWritePitch}
          >
            {writing ? "Writing…" : "Write pitch"}
          </Button>
        ) : null}
      </CardHeader>
      <CardContent className={cn(!leadAngle && "p-4")}>
        <dl className="space-y-3 text-sm">
          <div>
            <dt className="text-muted-foreground">What to say</dt>
            <dd className={cn("break-words", leadAngle ? "text-base" : "text-sm")}>
              {hook || "Nothing written yet."}
            </dd>
          </div>
          {cost ? (
            <div>
              <dt className="text-muted-foreground">What it may cost them</dt>
              <dd className="break-words">{cost}</dd>
            </div>
          ) : null}
          {whyNow ? (
            <div>
              <dt className="text-muted-foreground">Why now</dt>
              <dd className="break-words">{whyNow}</dd>
            </div>
          ) : null}
          <div>
            <dt className="text-muted-foreground">Service it leads to</dt>
            <dd className="break-words">
              {serviceLabel(angle.service_key, service?.label)}
              {service && !service.offered ? (
                <span className="ml-2 text-warn">Not in your services</span>
              ) : null}
            </dd>
          </div>
          {avoid ? (
            <div className="border border-warn/30 bg-warn/10 px-3 py-2">
              <dt className="text-sm font-medium text-warn">What not to say</dt>
              <dd className="mt-0.5 break-words text-foreground/90">{avoid}</dd>
            </div>
          ) : null}
          <div>
            <dt className="sr-only">Proof</dt>
            <dd>
              <Evidence ids={angle.evidence} facts={facts} />
              {(angle.evidence ?? []).filter(Boolean).length ? null : (
                <p className="text-muted-foreground">No proof stored for this angle.</p>
              )}
            </dd>
          </div>
        </dl>
      </CardContent>
    </Card>
  );
}
