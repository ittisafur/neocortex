import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { PanelSkeleton } from "@/components/ui/skeleton";
import {
  BusinessClaim,
  BusinessClaimList,
  BusinessUnknownList,
} from "@/features/leads/detail/BusinessClaims";
import type { LeadTabProps } from "@/features/leads/detail/useLeadDetail";

function EmptyAnalysis({
  title,
  body,
  canSpend,
  busy,
  actionLabel,
  onAction,
}: {
  title: string;
  body: string;
  canSpend: boolean;
  busy: boolean;
  actionLabel: string;
  onAction: () => void;
}) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        <p className="text-sm text-muted-foreground">{body}</p>
        {canSpend ? (
          <Button type="button" disabled={busy} onClick={onAction}>
            {busy ? "Working…" : actionLabel}
          </Button>
        ) : (
          <p className="text-sm text-muted-foreground">Demo accounts can read results only.</p>
        )}
      </CardContent>
    </Card>
  );
}

export function BusinessTab({ lead, brief }: LeadTabProps) {
  if (lead.briefLoading) {
    return (
      <div className="space-y-3">
        <p className="text-sm text-muted-foreground">Loading who they are…</p>
        <PanelSkeleton lines={6} />
      </div>
    );
  }

  if (lead.briefError) {
    return (
      <EmptyAnalysis
        title="Who they are"
        body={`The analysis could not be loaded. ${lead.briefError}`}
        canSpend={lead.canSpend}
        busy={lead.busy}
        actionLabel="Update lead"
        onAction={lead.updateLead}
      />
    );
  }

  if (!brief) {
    return (
      <EmptyAnalysis
        title="Who they are"
        body="No analysis yet. Update the lead to see what they do, who they serve, and how customers reach them."
        canSpend={lead.canSpend}
        busy={lead.busy}
        actionLabel="Update lead"
        onAction={lead.updateLead}
      />
    );
  }

  const status = (brief.status || "").toLowerCase();
  const skipped = (brief.verdict || "").toLowerCase() === "skip";
  const facts = brief.facts ?? {};
  const analysis = brief.analysis;
  const hasWho =
    Boolean(analysis?.what_they_do?.text) ||
    Boolean(analysis?.who_they_serve?.text) ||
    Boolean(analysis?.how_customers_reach_them?.text);
  const working = analysis?.working ?? [];
  const missing = analysis?.missing ?? [];
  const unknown = analysis?.unknown ?? [];

  if (status === "failed" && !hasWho && !working.length && !missing.length) {
    return (
      <EmptyAnalysis
        title="Who they are"
        body={
          brief.headline
            ? `The last analysis did not finish. ${brief.headline}`
            : "The last analysis did not finish."
        }
        canSpend={lead.canSpend}
        busy={lead.busy}
        actionLabel="Update lead"
        onAction={lead.updateLead}
      />
    );
  }

  return (
    <div className="space-y-4">
      {status === "stale" ? (
        <p className="text-sm text-warn">
          This analysis is out of date. Update the lead to use the latest facts.
        </p>
      ) : null}
      {status === "failed" ? (
        <p className="text-sm text-destructive">
          The last analysis did not finish.
          {brief.headline ? ` ${brief.headline}` : ""}
        </p>
      ) : null}
      {skipped ? (
        <p className="text-sm text-muted-foreground">
          This lead was skipped{brief.headline ? `: ${brief.headline}` : "."}
        </p>
      ) : null}

      <Card>
        <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <CardTitle>Who they are</CardTitle>
            <p className="text-sm text-muted-foreground">
              What they do, who they serve, and how customers reach them.
            </p>
          </div>
          {lead.canSpend ? (
            <Button
              type="button"
              variant="outline"
              disabled={lead.busy}
              onClick={lead.updateLead}
            >
              {lead.busy ? "Working…" : "Update lead"}
            </Button>
          ) : null}
        </CardHeader>
        <CardContent>
          {hasWho ? (
            <dl className="space-y-4">
              <div>
                <dt className="text-sm font-medium text-muted-foreground">What they do</dt>
                <dd className="mt-1">
                  <BusinessClaim
                    claim={analysis?.what_they_do}
                    facts={facts}
                    empty="Not recorded."
                  />
                </dd>
              </div>
              <div>
                <dt className="text-sm font-medium text-muted-foreground">Who they serve</dt>
                <dd className="mt-1">
                  <BusinessClaim
                    claim={analysis?.who_they_serve}
                    facts={facts}
                    empty="Not recorded."
                  />
                </dd>
              </div>
              <div>
                <dt className="text-sm font-medium text-muted-foreground">
                  How customers reach them
                </dt>
                <dd className="mt-1">
                  <BusinessClaim
                    claim={analysis?.how_customers_reach_them}
                    facts={facts}
                    empty="Not recorded."
                  />
                </dd>
              </div>
            </dl>
          ) : (
            <p className="text-sm text-muted-foreground">
              {skipped && brief.headline
                ? brief.headline
                : "The analysis did not say what they do, who they serve, or how customers reach them."}
            </p>
          )}
        </CardContent>
      </Card>

      <div className="grid gap-4 md:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Strengths</CardTitle>
          </CardHeader>
          <CardContent>
            <BusinessClaimList
              items={working}
              facts={facts}
              empty="Nothing listed as working."
            />
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Gaps</CardTitle>
          </CardHeader>
          <CardContent>
            <BusinessClaimList
              items={missing}
              facts={facts}
              empty="Nothing listed as missing."
            />
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">What we could not check</CardTitle>
          <p className="text-sm text-muted-foreground">Ask these on the call.</p>
        </CardHeader>
        <CardContent>
          <BusinessUnknownList
            items={unknown}
            empty="Nothing left unchecked."
          />
        </CardContent>
      </Card>
    </div>
  );
}
