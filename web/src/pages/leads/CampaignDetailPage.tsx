import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Button } from "@/components/ui/button";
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

export function CampaignDetailPage() {
  const { id } = useParams<{ id: string }>();
  const [campaign, setCampaign] = useState<Campaign | null>(null);
  const [stats, setStats] = useState<CampaignStatsDto | null>(null);
  const [businesses, setBusinesses] = useState<Business[]>([]);
  const [job, setJob] = useState<Job | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!id) return;
    const detail = await api.get<{
      ok: boolean;
      campaign: Campaign;
      stats: CampaignStatsDto;
    }>(`/api/campaigns/${id}`);
    setCampaign(detail.campaign);
    setStats(detail.stats);
    const list = await api.get<{ ok: boolean; items: Business[]; total: number }>(
      `/api/businesses?campaign_id=${encodeURIComponent(id)}&limit=100`,
    );
    setBusinesses(list.items ?? []);
  }, [id]);

  useEffect(() => {
    void load().catch((err: unknown) =>
      setError(err instanceof Error ? err.message : "Failed to load campaign"),
    );
  }, [load]);

  useEffect(() => {
    if (!job) return;
    const status = (job.status || "").toLowerCase();
    if (status === "completed" || status === "failed") return;
    const timer = setInterval(() => {
      void api
        .get<{ ok: boolean; job: Job }>(`/api/jobs/${job.id}`)
        .then(async (res) => {
          setJob(res.job);
          const next = (res.job.status || "").toLowerCase();
          if (next === "completed" || next === "failed") {
            await load();
          }
        })
        .catch(() => undefined);
    }, 1500);
    return () => clearInterval(timer);
  }, [job, load]);

  async function runDiscover() {
    if (!id) return;
    setBusy("discover");
    setError(null);
    try {
      const res = await api.post<{ ok: boolean; job: Job }>(
        `/api/campaigns/${id}/discover`,
        {},
      );
      setJob(res.job);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Discover failed");
    } finally {
      setBusy(null);
    }
  }

  async function runResearch() {
    if (!id) return;
    setBusy("research");
    setError(null);
    try {
      await api.post(`/api/campaigns/${id}/research`, {});
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Research failed");
    } finally {
      setBusy(null);
    }
  }

  if (!campaign) {
    return <p className="text-sm text-ink/60">{error ?? "Loading campaign…"}</p>;
  }

  const geo = campaign.geography || {};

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
              disabled={Boolean(busy)}
              onClick={() => void runDiscover()}
            >
              {busy === "discover" ? "Starting…" : "Run discovery"}
            </Button>
            <Button
              type="button"
              variant="outline"
              disabled={Boolean(busy)}
              onClick={() => void runResearch()}
            >
              {busy === "research" ? "Queuing…" : "Research websites"}
            </Button>
          </>
        }
      />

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
      </div>

      {job ? (
        <div className="reveal reveal-delay-2">
          <JobStatusBanner title="Latest discovery job" job={job} />
        </div>
      ) : null}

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
            {businesses.map((biz) => (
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
                  {biz.lifecycle_status || "—"}
                </TableCell>
              </TableRow>
            ))}
            {businesses.length === 0 ? (
              <TableRow>
                <TableCell colSpan={4} className="py-6 text-ink/50">
                  No businesses yet. Run discovery.
                </TableCell>
              </TableRow>
            ) : null}
          </TableBody>
        </Table>
      </div>
    </div>
  );
}
