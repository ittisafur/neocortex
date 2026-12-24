import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { sentenceCase } from "@/features/leads/brief/format";
import type { BriefAngle } from "@/features/leads/brief/types";
import type { LeadDetail } from "@/features/leads/detail/useLeadDetail";

export function PitchAngleList({
  angles,
  lead,
}: {
  angles: BriefAngle[];
  lead: LeadDetail;
}) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Write a pitch</CardTitle>
        <p className="text-sm text-muted-foreground">
          No pitch yet. Pick an angle, best first, and write what to say.
        </p>
      </CardHeader>
      <CardContent>
        <ol className="space-y-3">
          {angles.map((angle, index) => {
            const writing = lead.writingAngleId === angle.id;
            return (
              <li
                key={angle.id}
                className="flex flex-col gap-2 border border-border p-3 sm:flex-row sm:items-start sm:justify-between"
              >
                <div className="min-w-0">
                  <p className="text-xs text-muted-foreground">Angle {index + 1}</p>
                  <h3 className="font-display text-base font-semibold break-words">
                    {sentenceCase(angle.title)}
                  </h3>
                  {angle.hook ? (
                    <p className="mt-1 max-h-24 overflow-y-auto break-words text-sm text-muted-foreground">
                      {sentenceCase(angle.hook)}
                    </p>
                  ) : null}
                </div>
                {lead.canSpend ? (
                  <Button
                    type="button"
                    variant={index === 0 ? "default" : "outline"}
                    disabled={lead.busy}
                    onClick={() => lead.writePitch(angle.id)}
                  >
                    {writing ? "Writing…" : "Write pitch"}
                  </Button>
                ) : null}
              </li>
            );
          })}
        </ol>
        {!lead.canSpend ? (
          <p className="mt-3 text-sm text-muted-foreground">Demo accounts can read results only.</p>
        ) : null}
      </CardContent>
    </Card>
  );
}

export function PitchRewriteMenu({
  angles,
  currentAngleId,
  lead,
}: {
  angles: BriefAngle[];
  currentAngleId?: string;
  lead: LeadDetail;
}) {
  const others = angles.filter((angle) => angle.id !== currentAngleId);
  if (!lead.canSpend || !others.length) return null;

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button type="button" variant="ghost" size="sm" disabled={lead.busy}>
          {lead.writingAngleId ? "Writing…" : "Write from another angle"}
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="max-w-xs">
        {others.map((angle) => (
          <DropdownMenuItem
            key={angle.id}
            disabled={lead.busy}
            onSelect={() => lead.writePitch(angle.id)}
          >
            <span className="break-words">{sentenceCase(angle.title)}</span>
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
