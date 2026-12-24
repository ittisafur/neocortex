import { Button } from "@/components/ui/button";
import { PanelSkeleton } from "@/components/ui/skeleton";
import { Evidence } from "@/features/leads/brief/Evidence";
import {
  formatConfidence,
  formatInt,
  formatWhen,
  serviceLabel,
} from "@/features/leads/brief/format";
import { PitchResult } from "@/features/leads/brief/PitchResult";
import { RatingBadge, VerdictBadge } from "@/features/leads/brief/VerdictBadge";
import {
  CHECK_ORDER,
  type BriefClaim,
  type BriefFact,
  type LeadBrief,
} from "@/features/leads/brief/types";

function ClaimList({
  items,
  facts,
  empty,
}: {
  items: BriefClaim[] | undefined;
  facts: Record<string, BriefFact>;
  empty: string;
}) {
  const rows = items ?? [];
  if (!rows.length) return <p className="text-sm text-ink/50">{empty}</p>;
  return (
    <ul className="space-y-3">
      {rows.map((claim, i) => (
        <li key={i}>
          <p className="text-sm text-ink/85">{claim.text}</p>
          <Evidence ids={claim.evidence} facts={facts} />
        </li>
      ))}
    </ul>
  );
}

export function LeadBriefPanel({
  brief,
  loading,
  error,
  canSpend,
  busy,
  writingAngleId,
  onRefresh,
  onWritePitch,
}: {
  brief: LeadBrief | null | undefined;
  loading: boolean;
  error: string | null;
  canSpend: boolean;
  busy: boolean;
  writingAngleId: string | null;
  onRefresh: () => void;
  onWritePitch: (angleId: string) => void;
}) {
  if (loading) {
    return (
      <div className="space-y-3">
        <p className="text-sm text-ink/55">Loading the analysis…</p>
        <PanelSkeleton lines={6} />
      </div>
    );
  }

  if (error) {
    return (
      <section className="border border-line bg-panel p-4">
        <h3 className="font-display text-lg font-semibold">AI analysis</h3>
        <p className="mt-2 text-sm text-danger">Could not load the analysis. {error}</p>
        {canSpend ? (
          <Button type="button" className="mt-3" disabled={busy} onClick={onRefresh}>
            Try again
          </Button>
        ) : null}
      </section>
    );
  }

  if (!brief) {
    return (
      <section className="border border-line bg-panel p-4">
        <h3 className="font-display text-lg font-semibold">AI analysis</h3>
        <p className="mt-2 text-sm text-ink/55">
          No analysis yet. Run it to see whether this lead is worth the time, and the best
          angle.
        </p>
        {canSpend ? (
          <Button type="button" className="mt-3" disabled={busy} onClick={onRefresh}>
            {busy ? "Starting…" : "Analyze this lead"}
          </Button>
        ) : (
          <p className="mt-2 text-sm text-ink/45">Demo accounts can read results only.</p>
        )}
      </section>
    );
  }

  const status = (brief.status || "").toLowerCase();
  const facts = brief.facts ?? {};
  const qualification = brief.qualification;
  const analysis = brief.analysis;
  const angles = brief.angles ?? [];
  const services = brief.services ?? [];
  const pitchAngle = angles.find((a) => a.id === brief.pitch?.angle_id);

  return (
    <div className="space-y-4">
      <section className="border border-line bg-panel p-4" aria-labelledby="brief-heading">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <p className="text-[0.65rem] font-semibold uppercase tracking-[0.12em] text-ink/45">
              AI analysis
            </p>
            <div className="mt-2 flex flex-wrap items-center gap-2">
              <VerdictBadge verdict={brief.verdict} score={brief.verdict_score} />
              {status === "stale" ? (
                <span className="text-xs font-semibold uppercase tracking-wider text-warn">
                  Out of date
                </span>
              ) : null}
              {status === "failed" ? (
                <span className="text-xs font-semibold uppercase tracking-wider text-danger">
                  Failed
                </span>
              ) : null}
            </div>
            <h3 id="brief-heading" className="font-display mt-2 text-2xl font-semibold tracking-tight">
              {brief.headline || "No headline"}
            </h3>
            <p className="mt-1 text-xs text-ink/45">
              Updated {formatWhen(brief.updated_at)}
              {brief.verdict_score || brief.verdict_score === 0
                ? ` · Score ${formatInt(Math.round(Number(brief.verdict_score) || 0))}`
                : ""}
            </p>
          </div>
          {canSpend ? (
            <Button type="button" variant="outline" disabled={busy} onClick={onRefresh}>
              {busy ? "Working…" : "Refresh analysis"}
            </Button>
          ) : (
            <p className="text-sm text-ink/45">Demo accounts can read results only.</p>
          )}
        </div>

        {status === "ready" && brief.models?.brief && !brief.models.check ? (
          <p className="mt-3 text-sm text-warn">
            These claims were not double-checked. Refresh the analysis, or check them yourself first.
          </p>
        ) : null}
        {status === "stale" ? (
          <p className="mt-3 text-sm text-warn">
            This analysis is out of date. Refresh it to use the latest facts.
          </p>
        ) : null}
        {status === "failed" ? (
          <p className="mt-3 text-sm text-danger">
            The last analysis did not finish.{" "}
            {canSpend ? "Refresh analysis to try again." : ""}
          </p>
        ) : null}
      </section>

      {status !== "failed" || brief.headline ? (
        <>
          <section className="border border-line bg-panel p-4" aria-labelledby="angles-heading">
            <h3 id="angles-heading" className="font-display text-lg font-semibold">
              Angles
            </h3>
            <p className="mt-1 text-sm text-ink/50">Best first.</p>
            {angles.length ? (
              <ol className="mt-3 space-y-4">
                {angles.map((angle, index) => {
                  const service = services.find((s) => s.key === angle.service_key);
                  const writing = writingAngleId === angle.id;
                  return (
                    <li key={angle.id} className="border border-line/70 p-3">
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div>
                          <p className="text-xs text-ink/45">Angle {index + 1}</p>
                          <h4 className="font-display text-base font-semibold">{angle.title}</h4>
                        </div>
                        {canSpend ? (
                          <Button
                            type="button"
                            size="sm"
                            disabled={busy}
                            onClick={() => onWritePitch(angle.id)}
                          >
                            {writing ? "Writing…" : "Write pitch"}
                          </Button>
                        ) : null}
                      </div>
                      <dl className="mt-3 space-y-2 text-sm">
                        <div>
                          <dt className="text-ink/45">Hook</dt>
                          <dd className="text-base text-ink">{angle.hook || "—"}</dd>
                          <dd>
                            <Evidence ids={angle.evidence} facts={facts} label="Facts it rests on" />
                          </dd>
                        </div>
                        <div>
                          <dt className="text-ink/45">What it may cost them</dt>
                          <dd className="text-ink/85">{angle.cost || "—"}</dd>
                        </div>
                        {angle.why_now ? (
                          <div>
                            <dt className="text-ink/45">Why now</dt>
                            <dd className="text-ink/85">{angle.why_now}</dd>
                          </div>
                        ) : null}
                        <div>
                          <dt className="text-ink/45">Service</dt>
                          <dd className="text-ink/85">
                            {serviceLabel(angle.service_key, service?.label)}
                            {service && !service.offered ? (
                              <span className="ml-2 text-xs text-warn">not in your services</span>
                            ) : null}
                          </dd>
                        </div>
                        {angle.avoid ? (
                          <div>
                            <dt className="text-ink/45">Avoid</dt>
                            <dd className="text-ink/85">{angle.avoid}</dd>
                          </div>
                        ) : null}
                      </dl>
                    </li>
                  );
                })}
              </ol>
            ) : (
              <p className="mt-3 text-sm text-ink/50">
                {(brief.verdict || "").toLowerCase() === "skip"
                  ? "No angles — this lead is a skip."
                  : "No angles yet."}
              </p>
            )}
          </section>

          {analysis?.first_job?.offer ? (
            <section className="border border-line bg-panel p-4" aria-labelledby="first-job-heading">
              <h3 id="first-job-heading" className="font-display text-lg font-semibold">
                Start small
              </h3>
              <p className="mt-2 text-base text-ink">{analysis.first_job.offer}</p>
              <dl className="mt-3 space-y-2 text-sm">
                <div>
                  <dt className="text-ink/45">Why this first</dt>
                  <dd className="text-ink/85">{analysis.first_job.why}</dd>
                  <dd>
                    <Evidence ids={analysis.first_job.evidence} facts={facts} />
                  </dd>
                </div>
                {analysis.first_job.then ? (
                  <div>
                    <dt className="text-ink/45">Can grow into</dt>
                    <dd className="text-ink/85">{analysis.first_job.then}</dd>
                  </div>
                ) : null}
              </dl>
            </section>
          ) : null}

          {brief.pitch ? (
            <PitchResult pitch={brief.pitch} angleTitle={pitchAngle?.title} />
          ) : null}

          <section className="border border-line bg-panel p-4" aria-labelledby="checks-heading">
            <h3 id="checks-heading" className="font-display text-lg font-semibold">
              Qualification
            </h3>
            <ul className="mt-3 grid gap-x-8 gap-y-4 md:grid-cols-2">
              {CHECK_ORDER.map(({ key, label }) => {
                const check = qualification?.[key];
                return (
                  <li key={key}>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-semibold">{label}</span>
                      <RatingBadge rating={check?.rating} />
                    </div>
                    <p className="mt-1 text-sm text-ink/80">{check?.reason || "No reason given."}</p>
                    <Evidence ids={check?.evidence} facts={facts} />
                  </li>
                );
              })}
            </ul>

            <div className="mt-4">
              <h4 className="text-sm font-semibold">Blockers</h4>
              <div className="mt-2">
                <ClaimList
                  items={qualification?.blockers}
                  facts={facts}
                  empty="No blockers listed."
                />
              </div>
            </div>

            <div className="mt-4">
              <h4 className="text-sm font-semibold">Questions to ask</h4>
              {(qualification?.questions ?? []).length ? (
                <ol className="mt-2 list-decimal space-y-1 pl-5 text-sm text-ink/80">
                  {qualification.questions.map((q, i) => (
                    <li key={i}>{q}</li>
                  ))}
                </ol>
              ) : (
                <p className="mt-2 text-sm text-ink/50">No questions listed.</p>
              )}
            </div>
          </section>

          <section className="border border-line bg-panel p-4" aria-labelledby="services-heading">
            <h3 id="services-heading" className="font-display text-lg font-semibold">
              Suggested services
            </h3>
            {services.length ? (
              <ul className="mt-3 flex flex-col gap-3">
                {services.map((svc) => (
                  <li key={svc.key}>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="inline-flex items-center border border-line px-2 py-0.5 text-[0.65rem] font-semibold uppercase tracking-wider text-ink/80">
                        {svc.label || serviceLabel(svc.key)}
                      </span>
                      {!svc.offered ? (
                        <span className="text-xs text-warn">not in your services</span>
                      ) : null}
                      <span className="font-mono text-xs text-ink/45">
                        {formatConfidence(svc.confidence)} confidence
                      </span>
                    </div>
                    <p className="mt-1 text-sm text-ink/80">{svc.reason}</p>
                    <Evidence ids={svc.evidence} facts={facts} />
                  </li>
                ))}
              </ul>
            ) : (
              <p className="mt-3 text-sm text-ink/50">No services suggested.</p>
            )}
          </section>

          <section className="border border-line bg-panel p-4" aria-labelledby="analysis-heading">
            <h3 id="analysis-heading" className="font-display text-lg font-semibold">
              Business analysis
            </h3>
            <dl className="mt-3 space-y-2 text-sm">
              <div>
                <dt className="text-ink/45">What they do</dt>
                <dd className="text-ink/85">{analysis?.what_they_do?.text || "—"}</dd>
                <Evidence ids={analysis?.what_they_do?.evidence} facts={facts} />
              </div>
              <div>
                <dt className="text-ink/45">Who they serve</dt>
                <dd className="text-ink/85">{analysis?.who_they_serve?.text || "—"}</dd>
                <Evidence ids={analysis?.who_they_serve?.evidence} facts={facts} />
              </div>
              <div>
                <dt className="text-ink/45">How customers reach them</dt>
                <dd className="text-ink/85">{analysis?.how_customers_reach_them?.text || "—"}</dd>
                <Evidence ids={analysis?.how_customers_reach_them?.evidence} facts={facts} />
              </div>
            </dl>

            <div className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              <div>
                <h4 className="text-sm font-semibold">Working</h4>
                <div className="mt-2">
                  <ClaimList
                    items={analysis?.working}
                    facts={facts}
                    empty="Nothing listed as working."
                  />
                </div>
              </div>
              <div>
                <h4 className="text-sm font-semibold">Missing</h4>
                <div className="mt-2">
                  <ClaimList
                    items={analysis?.missing}
                    facts={facts}
                    empty="Nothing listed as missing."
                  />
                </div>
              </div>
              <div>
                <h4 className="text-sm font-semibold">Could not check</h4>
                {(analysis?.unknown ?? []).length ? (
                  <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-ink/80">
                    {analysis.unknown.map((item, i) => (
                      <li key={i}>{item}</li>
                    ))}
                  </ul>
                ) : (
                  <p className="mt-2 text-sm text-ink/50">Nothing left unchecked.</p>
                )}
              </div>
            </div>
          </section>
        </>
      ) : null}
    </div>
  );
}
