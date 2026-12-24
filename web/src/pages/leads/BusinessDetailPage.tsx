import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useOutletContext, useParams, useSearchParams } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { DetailGridSkeleton, Skeleton } from "@/components/ui/skeleton";
import type { AuthOutletContext } from "@/components/layout/AppShell";
import { api } from "@/lib/api";
import type { Business, Job, Profile } from "@/lib/types";
import { PageHeader } from "@/features/leads/PageHeader";
import { JobStatusBanner } from "@/features/leads/JobStatusBanner";
import { LeadBriefPanel } from "@/features/leads/brief/LeadBriefPanel";
import type { LeadBrief } from "@/features/leads/brief/types";
import type {
  ContactDto,
  DossierDto,
  EnrichmentDto,
  LeadScoreDto,
  ResearchDto,
  SourceDto,
} from "@/features/leads/types";

function PageHeaderSkeleton() {
  return (
    <div className="space-y-3">
      <Skeleton className="h-3 w-24" />
      <Skeleton className="h-8 w-64" />
      <Skeleton className="h-4 w-48" />
    </div>
  );
}

function isTerminal(status?: string) {
  const s = (status || "").toLowerCase();
  return s === "completed" || s === "failed";
}

type BusinessDetailData = {
  business: Business;
  sources: SourceDto[];
  research: ResearchDto | null;
  score: LeadScoreDto | null;
  contacts: ContactDto[];
  enrichment: EnrichmentDto | null;
  dossier: DossierDto | null;
};

type ActionResponse = {
  ok: boolean;
  job?: Job;
  skipped?: boolean;
  reason?: string;
};

function errMessage(err: unknown): string {
  return err instanceof Error ? err.message : "Request failed";
}

