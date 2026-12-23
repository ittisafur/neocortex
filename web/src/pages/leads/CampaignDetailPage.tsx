import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link, useLocation, useParams } from "react-router-dom";
import { Button } from "@/components/ui/button";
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
import { api } from "@/lib/api";
import type { Business, Campaign, Job } from "@/lib/types";
import { PageHeader } from "@/features/leads/PageHeader";
import { StatTile } from "@/features/leads/StatTile";
import { JobStatusBanner } from "@/features/leads/JobStatusBanner";
import type { CampaignStatsDto } from "@/features/leads/types";

function jobTerminal(status: string | undefined): boolean {
  const s = (status || "").toLowerCase();
  return s === "completed" || s === "failed";
}

function errText(err: unknown, fallback: string): string {
  return err instanceof Error ? err.message : fallback;
}

export function CampaignDetailPage() {
  const { id } = useParams<{ id: string }>();
  const qc = useQueryClient();
  // "Find leads" on an ICP starts the run before landing here.
  const started = useLocation().state as { job?: Job; error?: string } | null;
  const [trackedJob, setTrackedJob] = useState<Job | null>(started?.job ?? null);
  const [reviewOnly, setReviewOnly] = useState(false);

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
      void qc.setQueryData(["job", res.job.id], res.job);
      void qc.invalidateQueries({ queryKey: ["campaign", id] });
      void qc.invalidateQueries({ queryKey: ["businesses", { campaignId: id }] });
    },
  });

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
      <p className="text-sm text-ink/60">{loadError ?? "Campaign not found."}</p>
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

  return (
    <div className="space-y-6">
      <PageHeader
        backTo="/leads/campaigns"
        backLabel="Campaigns"
        title={campaign.name}
        subtitle={`${campaign.industry} · ${geo.cities?.join(", ") || "—"} · ${geo.country || "—"}`}
        actions={
          <>
            <Button
              type="button"
              variant="accent"
              disabled={Boolean(busy) || running}
              onClick={() => discover.mutate()}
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
              disabled={Boolean(busy)}
              onClick={() => research.mutate()}
            >
              {busy === "research" ? "Queuing…" : "Research websites"}
            </Button>
          </>
        }
      />

      <p className="text-sm text-ink/60">
        Find leads searches for businesses, reads their websites, scores them against
        your ICP, collects contacts and writes outreach notes for the ones that qualify.
      </p>

      {error ? <p className="text-sm text-danger">{error}</p> : null}

      <div className="reveal reveal-delay-1 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <StatTile label="Discovered" value={stats?.businesses_discovered ?? 0} />
        <StatTile label="With website" value={stats?.websites_found ?? 0} />
        <StatTile label="Researched" value={stats?.researched ?? 0} />
        <StatTile label="Analyzed" value={stats?.analyzed ?? 0} />
        <StatTile label="Qualified" value={stats?.qualified_leads ?? 0} accent />
        <StatTile label="Contacts" value={stats?.contacts_found ?? 0} />
        <StatTile label="Jobs pending" value={stats?.jobs_pending ?? 0} />
        <StatTile label="Jobs failed" value={stats?.jobs_failed ?? 0} />
        <StatTile label="Needs a look" value={needsReview} />
      </div>

      {needsReview > 0 ? (
        <p className="text-sm text-ink/60">
          {needsReview} lead{needsReview === 1 ? "" : "s"} need a manual look
          because the website was blocked or unreadable.{" "}
          <button
            type="button"
            className="font-semibold text-accent hover:underline"
            onClick={() => setReviewOnly((on) => !on)}
          >
            {reviewOnly ? "Show all leads" : "Show only those leads"}
          </button>
        </p>
      ) : null}

      {job ? (
        <div className="reveal reveal-delay-2">
          <JobStatusBanner title="Latest run" job={job} />
        </div>
      ) : null}

      {businesses.isPending ? (
        <ListSkeleton rows={6} className="reveal reveal-delay-3" />
      ) : (
        <div className="reveal reveal-delay-3 overflow-hidden border border-line bg-panel">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Business</TableHead>
                <TableHead>Location</TableHead>
                <TableHead>Website</TableHead>
                <TableHead>Status</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {visibleRows.map((biz) => {
                const blocked = (biz.research_status || "") === "failed";
                return (
                  <TableRow key={biz.id}>
                    <TableCell>
                      <Link
                        className="font-semibold text-accent hover:underline"
                        to={`/leads/businesses/${biz.id}`}
                      >
                        {biz.name}
                      </Link>
                    </TableCell>
                    <TableCell>
                      {[biz.city, biz.state, biz.country].filter(Boolean).join(", ") || "—"}
                    </TableCell>
                    <TableCell className="text-ink/70">
                      {biz.website_url || "—"}
                    </TableCell>
                    <TableCell className="font-mono text-xs">
                      {blocked
                        ? "review by hand"
                        : biz.lifecycle_status || "—"}
                    </TableCell>
                  </TableRow>
                );
              })}
              {visibleRows.length === 0 ? (
                <TableRow>
                  <TableCell colSpan={4} className="py-6 text-ink/50">
                    {reviewOnly
                      ? "No leads waiting for a manual look."
                      : "No businesses yet. Click Find leads."}
                  </TableCell>
                </TableRow>
              ) : null}
            </TableBody>
          </Table>
        </div>
      )}
    </div>
  );
}
