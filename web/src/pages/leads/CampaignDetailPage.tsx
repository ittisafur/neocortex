import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Link, useLocation, useParams } from "react-router-dom";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  DetailGridSkeleton,
  ListSkeleton,
  PanelSkeleton,
} from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { api } from "@/lib/api";
import type { Business, Campaign, Job } from "@/lib/types";
import { PageHeader } from "@/features/leads/PageHeader";
import { campaignNiches } from "@/features/leads/niches";
import { StatTile } from "@/features/leads/StatTile";
import { JobStatusBanner } from "@/features/leads/JobStatusBanner";
import type { CampaignStatsDto } from "@/features/leads/types";
import { intlCountryName } from "@/features/location/geo";
import { VerdictBadge } from "@/features/leads/brief/VerdictBadge";
import { wrapTabsList } from "@/features/phone/tabs";
import { tapLink, wrapText } from "@/features/phone/wrap";

function jobTerminal(status: string | undefined): boolean {
  const s = (status || "").toLowerCase();
  return s === "completed" || s === "failed";
}

function errText(err: unknown, fallback: string): string {
  return err instanceof Error ? err.message : fallback;
}

function lifecycleLabel(status: string | undefined): string {
  const s = (status || "").toLowerCase();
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
  return status || "—";
}

function campaignStatusLabel(status: string): string {
  const s = (status || "").toLowerCase();
  if (s === "draft") return "Draft";
  if (s === "active") return "Active";
  return status || "—";
}

function countryLabel(code: string | undefined): string {
  const raw = (code || "").trim();
  if (!raw) return "";
  return raw.length === 2 ? intlCountryName(raw) : raw;
}

function formatLocation(biz: Pick<Business, "city" | "state" | "country">): string {
  return [biz.city, biz.state, countryLabel(biz.country)].filter(Boolean).join(", ") || "—";
}