export function BusinessDetailPage() {
  const { id } = useParams<{ id: string }>();
  const [searchParams] = useSearchParams();
  const campaignId = searchParams.get("campaign_id") ?? "";
  const qc = useQueryClient();
  const { user } = useOutletContext<AuthOutletContext>();
  const canSpend = user.role !== "demo";

  const [actionError, setActionError] = useState<string | null>(null);
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [jobSeed, setJobSeed] = useState<Job | null>(null);
  const [jobLabel, setJobLabel] = useState("Job");
  const [profileId, setProfileId] = useState("");
  const [writingAngleId, setWritingAngleId] = useState<string | null>(null);

  const profiles = useQuery({
    queryKey: ["profiles"],
    queryFn: async () => {
      const res = await api.get<{ ok: boolean; profiles: Profile[] }>("/api/profiles");
      return res.profiles ?? [];
    },
  });

  useEffect(() => {
    if (profileId) return;
    const first = profiles.data?.[0]?.id;
    if (first) setProfileId(first);
  }, [profiles.data, profileId]);

  const detail = useQuery({
    queryKey: ["business-detail", id],
    enabled: Boolean(id),
    queryFn: async (): Promise<BusinessDetailData> => {
      const detailRes = await api.get<{
        ok: boolean;
        business: Business;
        sources: SourceDto[];
      }>(`/api/businesses/${id}`);

      const [res, sc, contactRes, dossierRes] = await Promise.all([
        api.get<{ ok: boolean; research: ResearchDto | null }>(
          `/api/businesses/${id}/research`,
        ),
        api.get<{ ok: boolean; score: LeadScoreDto | null }>(
          `/api/businesses/${id}/score`,
        ),
        api.get<{
          ok: boolean;
          enrichment: EnrichmentDto | null;
          contacts: ContactDto[];
        }>(`/api/businesses/${id}/contacts`),
        api.get<{ ok: boolean; dossier: DossierDto | null }>(
          `/api/businesses/${id}/dossier`,
        ),
      ]);

      return {
        business: detailRes.business,
        sources: detailRes.sources ?? [],
        research: res.research,
        score: sc.score,
        contacts: contactRes.contacts ?? [],
        enrichment: contactRes.enrichment,
        dossier: dossierRes.dossier,
      };
    },
  });

  const briefQuery = useQuery({
    queryKey: ["business-brief", id],
    enabled: Boolean(id),
    queryFn: async () => {
      const res = await api.get<{ ok: boolean; brief: LeadBrief | null }>(
        `/api/businesses/${id}/brief`,
      );
      return res.brief ?? null;
    },
  });

  const jobQuery = useQuery({
    queryKey: ["job", activeJobId],
    enabled: Boolean(activeJobId),
    queryFn: () =>
      api.get<{ ok: boolean; job: Job }>(`/api/jobs/${activeJobId}`),
    refetchInterval: (query) => {
      const status = (query.state.data?.job?.status || "").toLowerCase();
      return isTerminal(status) ? false : 1500;
    },
  });

  const activeJob = jobQuery.data?.job ?? jobSeed;

  useEffect(() => {
    const job = jobQuery.data?.job;
    if (!job || !activeJobId) return;
    const status = (job.status || "").toLowerCase();
    if (!isTerminal(status)) return;

    if (status === "failed") {
      setActionError(job.error || `${jobLabel} failed`);
    }
    void qc.invalidateQueries({ queryKey: ["business-detail", id] });
    void qc.invalidateQueries({ queryKey: ["business-brief", id] });
    setActiveJobId(null);
    setJobSeed(null);
    setWritingAngleId(null);
  }, [jobQuery.data?.job, activeJobId, jobLabel, id, qc]);

  function onJobStarted(job: Job, label: string) {
    setActionError(null);
    setJobLabel(label);
    setJobSeed(job);
    setActiveJobId(job.id);
  }

  async function handleActionResult(res: ActionResponse, label: string) {
    if (res.skipped) {
      await qc.invalidateQueries({ queryKey: ["business-detail", id] });
      await qc.invalidateQueries({ queryKey: ["business-brief", id] });
      setWritingAngleId(null);
      return;
    }
    if (res.job) {
      onJobStarted(res.job, label);
      return;
    }
    await qc.invalidateQueries({ queryKey: ["business-detail", id] });
    await qc.invalidateQueries({ queryKey: ["business-brief", id] });
    setWritingAngleId(null);
  }

  const researchMutation = useMutation({
    mutationFn: () =>
      api.post<ActionResponse>(`/api/businesses/${id}/research`, { force: true }),
    onSuccess: (res) => void handleActionResult(res, "Website research"),
    onError: (err) => setActionError(errMessage(err)),
  });

  const analyzeMutation = useMutation({
    mutationFn: () =>
      api.post<ActionResponse>(`/api/businesses/${id}/analyze`, { force: true }),
    onSuccess: (res) => void handleActionResult(res, "AI analysis"),
    onError: (err) => setActionError(errMessage(err)),
  });

  const enrichMutation = useMutation({
    mutationFn: () =>
      api.post<ActionResponse>(`/api/businesses/${id}/enrich`, { force: true }),
    onSuccess: (res) => void handleActionResult(res, "Contact enrichment"),
    onError: (err) => setActionError(errMessage(err)),
  });

  const dossierMutation = useMutation({
    mutationFn: () =>
      api.post<ActionResponse>(`/api/businesses/${id}/dossier`, {
        force: true,
        campaign_id: campaignId,
      }),
    onSuccess: (res) => void handleActionResult(res, "Dossier"),
    onError: (err) => setActionError(errMessage(err)),
  });

  const briefMutation = useMutation({
    mutationFn: () =>
      api.post<ActionResponse>(`/api/businesses/${id}/brief`, { force: true }),
    onSuccess: (res) => void handleActionResult(res, "AI analysis"),
    onError: (err) => setActionError(errMessage(err)),
  });

  const pitchMutation = useMutation({
    mutationFn: (angleId: string) =>
      api.post<ActionResponse>(`/api/businesses/${id}/pitch`, { angle_id: angleId }),
    onSuccess: (res) => void handleActionResult(res, "Pitch"),
    onError: (err) => {
      setWritingAngleId(null);
      setActionError(errMessage(err));
    },
  });

  const handoffMutation = useMutation({
    mutationFn: (payload: Record<string, unknown>) =>
      api.post(`/api/businesses/${id}/handoff`, payload),
    onSuccess: () => {
      setActionError(null);
      void qc.invalidateQueries({ queryKey: ["business-detail", id] });
    },
    onError: (err) => setActionError(errMessage(err)),
  });

  const actionPending =
    researchMutation.isPending ||
    analyzeMutation.isPending ||
    enrichMutation.isPending ||
    dossierMutation.isPending ||
    handoffMutation.isPending ||
    briefMutation.isPending ||
    pitchMutation.isPending ||
    Boolean(activeJobId);

  const busy = researchMutation.isPending
    ? "research"
    : analyzeMutation.isPending
      ? "analyze"
      : enrichMutation.isPending
        ? "enrich"
        : dossierMutation.isPending
          ? "dossier"
          : handoffMutation.isPending
            ? "handoff"
            : briefMutation.isPending
              ? "brief"
              : pitchMutation.isPending
                ? "pitch"
                : null;

  if (detail.isPending) {
    return (
      <div className="space-y-6">
        <PageHeaderSkeleton />
        <DetailGridSkeleton className="gap-4 lg:grid-cols-2" />
      </div>
    );
  }

  if (detail.isError || !detail.data?.business) {
    return (
      <p className="text-sm text-ink/60">
        {detail.isError ? errMessage(detail.error) : "Business not found."}
      </p>
    );
  }

  const {
    business,
    sources,
    research,
    score,
    contacts,
    enrichment,
    dossier,
  } = detail.data;

  const explanation = score?.explanation ?? [];

  function handoff() {
    if (!profileId) {
      setActionError("Select a knowledge profile for voice handoff.");
      return;
    }
    handoffMutation.mutate({
      campaign_id: campaignId,
      company_profile_id: profileId,
      phone: business.phone || "",
      lead_name: business.name,
      company_name: business.name,
      call_opener: dossier?.call_opener || "",
      messaging_angle: dossier?.angle || "",
      dossier_id: dossier?.id || "",
      pain_points: dossier?.pain_summary ?? [],
    });
  }

  const researchStatus = (research?.research_status || "").toLowerCase();
  const enrichStatus = (enrichment?.enrich_status || "").toLowerCase();
  const websiteStatus = (research?.website_status || "").toLowerCase();

  return (
    <div className="space-y-6">
      <PageHeader
        backTo="/leads/businesses"
        backLabel="Businesses"
        title={business.name}
        subtitle={
          <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <span>
              {[business.city, business.state, business.country].filter(Boolean).join(", ") ||
                "Location unknown"}
            </span>
            <span className="font-mono text-xs text-accent">
              {business.lifecycle_status}
            </span>
            <Badge variant="outline">{business.gbp_claim_status || "gbp?"}</Badge>
            {business.website_url ? (
              <a
                href={business.website_url}
                target="_blank"
                rel="noreferrer"
                className="text-accent underline decoration-line underline-offset-2"
              >
                Website
              </a>
            ) : (
              <span className="text-ink/40">No website</span>
            )}
          </span>
        }
        actions={
          canSpend ? (
            <>
              <Button
                type="button"
                variant="outline"
                disabled={actionPending}
                onClick={() => researchMutation.mutate()}
              >
                {busy === "research" ? "Researching…" : "Research"}
              </Button>
              <Button
                type="button"
                disabled={actionPending}
                onClick={() => analyzeMutation.mutate()}
              >
                {busy === "analyze" ? "Analyzing…" : "Analyze"}
              </Button>
              <Button
                type="button"
                variant="accent"
                disabled={actionPending || (!business.domain && !business.website_url)}
                onClick={() => enrichMutation.mutate()}
              >
                {busy === "enrich" ? "Enriching…" : "Enrich"}
              </Button>
              <Button
                type="button"
                variant="outline"
                disabled={actionPending}
                onClick={() => dossierMutation.mutate()}
              >
                {busy === "dossier" ? "Generating…" : "Dossier"}
              </Button>
              <select
                aria-label="Knowledge profile for handoff"
                className="h-9 border border-line bg-panel px-2 text-sm text-ink"
                value={profileId}
                disabled={profiles.isPending || actionPending}
                onChange={(e) => setProfileId(e.target.value)}
              >
                <option value="" disabled>
                  Voice profile…
                </option>
                {(profiles.data || []).map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
              <Button
                type="button"
                variant="outline"
                disabled={actionPending || !profileId}
                onClick={() => handoff()}
              >
                {busy === "handoff" ? "Handing off…" : "Handoff to voice"}
              </Button>
            </>
          ) : (
            <p className="text-sm text-ink/50">Demo accounts can read results only.</p>
          )
        }
      />

      {handoffMutation.isSuccess ? (
        <p className="text-sm text-ok">
          Queued for voice — open{" "}
          <a href="/voice/queue" className="underline decoration-line underline-offset-2">
            Voice queue
          </a>
          .
        </p>
      ) : null}

      {actionError ? <p className="text-sm text-danger">{actionError}</p> : null}

      {activeJob ? (
        <JobStatusBanner title={jobLabel} job={activeJob} />
      ) : null}

      <LeadBriefPanel
        brief={briefQuery.data}
        loading={briefQuery.isPending}
        error={
          briefQuery.isError
            ? errMessage(briefQuery.error)
            : null
        }
        canSpend={canSpend}
        busy={actionPending}
        writingAngleId={writingAngleId}
        onRefresh={() => briefMutation.mutate()}
        onWritePitch={(angleId) => {
          setWritingAngleId(angleId);
          pitchMutation.mutate(angleId);
        }}
      />

      <div className="grid gap-4 lg:grid-cols-2">
        <section className="border border-line bg-panel p-4">
          <h3 className="font-display text-lg font-semibold">Research</h3>
          {research ? (
            <div className="mt-3 space-y-2 text-sm">
              <p>
                <span className="text-ink/45">Status</span>{" "}
                <Badge
                  variant={researchStatus === "failed" ? "danger" : "outline"}
                >
                  {research.research_status}
                </Badge>
              </p>
              <p className="text-ink/80">{research.research_summary || "—"}</p>
              {research.website_title ? (
                <p className="text-ink/80">{research.website_title}</p>
              ) : null}
              <p className="flex flex-wrap items-center gap-2">
                <span className="text-ink/45">Website status</span>
                <Badge
                  variant={
                    websiteStatus === "error"
                      ? "danger"
                      : websiteStatus === "ok"
                        ? "ok"
                        : "outline"
                  }
                >
                  {research.website_status || "—"}
                </Badge>
              </p>
            </div>
          ) : (
            <p className="mt-3 text-sm text-ink/50">No research yet.</p>
          )}
        </section>

        <section className="border border-line bg-panel p-4">
          <h3 className="font-display text-lg font-semibold">Lead score</h3>
          {score ? (
            <div className="mt-3 space-y-2 text-sm">
              <p className="font-display text-3xl font-bold tabular-nums">
                {Number(score.overall_score).toFixed(2)}
              </p>
              <div className="grid grid-cols-2 gap-2 text-xs text-ink/60">
                <span>Fit {score.fit_score}</span>
                <span>Need {score.need_score}</span>
                <span>Timing {score.timing_score}</span>
                <span>Contact {score.contactability_score}</span>
              </div>
              {explanation.length ? (
                <ul className="mt-2 space-y-1 text-xs text-ink/60">
                  {explanation.map((item, i) => (
                    <li key={i}>
                      {item.label}: {item.delta > 0 ? "+" : ""}
                      {item.delta}
                    </li>
                  ))}
                </ul>
              ) : null}
            </div>
          ) : (
            <p className="mt-3 text-sm text-ink/50">No score yet. Run analyze.</p>
          )}
        </section>

        <section className="border border-line bg-panel p-4">
          <h3 className="font-display text-lg font-semibold">Contacts</h3>
          {enrichment ? (
            <p className="mt-2 flex flex-wrap items-center gap-2 font-mono text-xs text-ink/45">
              <span>Enrichment</span>
              <Badge variant={enrichStatus === "failed" ? "danger" : "outline"}>
                {enrichment.enrich_status}
              </Badge>
              {enrichment.summary ? <span>· {enrichment.summary}</span> : null}
            </p>
          ) : null}
          <ul className="mt-3 space-y-2 text-sm">
            {contacts.map((c) => (
              <li key={c.id} className="border-b border-line/60 pb-2 last:border-0">
                <div className="font-medium">
                  {c.full_name || "Unknown"}{" "}
                  {c.is_primary ? <Badge variant="accent">Primary</Badge> : null}
                </div>
                <div className="text-ink/60">
                  {[c.title, c.email, c.phone].filter(Boolean).join(" · ") || "—"}
                  {/^https:\/\/www\.linkedin\.com\//.test(c.linkedin_url) ? (
                    <>
                      {" · "}
                      <a
                        href={c.linkedin_url}
                        target="_blank"
                        rel="noreferrer"
                        className="underline"
                      >
                        LinkedIn
                      </a>
                    </>
                  ) : null}
                </div>
              </li>
            ))}
            {contacts.length === 0 ? (
              <li className="text-ink/50">No contacts yet.</li>
            ) : null}
          </ul>
        </section>

        <section className="border border-line bg-panel p-4">
          <h3 className="font-display text-lg font-semibold">Dossier</h3>
          {dossier ? (
            <div className="mt-3 space-y-2 text-sm">
              <p>
                <Badge variant={dossier.status === "stale" ? "warn" : "outline"}>
                  {dossier.status === "stale" ? "outdated" : dossier.status}
                </Badge>
              </p>
              {dossier.status === "stale" ? (
                <p className="text-sm text-warn">This note is outdated.</p>
              ) : null}
              <p className="text-ink/80">
                <span className="text-ink/45">Angle:</span> {dossier.angle || "—"}
              </p>
              <p className="text-ink/80">
                <span className="text-ink/45">Opener:</span> {dossier.call_opener || "—"}
              </p>
              <p className="text-ink/80">
                <span className="text-ink/45">Email:</span> {dossier.email_snippet || "—"}
              </p>
              {Array.isArray(dossier.talk_track) && dossier.talk_track.length ? (
                <div>
                  <p className="text-ink/45">Talk track</p>
                  <ul className="mt-1 list-disc pl-5 text-ink/70">
                    {dossier.talk_track.map((line, i) => (
                      <li key={i}>{line}</li>
                    ))}
                  </ul>
                </div>
              ) : (
                <p className="text-ink/80">
                  <span className="text-ink/45">Talk track:</span> —
                </p>
              )}
              {dossier.pain_summary?.length ? (
                <ul className="list-disc pl-5 text-ink/70">
                  {dossier.pain_summary.map((p, i) => (
                    <li key={i}>{p}</li>
                  ))}
                </ul>
              ) : null}
            </div>
          ) : (
            <p className="mt-3 text-sm text-ink/50">No dossier yet.</p>
          )}
        </section>
      </div>

      {sources.length ? (
        <section className="border border-line bg-panel p-4">
          <h3 className="font-display text-lg font-semibold">Sources</h3>
          <ul className="mt-2 space-y-1 font-mono text-xs text-ink/60">
            {sources.map((s) => (
              <li key={s.id}>
                {s.provider}: {s.provider_record_id}
              </li>
            ))}
          </ul>
          {/* Geoapify's free plan requires this credit wherever its data shows. */}
          {sources.some((s) => s.provider === "geoapify") ? (
            <p className="mt-2 text-xs text-ink/50">
              Powered by{" "}
              <a href="https://www.geoapify.com/" target="_blank" rel="noreferrer" className="underline">
                Geoapify
              </a>{" "}
              ·{" "}
              <a
                href="https://www.openstreetmap.org/copyright"
                target="_blank"
                rel="noreferrer"
                className="underline"
              >
                © OpenStreetMap contributors
              </a>
            </p>
          ) : null}
        </section>
      ) : null}
    </div>
  );
}
