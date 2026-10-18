import { useCallback, useEffect, useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { api } from "@/lib/api";
import type { Business, Job } from "@/lib/types";
import { PageHeader } from "@/features/leads/PageHeader";
import { JobStatusBanner } from "@/features/leads/JobStatusBanner";
import type {
  ContactDto,
  DossierDto,
  EnrichmentDto,
  LeadScoreDto,
  ResearchDto,
  SourceDto,
} from "@/features/leads/types";

function isTerminal(status?: string) {
  const s = (status || "").toLowerCase();
  return s === "completed" || s === "failed";
}

export function BusinessDetailPage() {
  const { id } = useParams<{ id: string }>();
  const [searchParams] = useSearchParams();
  const campaignId = searchParams.get("campaign_id") ?? "";

  const [business, setBusiness] = useState<Business | null>(null);
  const [sources, setSources] = useState<SourceDto[]>([]);
  const [research, setResearch] = useState<ResearchDto | null>(null);
  const [score, setScore] = useState<LeadScoreDto | null>(null);
  const [contacts, setContacts] = useState<ContactDto[]>([]);
  const [enrichment, setEnrichment] = useState<EnrichmentDto | null>(null);
  const [dossier, setDossier] = useState<DossierDto | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [activeJob, setActiveJob] = useState<Job | null>(null);
  const [jobLabel, setJobLabel] = useState("Job");

  const load = useCallback(async () => {
    if (!id) return;
    const detail = await api.get<{
      ok: boolean;
      business: Business;
      sources: SourceDto[];
    }>(`/api/businesses/${id}`);
    setBusiness(detail.business);
    setSources(detail.sources ?? []);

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
    setResearch(res.research);
    setScore(sc.score);
    setContacts(contactRes.contacts ?? []);
    setEnrichment(contactRes.enrichment);
    setDossier(dossierRes.dossier);
  }, [id]);

  useEffect(() => {
    void load().catch((err: unknown) =>
      setError(err instanceof Error ? err.message : "Failed to load business"),
    );
  }, [load]);

  async function pollJob(job: Job, label: string) {
    setActiveJob(job);
    setJobLabel(label);
    for (let i = 0; i < 30; i += 1) {
      await new Promise((r) => setTimeout(r, 1500));
      try {
        const res = await api.get<{ ok: boolean; job: Job }>(`/api/jobs/${job.id}`);
        setActiveJob(res.job);
        if (isTerminal(res.job.status)) {
          if ((res.job.status || "").toLowerCase() === "failed") {
            setError(res.job.error || `${label} failed`);
          }
          await load();
          return;
        }
      } catch {
        // keep polling
      }
    }
    await load();
  }

  async function runAction(
    key: string,
    label: string,
    path: string,
    body: Record<string, unknown> = { force: true },
  ) {
    if (!id) return;
    setBusy(key);
    setError(null);
    try {
      const res = await api.post<{
        ok: boolean;
        job?: Job;
        skipped?: boolean;
        reason?: string;
      }>(path, body);
      if (res.skipped) {
        await load();
        return;
      }
      if (res.job) {
        await pollJob(res.job, label);
      } else {
        await load();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : `${label} failed`);
    } finally {
      setBusy(null);
    }
  }

  async function handoff() {
    if (!id || !business) return;
    setBusy("handoff");
    setError(null);
    try {
      await api.post(`/api/businesses/${id}/handoff`, {
        campaign_id: campaignId,
        company_profile_id: "",
        phone: business.phone || "",
        lead_name: business.name,
        company_name: business.name,
        call_opener: dossier?.call_opener || "",
        messaging_angle: dossier?.angle || "",
        dossier_id: dossier?.id || "",
        pain_points: dossier?.pain_summary ?? [],
      });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Handoff failed");
    } finally {
      setBusy(null);
    }
  }

  if (!business) {
    return <p className="text-sm text-ink/60">{error ?? "Loading business…"}</p>;
  }

  const explanation = score?.explanation ?? [];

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
          <>
            <Button
              type="button"
              variant="outline"
              disabled={Boolean(busy)}
              onClick={() =>
                void runAction(
                  "research",
                  "Website research",
                  `/api/businesses/${id}/research`,
                )
              }
            >
              {busy === "research" ? "Researching…" : "Research"}
            </Button>
            <Button
              type="button"
              disabled={Boolean(busy)}
              onClick={() =>
                void runAction(
                  "analyze",
                  "AI analysis",
                  `/api/businesses/${id}/analyze`,
                )
              }
            >
              {busy === "analyze" ? "Analyzing…" : "Analyze"}
            </Button>
            <Button
              type="button"
              variant="accent"
              disabled={Boolean(busy) || (!business.domain && !business.website_url)}
              onClick={() =>
                void runAction(
                  "enrich",
                  "Contact enrichment",
                  `/api/businesses/${id}/enrich`,
                )
              }
            >
              {busy === "enrich" ? "Enriching…" : "Enrich"}
            </Button>
            <Button
              type="button"
              variant="outline"
              disabled={Boolean(busy)}
              onClick={() =>
                void runAction("dossier", "Dossier", `/api/businesses/${id}/dossier`, {
                  force: true,
                  campaign_id: campaignId,
                })
              }
            >
              {busy === "dossier" ? "Generating…" : "Dossier"}
            </Button>
            <Button
              type="button"
              variant="outline"
              disabled={Boolean(busy)}
              onClick={() => void handoff()}
            >
              {busy === "handoff" ? "Handing off…" : "Handoff to voice"}
            </Button>
          </>
        }
      />

      {error ? <p className="text-sm text-danger">{error}</p> : null}

      {activeJob ? (
        <JobStatusBanner title={jobLabel} job={activeJob} />
      ) : null}

      <div className="grid gap-4 lg:grid-cols-2">
        <section className="border border-line bg-panel p-4">
          <h3 className="font-display text-lg font-semibold">Research</h3>
          {research ? (
            <div className="mt-3 space-y-2 text-sm">
              <p>
                <span className="text-ink/45">Status</span>{" "}
                <Badge variant="outline">{research.research_status}</Badge>
              </p>
              <p className="text-ink/80">{research.research_summary || "—"}</p>
              <p className="font-mono text-xs text-ink/50">
                {research.website_title || research.website_status || "—"}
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
            <p className="mt-2 font-mono text-xs text-ink/45">
              Enrichment: {enrichment.enrich_status}
              {enrichment.summary ? ` · ${enrichment.summary}` : ""}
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
                <Badge variant="outline">{dossier.status}</Badge>
              </p>
              <p className="text-ink/80">
                <span className="text-ink/45">Angle:</span> {dossier.angle || "—"}
              </p>
              <p className="text-ink/80">
                <span className="text-ink/45">Opener:</span> {dossier.call_opener || "—"}
              </p>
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
                {s.source}: {s.source_id}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </div>
  );
}