function websiteDomain(url: string | undefined): string {
  const raw = (url || "").trim();
  if (!raw) return "—";
  try {
    const parsed = new URL(raw.includes("://") ? raw : `https://${raw}`);
    return parsed.hostname.replace(/^www\./i, "") || raw;
  } catch {
    return raw.replace(/^https?:\/\//i, "").split(/[/?#]/)[0] || raw;
  }
}

function campaignPlace(
  geo: Campaign["geography"] | undefined,
  countryName: string,
): string {
  const cities = (geo?.cities ?? []).filter(Boolean);
  const states = (geo?.states ?? []).filter(Boolean);
  const place = cities.join(", ") || states.join(", ");
  const country = countryName && countryName !== "—" ? countryName : "";
  return [place, country].filter(Boolean).join(" · ");
}

function leadsNeedLook(count: number): string {
  return count === 1
    ? "1 lead needs a manual look"
    : `${count} leads need a manual look`;
}

export function CampaignDetailPage() {
  const { id } = useParams<{ id: string }>();
  const qc = useQueryClient();
  // "Find leads" on a saved search starts the run before landing here.
  const started = useLocation().state as { job?: Job; error?: string } | null;
  const [trackedJob, setTrackedJob] = useState<Job | null>(started?.job ?? null);
  const [reviewOnly, setReviewOnly] = useState(false);
  const [tab, setTab] = useState(started?.job ? "progress" : "leads");
  const discovering = useRef(false);

  const campaignDetail = useQuery({
    queryKey: ["campaign", id],
    enabled: Boolean(id),
    queryFn: async () => {
      const detail = await api.get<{
        ok: boolean;
        campaign: Campaign;
        stats: CampaignStatsDto;
      }>(`/api/campaigns/${id}`);
      return { campaign: detail.campaign, stats: detail.stats };
    },
    refetchInterval: (query) =>
      query.state.data?.stats?.jobs_pending ? 5000 : false,
  });
  const running = Boolean(campaignDetail.data?.stats?.jobs_pending);

  const businesses = useQuery({
    queryKey: ["businesses", { campaignId: id }],
    enabled: Boolean(id),
    queryFn: async () => {
      const list = await api.get<{ ok: boolean; items: Business[]; total: number }>(
        `/api/businesses?campaign_id=${encodeURIComponent(id!)}&limit=100`,
      );
      return list.items ?? [];
    },
    refetchInterval: running ? 5000 : false,
  });

  const trackedStatus = trackedJob?.status;
  const jobPoll = useQuery({
    queryKey: ["job", trackedJob?.id],
    enabled: Boolean(trackedJob?.id && !jobTerminal(trackedStatus)),
    queryFn: async () => {
      const res = await api.get<{ ok: boolean; job: Job }>(`/api/jobs/${trackedJob!.id}`);
      return res.job;
    },
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return jobTerminal(status) ? false : 1500;
    },
  });

  const job = jobPoll.data ?? trackedJob;

  useEffect(() => {
    if (!jobPoll.data || !id) return;
    if (jobTerminal(jobPoll.data.status)) {
      void qc.invalidateQueries({ queryKey: ["campaign", id] });
      void qc.invalidateQueries({ queryKey: ["businesses", { campaignId: id }] });
    }
  }, [jobPoll.data, id, qc]);

  const discover = useMutation({
    mutationFn: () =>
      api.post<{ ok: boolean; job: Job }>(`/api/campaigns/${id}/discover`, {}),
    onSuccess: (res) => {
      setTrackedJob(res.job);
      setTab("progress");
      void qc.setQueryData(["job", res.job.id], res.job);
      void qc.invalidateQueries({ queryKey: ["campaign", id] });
      void qc.invalidateQueries({ queryKey: ["businesses", { campaignId: id }] });
    },
    onSettled: () => {
      discovering.current = false;
    },
  });

  function findLeads() {
    if (discovering.current || discover.isPending || running) return;
    discovering.current = true;
    discover.mutate();
  }

  const research = useMutation({
    mutationFn: () => api.post(`/api/campaigns/${id}/research`, {}),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["campaign", id] });
      void qc.invalidateQueries({ queryKey: ["businesses", { campaignId: id }] });
    },
  });

  const busy = discover.isPending ? "discover" : research.isPending ? "research" : null;

  const loadError =
    campaignDetail.isError || businesses.isError
      ? errText(
          campaignDetail.error ?? businesses.error,
          "Failed to load campaign",
        )
      : null;
  const actionError =
    discover.isError
      ? errText(discover.error, "Discover failed")
      : research.isError
        ? errText(research.error, "Research failed")
        : discover.isIdle
          ? (started?.error ?? null)
          : null;
  const error = actionError ?? loadError;

  if (campaignDetail.isPending) {
    return (
      <div className="space-y-6">
        <PageHeader title="Campaign" subtitle="Loading this search…" />
        <PanelSkeleton lines={2} />
        <DetailGridSkeleton />
        <ListSkeleton rows={6} />
      </div>
    );
  }

  const campaign = campaignDetail.data?.campaign;
  const stats = campaignDetail.data?.stats;

  if (!campaign) {
    return (
      <div className="space-y-4">
        <PageHeader backTo="/leads/campaigns" backLabel="Campaigns" title="Campaign" />
        <p className="text-sm text-muted-foreground">{loadError ?? "Campaign not found."}</p>
      </div>
    );
  }

  const geo = campaign.geography || {};
  const businessRows = businesses.data ?? [];
  const needsReview =
    stats?.needs_review ??
    businessRows.filter((biz) => (biz.research_status || "") === "failed").length;
  const visibleRows = reviewOnly
    ? businessRows.filter((biz) => (biz.research_status || "") === "failed")
    : businessRows;
  const storedFilters = campaign.filters as Campaign["filters"] & { max_results?: number };
  const maxResults = storedFilters?.maxResults ?? storedFilters?.max_results;
  const countryName = geo.country ? intlCountryName(geo.country) : "—";
  const place = campaignPlace(geo, countryName);
  const niches = campaignNiches(campaign);

  return (
    <div className="space-y-6">
      <PageHeader
        backTo="/leads/campaigns"
        backLabel="Campaigns"
        title={campaign.name}
        subtitle={[niches.join(", "), place].filter(Boolean).join(" · ")}
        actions={
          <>
            <Button
              type="button"
              variant="accent"
              className="w-full sm:w-auto"
              disabled={Boolean(busy) || running}
              onClick={() => findLeads()}
            >
              {busy === "discover"
                ? "Starting…"
                : running
                  ? "Finding leads…"
                  : "Find leads"}
            </Button>
            <Button
              type="button"
              variant="outline"
              className="w-full sm:w-auto"
              disabled={Boolean(busy)}
              onClick={() => research.mutate()}
            >
              {busy === "research" ? "Queuing…" : "Read websites"}
            </Button>
          </>
        }
      />

      <p className="text-sm text-muted-foreground">
        Find leads searches for businesses, reads their websites, judges who is worth your
        time, collects contacts and writes outreach notes for the ones that qualify.
      </p>

      {error ? (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      ) : null}

      <Tabs value={tab} onValueChange={setTab} className="gap-4">
        <TabsList variant="line" className={wrapTabsList}>
          <TabsTrigger value="leads">Leads</TabsTrigger>
          <TabsTrigger value="progress">Progress</TabsTrigger>
          <TabsTrigger value="settings">Settings</TabsTrigger>
        </TabsList>

        <TabsContent value="leads" className="space-y-4">
          {needsReview > 0 ? (
            <p className="text-sm text-muted-foreground">
              {leadsNeedLook(needsReview)} because the website was blocked or
              unreadable.{" "}
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => setReviewOnly((on) => !on)}
              >
                {reviewOnly ? "Show all leads" : "Show only those leads"}
              </Button>
            </p>
          ) : null}

          {businesses.isPending ? (
            <ListSkeleton rows={6} className="reveal reveal-delay-3" />
          ) : (
            <>
              <div className="reveal reveal-delay-3 space-y-3 sm:hidden">
                {visibleRows.length ? (
                  visibleRows.map((biz) => {
                    const blocked = (biz.research_status || "") === "failed";
                    return (
                      <Card key={biz.id}>
                        <CardContent className="p-4">
                          <Link
                            className={`${tapLink} font-semibold text-accent hover:underline`}
                            to={`/leads/businesses/${biz.id}`}
                          >
                            {biz.name}
                          </Link>
                          <div className="mt-2 flex flex-wrap items-center gap-2">
                            {biz.verdict ? (
                              <VerdictBadge verdict={biz.verdict} score={biz.verdict_score} />
                            ) : null}
                            {blocked ? (
                              <Badge variant="warn">Needs a look</Badge>
                            ) : (
                              <Badge variant="outline">
                                {lifecycleLabel(biz.lifecycle_status)}
                              </Badge>
                            )}
                          </div>
                          <p className={`mt-3 text-xs text-muted-foreground ${wrapText}`}>
                            {formatLocation(biz)}
                          </p>
                          <p className={`mt-1 text-xs text-muted-foreground ${wrapText}`}>
                            {websiteDomain(biz.website_url)}
                          </p>
                        </CardContent>
                      </Card>
                    );
                  })
                ) : (
                  <Card>
                    <CardContent className="px-4 py-6 text-sm text-muted-foreground">
                      {reviewOnly ? (
                        "No leads waiting for a manual look."
                      ) : (
                        <span className="flex flex-wrap items-center gap-3">
                          No businesses yet.
                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            disabled={Boolean(busy) || running}
                            onClick={() => findLeads()}
                          >
                            Find leads
                          </Button>
                        </span>
                      )}
                    </CardContent>
                  </Card>
                )}
              </div>

              <Card className="reveal reveal-delay-3 hidden overflow-hidden sm:block">
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Business</TableHead>
                      <TableHead>Verdict</TableHead>
                      <TableHead>Location</TableHead>
                      <TableHead>Website</TableHead>
                      <TableHead>Stage</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {visibleRows.map((biz) => {
                      const blocked = (biz.research_status || "") === "failed";
                      return (
                        <TableRow key={biz.id}>
                          <TableCell>
                            <Link
                              className={`font-semibold text-accent hover:underline ${wrapText}`}
                              to={`/leads/businesses/${biz.id}`}
                            >
                              {biz.name}
                            </Link>
                          </TableCell>
                          <TableCell>
                            {biz.verdict ? (
                              <VerdictBadge verdict={biz.verdict} score={biz.verdict_score} />
                            ) : (
                              <span className="text-muted-foreground">—</span>
                            )}
                          </TableCell>
                          <TableCell>{formatLocation(biz)}</TableCell>
                          <TableCell className={`max-w-xs text-muted-foreground ${wrapText}`}>
                            {websiteDomain(biz.website_url)}
                          </TableCell>
                          <TableCell>
                            {blocked ? (
                              <Badge variant="warn">Needs a look</Badge>
                            ) : (
                              <Badge variant="outline">{lifecycleLabel(biz.lifecycle_status)}</Badge>
                            )}
                          </TableCell>
                        </TableRow>
                      );
                    })}
                    {visibleRows.length === 0 ? (
                      <TableRow>
                        <TableCell colSpan={5} className="py-6 text-muted-foreground">
                          {reviewOnly ? (
                            "No leads waiting for a manual look."
                          ) : (
                            <span className="flex flex-wrap items-center gap-3">
                              No businesses yet.
                              <Button
                                type="button"
                                variant="outline"
                                size="sm"
                                disabled={Boolean(busy) || running}
                                onClick={() => findLeads()}
                              >
                                Find leads
                              </Button>
                            </span>
                          )}
                        </TableCell>
                      </TableRow>
                    ) : null}
                  </TableBody>
                </Table>
              </Card>
            </>
          )}
        </TabsContent>

        <TabsContent value="progress" className="space-y-4">
          <Card className="reveal reveal-delay-1">
            <CardHeader>
              <CardTitle>Qualified leads</CardTitle>
              <CardDescription>
                Leads that are qualified, ready to contact, or further along.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <p className="font-display text-4xl font-bold tabular-nums text-signal">
                {stats?.qualified_leads ?? 0}
              </p>
            </CardContent>
          </Card>

          <div className="reveal reveal-delay-1 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <StatTile label="Found" value={stats?.businesses_discovered ?? 0} />
            <StatTile label="With website" value={stats?.websites_found ?? 0} />
            <StatTile label="Websites read" value={stats?.researched ?? 0} />
            <StatTile label="Scored" value={stats?.analyzed ?? 0} />
            <StatTile label="Contacts" value={stats?.contacts_found ?? 0} />
            <StatTile label="Still running" value={stats?.jobs_pending ?? 0} />
            <StatTile label="Failed" value={stats?.jobs_failed ?? 0} />
            <StatTile label="Needs a look" value={needsReview} />
          </div>

          {needsReview > 0 ? (
            <p className="text-sm text-muted-foreground">
              {leadsNeedLook(needsReview)} because the website was blocked or
              unreadable.{" "}
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => {
                  setReviewOnly(true);
                  setTab("leads");
                }}
              >
                Show only those leads
              </Button>
            </p>
          ) : null}

          {job ? (
            <div className="reveal reveal-delay-2">
              <JobStatusBanner title="Latest run" job={job} />
            </div>
          ) : (
            <p className="text-sm text-muted-foreground">
              No run yet. Use Find leads to start this search.
            </p>
          )}
        </TabsContent>

        <TabsContent value="settings">
          <Card>
            <CardHeader>
              <CardTitle>Campaign settings</CardTitle>
              <CardDescription>What this search was set up to look for.</CardDescription>
            </CardHeader>
            <CardContent className="grid gap-4 sm:grid-cols-2">
              <div>
                <p className="text-xs font-semibold uppercase tracking-[0.12em] text-muted-foreground">
                  Name
                </p>
                <p className={`mt-1 text-sm ${wrapText}`}>{campaign.name}</p>
              </div>
              <div>
                <p className="text-xs font-semibold uppercase tracking-[0.12em] text-muted-foreground">
                  Industry
                </p>
                {niches.length ? (
                  <div className="mt-1 flex flex-wrap gap-1.5">
                    {niches.map((niche) => (
                      <Badge key={niche} variant="outline">
                        {niche}
                      </Badge>
                    ))}
                  </div>
                ) : (
                  <p className="mt-1 text-sm">—</p>
                )}
              </div>
              <div>
                <p className="text-xs font-semibold uppercase tracking-[0.12em] text-muted-foreground">
                  Status
                </p>
                <p className="mt-1">
                  <Badge variant="outline">{campaignStatusLabel(campaign.status)}</Badge>
                </p>
              </div>
              <div>
                <p className="text-xs font-semibold uppercase tracking-[0.12em] text-muted-foreground">
                  How many to find
                </p>
                <p className="mt-1 text-sm">{maxResults ?? "—"}</p>
              </div>
              <div>
                <p className="text-xs font-semibold uppercase tracking-[0.12em] text-muted-foreground">
                  Country
                </p>
                <p className="mt-1 text-sm">{countryName}</p>
              </div>
              <div>
                <p className="text-xs font-semibold uppercase tracking-[0.12em] text-muted-foreground">
                  States / regions
                </p>
                <p className={`mt-1 text-sm ${wrapText}`}>{geo.states?.join(", ") || "—"}</p>
              </div>
              <div className="sm:col-span-2">
                <p className="text-xs font-semibold uppercase tracking-[0.12em] text-muted-foreground">
                  Cities
                </p>
                <p className={`mt-1 text-sm ${wrapText}`}>{geo.cities?.join(", ") || "Any city in the selected area"}</p>
              </div>
              <div className="sm:col-span-2">
                <p className="text-xs font-semibold uppercase tracking-[0.12em] text-muted-foreground">
                  Description
                </p>
                <p className={`mt-1 text-sm text-muted-foreground ${wrapText}`}>
                  {campaign.description || "No description."}
                </p>
              </div>
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>
    </div>
  );
}
