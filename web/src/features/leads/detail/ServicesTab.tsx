import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { PanelSkeleton } from "@/components/ui/skeleton";
import {
  ServiceFirstJob,
  ServiceOffer,
  sortServices,
} from "@/features/leads/detail/ServicePath";
import type { LeadTabProps } from "@/features/leads/detail/useLeadDetail";

function isSkip(verdict?: string | null) {
  return (verdict || "").toLowerCase() === "skip";
}

export function ServicesTab({ lead, brief }: LeadTabProps) {
  if (lead.briefLoading) {
    return (
      <div className="space-y-3">
        <p className="text-sm text-muted-foreground">Loading what to sell first…</p>
        <PanelSkeleton lines={6} />
      </div>
    );
  }

  if (lead.briefError) {
    return (
      <Card>
        <CardHeader>
          <CardTitle>What to sell first</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          <p className="text-sm text-destructive">Could not load the analysis. {lead.briefError}</p>
          {lead.canSpend ? (
            <Button type="button" disabled={lead.busy} onClick={lead.updateLead}>
              {lead.busy ? "Working…" : "Update lead"}
            </Button>
          ) : null}
        </CardContent>
      </Card>
    );
  }

  if (!brief) {
    return (
      <Card>
        <CardHeader>
          <CardTitle>What to sell first</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          <p className="text-sm text-muted-foreground">
            No analysis yet, so there is no first job or suggested service to offer.
          </p>
          {lead.canSpend ? (
            <Button type="button" disabled={lead.busy} onClick={lead.updateLead}>
              {lead.busy ? "Working…" : "Update lead"}
            </Button>
          ) : (
            <p className="text-sm text-muted-foreground">Demo accounts can read results only.</p>
          )}
        </CardContent>
      </Card>
    );
  }

  const status = (brief.status || "").toLowerCase();
  const facts = brief.facts ?? {};
  const firstJob = brief.analysis?.first_job;
  const hasFirstJob = Boolean(firstJob?.offer);
  const services = sortServices(brief.services ?? []);
  const skip = isSkip(brief.verdict);
  const needsRefresh = status === "stale" || status === "failed";
  const showPath = !skip && (hasFirstJob || services.length > 0);
  const numbered = hasFirstJob;
  let step = 0;

  return (
    <div className="space-y-4">
      <div>
        <h2 className="font-display text-xl font-semibold tracking-tight">What to sell first</h2>
        <p className="mt-1 text-sm text-muted-foreground">
          {hasFirstJob
            ? "Start with one small job, then the next services that fit."
            : "The services that fit this business, best first."}
        </p>
      </div>

      {status === "stale" ? (
        <p className="text-sm text-warn">
          This analysis is out of date. Refresh it before you pitch a service.
        </p>
      ) : null}
      {status === "failed" ? (
        <p className="text-sm text-destructive">
          The last analysis did not finish.
          {brief.error ? ` ${brief.error}` : ""}
        </p>
      ) : null}

      {skip ? (
        <Card>
          <CardHeader>
            <CardTitle>Nothing to sell yet</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2">
            <p className="text-sm text-foreground/90">
              This lead is a skip, so there is no first job and no suggested services.
            </p>
            <p className="text-sm text-muted-foreground">
              {brief.headline || "The analysis marked this lead as a skip."}
            </p>
          </CardContent>
        </Card>
      ) : showPath ? (
        numbered ? (
          <ol className="space-y-3">
            {hasFirstJob && firstJob ? (
              <ServiceFirstJob firstJob={firstJob} facts={facts} step={(step += 1)} />
            ) : null}
            {services.map((svc) => {
              step += 1;
              return <ServiceOffer key={svc.key} service={svc} facts={facts} step={step} />;
            })}
          </ol>
        ) : (
          <ul className="space-y-3">
            {services.map((svc) => (
              <ServiceOffer key={svc.key} service={svc} facts={facts} />
            ))}
          </ul>
        )
      ) : (
        <Card>
          <CardHeader>
            <CardTitle>No services suggested</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            <p className="text-sm text-muted-foreground">
              The analysis did not name a first job or a service to sell.
            </p>
            {lead.canSpend ? (
              <Button type="button" disabled={lead.busy} onClick={lead.updateLead}>
                {lead.busy ? "Working…" : "Update lead"}
              </Button>
            ) : null}
          </CardContent>
        </Card>
      )}

      {lead.canSpend && needsRefresh && (skip || showPath) ? (
        <Button type="button" variant="outline" disabled={lead.busy} onClick={lead.updateLead}>
          {lead.busy ? "Working…" : "Update lead"}
        </Button>
      ) : null}
    </div>
  );
}
