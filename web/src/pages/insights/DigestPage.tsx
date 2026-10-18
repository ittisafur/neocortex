import { useQuery } from "@tanstack/react-query";
import { PageHeader } from "@/features/insights/PageHeader";
import { errMessage } from "@/features/voice/err";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { PanelSkeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import type { DigestInsight } from "@/lib/types";

export function DigestPage() {
  const digest = useQuery({
    queryKey: ["insights", "digest"],
    queryFn: () => api<DigestInsight>("/api/insights/digest"),
  });

  const data = digest.data;

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Insights"
        title="Weekly digest"
        description="GET /api/insights/digest — funnel + segments + learnings snapshot."
      />

      {digest.isError ? <p className="text-sm text-danger">{errMessage(digest.error)}</p> : null}

      {digest.isPending ? (
        <div className="space-y-4">
          <PanelSkeleton lines={5} />
          <div className="grid gap-4 sm:grid-cols-3">
            <PanelSkeleton lines={2} />
            <PanelSkeleton lines={2} />
            <PanelSkeleton lines={2} />
          </div>
          <PanelSkeleton lines={6} />
        </div>
      ) : null}

      {data ? (
        <>
          <p className="font-mono text-xs text-ink/45">
            Generated {new Date(data.generatedAt).toLocaleString()}
          </p>

          <Card className="reveal">
            <CardHeader>
              <CardTitle>Learnings</CardTitle>
              <CardDescription>{data.atlasFeedbackHint}</CardDescription>
            </CardHeader>
            <CardContent>
              <ul className="list-disc space-y-2 pl-5 text-sm text-ink/80">
                {(data.learnings || []).map((line) => (
                  <li key={line}>{line}</li>
                ))}
              </ul>
            </CardContent>
          </Card>

          <div className="grid gap-4 sm:grid-cols-3">
            <Card className="reveal reveal-delay-1">
              <CardHeader className="pb-2">
                <CardDescription>Qualified leads</CardDescription>
                <CardTitle className="font-mono text-2xl">
                  {data.costs?.qualifiedLeads ?? 0}
                </CardTitle>
              </CardHeader>
            </Card>
            <Card className="reveal reveal-delay-2">
              <CardHeader className="pb-2">
                <CardDescription>Booked / won handoffs</CardDescription>
                <CardTitle className="font-mono text-2xl">
                  {data.costs?.bookedCalls ?? 0}
                </CardTitle>
              </CardHeader>
            </Card>
            <Card className="reveal reveal-delay-3">
              <CardHeader className="pb-2">
                <CardDescription>Lifecycle stages</CardDescription>
                <CardTitle className="font-mono text-2xl">
                  {data.funnel?.lifecycle?.length ?? 0}
                </CardTitle>
              </CardHeader>
            </Card>
          </div>

          <Card className="reveal">
            <CardHeader>
              <CardTitle className="text-base">Top angles</CardTitle>
            </CardHeader>
            <CardContent className="space-y-2 text-sm">
              {(data.angles?.angles || []).slice(0, 8).map((a) => (
                <div
                  key={a.angle}
                  className="flex flex-wrap items-baseline justify-between gap-2 border-b border-line/60 py-2 last:border-0"
                >
                  <span className="font-medium">{a.angle}</span>
                  <span className="font-mono text-xs text-ink/50">
                    {a.dossiers} dossiers · {a.engaged} engaged · {a.booked} booked
                  </span>
                </div>
              ))}
              {!data.angles?.angles?.length ? (
                <p className="text-ink/50">No angle attribution yet.</p>
              ) : null}
            </CardContent>
          </Card>

          {(data.costs?.providerUsage || []).length ? (
            <Card className="reveal">
              <CardHeader>
                <CardTitle className="text-base">Provider usage</CardTitle>
              </CardHeader>
              <CardContent className="space-y-2 text-sm">
                {data.costs.providerUsage.map((p) => (
                  <div
                    key={p.provider}
                    className="flex justify-between gap-2 border-b border-line/60 py-2 last:border-0"
                  >
                    <span className="font-mono text-xs">{p.provider}</span>
                    <span className="font-mono text-xs text-ink/50">
                      {p.events} events · {p.units} units · ${Number(p.cost_usd || 0).toFixed(4)}
                    </span>
                  </div>
                ))}
              </CardContent>
            </Card>
          ) : null}
        </>
      ) : null}
    </div>
  );
}
