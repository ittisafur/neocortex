import { useQuery } from "@tanstack/react-query";
import { PageHeader } from "@/features/insights/PageHeader";
import { errMessage } from "@/features/voice/err";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { PanelSkeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import type { FunnelInsight } from "@/lib/types";

const STAGE_ORDER = [
  "discovered",
  "researching",
  "analyzing",
  "enriching",
  "contact_found",
  "qualified",
  "outreach_ready",
  "contacted",
  "replied",
  "meeting_booked",
  "won",
];

function stageLabel(stage: string): string {
  const s = (stage || "").toLowerCase();
  if (s === "discovered") return "Found";
  if (s === "researching") return "Reading website";
  if (s === "analyzing") return "Scoring";
  if (s === "enriching") return "Finding contacts";
  if (s === "contact_found") return "Contacts found";
  if (s === "qualified") return "Qualified";
  if (s === "outreach_ready") return "Ready to contact";
  if (s === "contacted") return "Contacted";
  if (s === "replied") return "Replied";
  if (s === "meeting_booked") return "Meeting booked";
  if (s === "won") return "Won";
  if (s === "unknown" || !s) return "Unknown";
  return stage.replaceAll("_", " ");
}

function stageRank(stage: string): number {
  const i = STAGE_ORDER.indexOf((stage || "").toLowerCase());
  return i === -1 ? STAGE_ORDER.length : i;
}

export function FunnelPage() {
  const funnel = useQuery({
    queryKey: ["insights", "funnel"],
    queryFn: () => api<FunnelInsight>("/api/insights/funnel"),
  });

  const chartData = [...(funnel.data?.lifecycle || [])]
    .map((row) => ({
      stage: stageLabel(row.stage || "unknown"),
      rawStage: row.stage || "unknown",
      count: Number(row.count) || 0,
    }))
    .sort((a, b) => stageRank(a.rawStage) - stageRank(b.rawStage));

  const maxCount = Math.max(0, ...chartData.map((row) => row.count));

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Insights"
        title="Funnel"
        description="How many businesses sit at each stage, from first found to won."
      />

      {funnel.isError ? (
        <p role="alert" className="text-sm text-destructive">
          {errMessage(funnel.error)}
        </p>
      ) : null}

      {funnel.isPending ? (
        <PanelSkeleton lines={8} className="min-h-72" />
      ) : (
        <Card className="reveal">
          <CardHeader>
            <CardTitle>Stages</CardTitle>
            <CardDescription>
              {funnel.data?.campaignId ? "One campaign" : "All campaigns"}
            </CardDescription>
          </CardHeader>
          <CardContent>
            {chartData.length ? (
              <ul className="space-y-3">
                {chartData.map((row) => {
                  const pct = maxCount > 0 ? Math.round((row.count / maxCount) * 100) : 0;
                  const width = row.count > 0 ? Math.max(pct, 8) : 0;
                  return (
                    <li key={row.rawStage} className="grid gap-1 sm:grid-cols-[10rem_minmax(0,1fr)] sm:items-center sm:gap-3">
                      <p className="min-w-0 text-sm text-foreground wrap-anywhere break-words">{row.stage}</p>
                      <div className="flex min-w-0 items-center gap-2">
                        <div className="relative h-8 min-w-0 flex-1 bg-muted">
                          <svg
                            className="h-8 w-full"
                            viewBox="0 0 100 8"
                            preserveAspectRatio="none"
                            aria-hidden
                          >
                            <rect
                              x="0"
                              y="0"
                              width={width}
                              height="8"
                              className="fill-accent"
                            />
                          </svg>
                          <span className="absolute inset-y-0 left-2 flex items-center font-mono text-xs font-semibold text-foreground">
                            {row.count}
                          </span>
                        </div>
                      </div>
                    </li>
                  );
                })}
              </ul>
            ) : (
              <p className="text-sm text-muted-foreground">
                No stages yet. Find leads in a campaign to fill this chart.
              </p>
            )}
          </CardContent>
        </Card>
      )}
    </div>
  );
}
