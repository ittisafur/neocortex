import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { PanelSkeleton } from "@/components/ui/skeleton";
import { PitchResult } from "@/features/leads/brief/PitchResult";
import { PitchAngleList, PitchRewriteMenu } from "@/features/leads/detail/PitchAngles";
import { PitchQuickNote } from "@/features/leads/detail/PitchQuickNote";
import type { LeadTabProps } from "@/features/leads/detail/useLeadDetail";

function isSkip(verdict?: string | null) {
  return (verdict || "").toLowerCase() === "skip";
}

export function PitchTab({ lead, data, brief }: LeadTabProps) {
  if (lead.briefLoading) {
    return (
      <div className="space-y-3">
        <p className="text-sm text-muted-foreground">Loading the pitch…</p>
        <PanelSkeleton lines={6} />
      </div>
    );
  }

  if (lead.briefError) {
    return (
      <Card>
        <CardHeader>
          <CardTitle>What to write or say</CardTitle>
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

  const angles = brief?.angles ?? [];
  const pitch = brief?.pitch ?? null;
  const pitchAngle = angles.find((angle) => angle.id === pitch?.angle_id);
  const skip = isSkip(brief?.verdict);
  const status = (brief?.status || "").toLowerCase();

  return (
    <div className="space-y-4">
      <div>
        <h2 className="font-display text-xl font-semibold tracking-tight">What to write or say</h2>
        <p className="mt-1 text-sm text-muted-foreground">
          Copy the opener, email, follow-up, objections, and next step.
        </p>
      </div>

      {status === "stale" ? (
        <p className="text-sm text-warn">This analysis is out of date. Refresh it before you write.</p>
      ) : null}

      {!brief ? (
        <Card>
          <CardHeader>
            <CardTitle>No pitch yet</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            <p className="text-sm text-muted-foreground">
              Update this lead first so there are angles to write from.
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
      ) : skip ? (
        <Card>
          <CardHeader>
            <CardTitle>No pitch for this lead</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2">
            <p className="text-sm text-foreground/90">
              This lead is a skip, so there are no angles to write from.
            </p>
            <p className="text-sm text-muted-foreground">
              {brief.headline || "The analysis marked this lead as a skip."}
            </p>
          </CardContent>
        </Card>
      ) : pitch ? (
        <PitchResult
          pitch={pitch}
          angleTitle={pitchAngle?.title}
          rewrite={
            <PitchRewriteMenu angles={angles} currentAngleId={pitch.angle_id} lead={lead} />
          }
        />
      ) : angles.length ? (
        <PitchAngleList angles={angles} lead={lead} />
      ) : (
        <Card>
          <CardHeader>
            <CardTitle>No angles yet</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            <p className="text-sm text-muted-foreground">
              There is no pitch and no angle to write from.
            </p>
            {lead.canSpend ? (
              <Button type="button" disabled={lead.busy} onClick={lead.updateLead}>
                {lead.busy ? "Working…" : "Update lead"}
              </Button>
            ) : null}
          </CardContent>
        </Card>
      )}

      {lead.canSpend && brief && (status === "stale" || status === "failed") && (skip || pitch || angles.length) ? (
        <Button type="button" variant="outline" disabled={lead.busy} onClick={lead.updateLead}>
          {lead.busy ? "Working…" : "Update lead"}
        </Button>
      ) : null}

      <PitchQuickNote note={data.dossier} />
    </div>
  );
}
