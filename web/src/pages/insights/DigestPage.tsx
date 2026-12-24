import { useQuery } from "@tanstack/react-query";
import { PageHeader } from "@/features/insights/PageHeader";
import { errMessage } from "@/features/voice/err";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { PanelSkeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import type { DigestInsight } from "@/lib/types";

const PROVIDER_NAMES: Record<string, string> = {
  google_places: "Google Maps",
  geoapify: "Geoapify",
  hunter: "Hunter",
  tomba: "Tomba",
  treg: "Treg",
  pdl: "People Data Labs",
  "workers-ai": "Cloudflare AI",
  openrouter: "OpenRouter",
  gemini: "Google Gemini",
  deepseek: "DeepSeek",
  zadarma: "Zadarma",
  rules: "Built-in rules",
  web_search: "Web search",
  website_local: "Website",
  foursquare: "Foursquare",
  apify: "Apify",
};

function providerName(provider: string): string {
  const key = (provider || "").trim();
  if (!key) return "Unknown service";
  return PROVIDER_NAMES[key] ?? key.replaceAll("_", " ").replaceAll("-", " ");
}

function openingLabel(angle: string): string {
  const raw = (angle || "").trim();
  if (!raw || raw === "unknown") return "Unknown";
  if (raw === "gbp_gap") return "Weak Google listing";
  if (raw === "speed_to_lead") return "Slow follow-up";
  return raw.replaceAll("_", " ");
}

function formatUsd(value: number | string | undefined): string {
  const n = Number(value || 0);
  return `$${(Number.isFinite(n) ? n : 0).toFixed(2)}`;
}

export function DigestPage() {
  const digest = useQuery({
    queryKey: ["insights", "digest"],
    queryFn: () => api<DigestInsight>("/api/insights/digest"),
  });

  const data = digest.data;
  const bookedCalls = data?.costs?.bookedCalls ?? 0;
  const outreachSends = data?.costs?.manyReachPushes ?? 0;

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Insights"
        title="Weekly digest"
        description="A weekly snapshot of who is worth contacting, what is working, and what you spent."
      />

      {digest.isError ? (
        <p role="alert" className="text-sm text-destructive">
          {errMessage(digest.error)}
        </p>
      ) : null}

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
          <p className="font-mono text-xs text-muted-foreground">
            Generated {new Date(data.generatedAt).toLocaleString()}
          </p>

          <Card className="reveal">
            <CardHeader>
              <CardTitle>Learnings</CardTitle>
              <CardDescription className="wrap-anywhere break-words">
                {data.atlasFeedbackHint}
              </CardDescription>
            </CardHeader>
            <CardContent>
              {(data.learnings || []).length ? (
                <ul className="list-disc space-y-2 pl-5 text-sm text-foreground/80">
                  {(data.learnings || []).map((line) => (
                    <li key={line} className="wrap-anywhere break-words">
                      {line}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-sm text-muted-foreground">No learnings yet this week.</p>
              )}
            </CardContent>
          </Card>

          <div className="grid gap-4 sm:grid-cols-3">
            <Card className="reveal reveal-delay-1">
              <CardHeader className="pb-2">
                <CardDescription>Qualified leads, ready to contact, or further along</CardDescription>
                <CardTitle className="font-mono text-2xl">
                  {data.costs?.qualifiedLeads ?? 0}
                </CardTitle>
              </CardHeader>
            </Card>
            {bookedCalls > 0 ? (
              <Card className="reveal reveal-delay-2">
                <CardHeader className="pb-2">
                  <CardDescription>Booked calls</CardDescription>
                  <CardTitle className="font-mono text-2xl">{bookedCalls}</CardTitle>
                </CardHeader>
              </Card>
            ) : null}
            {outreachSends > 0 ? (
              <Card className="reveal reveal-delay-2">
                <CardHeader className="pb-2">
                  <CardDescription>Outreach sends</CardDescription>
                  <CardTitle className="font-mono text-2xl">{outreachSends}</CardTitle>
                </CardHeader>
              </Card>
            ) : null}
            <Card className="reveal reveal-delay-3">
              <CardHeader className="pb-2">
                <CardDescription>Stages with leads</CardDescription>
                <CardTitle className="font-mono text-2xl">
                  {data.funnel?.lifecycle?.length ?? 0}
                </CardTitle>
              </CardHeader>
            </Card>
          </div>

          <Card className="reveal">
            <CardHeader>
              <CardTitle className="text-base">Openings that came up</CardTitle>
            </CardHeader>
            <CardContent className="space-y-2 text-sm">
              {(data.angles?.angles || []).slice(0, 8).map((a) => {
                const bits = [
                  `${a.dossiers} lead${a.dossiers === 1 ? "" : "s"}`,
                  a.engaged ? `${a.engaged} engaged` : "",
                  a.booked ? `${a.booked} booked` : "",
                ].filter(Boolean);
                return (
                  <div
                    key={a.angle}
                    className="flex flex-wrap items-baseline justify-between gap-2 border-b border-border/60 py-2 last:border-0"
                  >
                    <span className="min-w-0 font-medium wrap-anywhere break-words">{openingLabel(a.angle)}</span>
                    <span className="font-mono text-xs text-muted-foreground">{bits.join(" · ")}</span>
                  </div>
                );
              })}
              {!data.angles?.angles?.length ? (
                <p className="text-muted-foreground">No opening lines yet.</p>
              ) : null}
            </CardContent>
          </Card>

          {(data.costs?.providerUsage || []).length ? (
            <Card className="reveal">
              <CardHeader>
                <CardTitle className="text-base">Services used</CardTitle>
              </CardHeader>
              <CardContent className="space-y-2 text-sm">
                {data.costs.providerUsage.map((p) => (
                  <div
                    key={p.provider}
                    className="flex justify-between gap-2 border-b border-border/60 py-2 last:border-0"
                  >
                    <span className="min-w-0 text-sm wrap-anywhere break-words">{providerName(p.provider)}</span>
                    <span className="font-mono text-xs text-muted-foreground">
                      {formatUsd(p.cost_usd)}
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
