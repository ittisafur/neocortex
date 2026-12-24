import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Separator } from "@/components/ui/separator";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { formatInt, modelLabel, scoreOutOf100 } from "@/features/leads/brief/format";
import {
  formatDay,
  LongText,
  OriginalMessage,
  scoreReasonInWords,
  sourceName,
  websiteOutcome,
} from "@/features/leads/detail/DetailsCopy";
import type { LeadTabProps } from "@/features/leads/detail/useLeadDetail";
import type { LeadScoreDto, ResearchDto, SourceDto } from "@/features/leads/types";
import { DesktopOnly, PhoneOnly, RecordCard } from "@/features/phone/RecordCards";
import { wrapText } from "@/features/phone/wrap";

type ResearchRecord = ResearchDto & {
  researched_at?: string;
  updated_at?: string;
  created_at?: string;
};

type ScoreRecord = LeadScoreDto & {
  scored_at?: string;
};

function ActionHint({
  canSpend,
  busy,
  label,
  onClick,
  filled,
}: {
  canSpend: boolean;
  busy: boolean;
  label: string;
  onClick: () => void;
  filled: boolean;
}) {
  if (!canSpend) {
    return <p className="text-sm text-muted-foreground">Demo accounts can read results only.</p>;
  }
  return (
    <Button
      type="button"
      variant={filled ? "default" : "outline"}
      disabled={busy}
      onClick={onClick}
    >
      {busy ? "Working…" : label}
    </Button>
  );
}

function GeoCredit({ sources, businessSource }: { sources: SourceDto[]; businessSource: string }) {
  const fromGeoapify =
    sources.some((s) => (s.provider || "").toLowerCase() === "geoapify") ||
    (businessSource || "").toLowerCase() === "geoapify";
  if (!fromGeoapify) return null;
  return (
    <p className="mt-3 text-xs text-muted-foreground">
      Powered by{" "}
      <a
        href="https://www.geoapify.com/"
        target="_blank"
        rel="noreferrer"
        className="inline-flex min-h-10 items-center underline"
      >
        Geoapify
      </a>{" "}
      ·{" "}
      <a
        href="https://www.openstreetmap.org/copyright"
        target="_blank"
        rel="noreferrer"
        className="inline-flex min-h-10 items-center underline"
      >
        © OpenStreetMap contributors
      </a>
    </p>
  );
}

export function DetailsTab({ lead, data, brief }: LeadTabProps) {
  const research = data.research as ResearchRecord | null;
  const score = data.score as ScoreRecord | null;
  const sources = data.sources ?? [];
  const website = websiteOutcome(research?.research_status || "", research?.website_status || "");
  const readAt = research?.researched_at || research?.updated_at || research?.created_at || "";
  const failedRead = website.worked === false;
  const summary = research?.research_summary || "";
  const reasons = score?.explanation ?? [];
  const noWebsiteYet = !research;
  const noScoreYet = !score;
  const canReadWebsite = Boolean(data.business.website_url);
  const filledRead = noWebsiteYet && canReadWebsite;
  const filledScore = noScoreYet && !filledRead;
  const filledAnalysis = !brief && !lead.briefLoading && !filledRead && !filledScore;

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader>
          <CardTitle>Website reading</CardTitle>
          <p className="text-sm text-muted-foreground">
            When the site was read, whether it worked, and what the page said.
          </p>
        </CardHeader>
        <CardContent className="space-y-3">
          {noWebsiteYet ? (
            <>
              <p className="text-sm text-muted-foreground">
                {data.business.website_url
                  ? "The website has not been read yet."
                  : "This listing has no website to read."}
              </p>
              {canReadWebsite ? (
                <ActionHint
                  canSpend={lead.canSpend}
                  busy={lead.busy}
                  label="Update lead"
                  onClick={lead.updateLead}
                  filled={filledRead}
                />
              ) : null}
            </>
          ) : (
            <dl className="space-y-3 text-sm">
              <div>
                <dt className="font-medium text-muted-foreground">When</dt>
                <dd className="mt-0.5">{readAt ? formatDay(readAt) : "Date not recorded."}</dd>
              </div>
              <div>
                <dt className="font-medium text-muted-foreground">Whether it worked</dt>
                <dd
                  className={`mt-0.5 ${
                    website.worked === true
                      ? "text-ok"
                      : website.worked === false
                        ? "text-destructive"
                        : "text-foreground"
                  }`}
                >
                  {website.label}
                </dd>
              </div>
              <div>
                <dt className="font-medium text-muted-foreground">Title</dt>
                <dd className={`mt-0.5 ${wrapText}`}>{research.website_title || "No title recorded."}</dd>
              </div>
              <div>
                <dt className="font-medium text-muted-foreground">Summary</dt>
                <dd className="mt-0.5">
                  {failedRead ? (
                    <>
                      <p className="text-sm text-foreground">The website reading did not finish.</p>
                      <OriginalMessage text={summary} />
                    </>
                  ) : (
                    <LongText text={summary} empty="No summary recorded." />
                  )}
                </dd>
              </div>
              {failedRead && lead.canSpend ? (
                <Button
                  type="button"
                  variant="outline"
                  disabled={lead.busy}
                  onClick={lead.updateLead}
                >
                  {lead.busy ? "Working…" : "Update lead"}
                </Button>
              ) : null}
            </dl>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Older score</CardTitle>
          <p className="text-sm text-muted-foreground">
            The earlier numeric score, with the reasons written out.
          </p>
        </CardHeader>
        <CardContent className="space-y-3">
          {noScoreYet ? (
            <>
              <p className="text-sm text-muted-foreground">No older score yet.</p>
              <ActionHint
                canSpend={lead.canSpend}
                busy={lead.busy}
                label="Score this lead"
                onClick={lead.rescore}
                filled={filledScore}
              />
            </>
          ) : (
            <>
              <p className="font-display text-3xl font-semibold tabular-nums">
                {formatInt(scoreOutOf100(score.overall_score))}
                <span className="ml-2 text-base font-normal text-muted-foreground">out of 100</span>
              </p>
              {score.scored_at ? (
                <p className="text-sm text-muted-foreground">Scored {formatDay(score.scored_at)}</p>
              ) : null}
              <ul className="grid gap-2 text-sm sm:grid-cols-2">
                <li>How well they match: {formatInt(scoreOutOf100(score.fit_score))}</li>
                <li>How much they need help: {formatInt(scoreOutOf100(score.need_score))}</li>
                <li>Timing: {formatInt(scoreOutOf100(score.timing_score))}</li>
                <li>
                  How easy to reach: {formatInt(scoreOutOf100(score.contactability_score))}
                </li>
                <li>
                  Match with your services:{" "}
                  {formatInt(scoreOutOf100(score.service_fit_score))}
                </li>
                <li>
                  How sure the score is: {formatInt(scoreOutOf100(score.confidence_score))}
                </li>
              </ul>
              <Separator />
              {reasons.length ? (
                <ul className="space-y-2 text-sm">
                  {reasons.map((item, i) => (
                    <li key={i}>{scoreReasonInWords(item.label, Number(item.delta) || 0)}</li>
                  ))}
                </ul>
              ) : (
                <p className="text-sm text-muted-foreground">No score reasons recorded.</p>
              )}
            </>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Where the data came from</CardTitle>
        </CardHeader>
        <CardContent>
          {sources.length ? (
            <>
              <PhoneOnly>
                {sources.map((source) => (
                  <RecordCard
                    key={source.id}
                    title={sourceName(source.provider)}
                    fields={[
                      {
                        label: "First seen",
                        value: source.first_seen_at ? formatDay(source.first_seen_at) : "—",
                      },
                      {
                        label: "Last seen",
                        value: source.last_seen_at ? formatDay(source.last_seen_at) : "—",
                      },
                    ]}
                  />
                ))}
              </PhoneOnly>
              <DesktopOnly>
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead className="normal-case tracking-normal">Source</TableHead>
                      <TableHead className="normal-case tracking-normal">First seen</TableHead>
                      <TableHead className="normal-case tracking-normal">Last seen</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {sources.map((source) => (
                      <TableRow key={source.id}>
                        <TableCell>{sourceName(source.provider)}</TableCell>
                        <TableCell className="text-muted-foreground">
                          {source.first_seen_at ? formatDay(source.first_seen_at) : "—"}
                        </TableCell>
                        <TableCell className="text-muted-foreground">
                          {source.last_seen_at ? formatDay(source.last_seen_at) : "—"}
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </DesktopOnly>
            </>
          ) : (
            <p className="text-sm text-muted-foreground">No sources recorded.</p>
          )}
          <GeoCredit sources={sources} businessSource={data.business.source} />
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Analysis record</CardTitle>
        </CardHeader>
        <CardContent className="space-y-2 text-sm">
          {lead.briefLoading ? (
            <p className="text-muted-foreground">Loading the analysis record…</p>
          ) : lead.briefError ? (
            <p className="text-destructive">The analysis record could not be loaded.</p>
          ) : !brief ? (
            <>
              <p className="text-muted-foreground">No analysis yet, so there is no date or model.</p>
              {lead.canSpend ? (
                <Button
                  type="button"
                  variant={filledAnalysis ? "default" : "outline"}
                  disabled={lead.busy}
                  onClick={lead.updateLead}
                >
                  {lead.busy ? "Working…" : "Update lead"}
                </Button>
              ) : (
                <p className="text-muted-foreground">Demo accounts can read results only.</p>
              )}
            </>
          ) : (
            <>
              <p>
                <span className="text-muted-foreground">Analysis date: </span>
                {formatDay(brief.updated_at || brief.created_at)}
              </p>
              <p className={wrapText}>
                <span className="text-muted-foreground">Written by: </span>
                {modelLabel(brief.models?.brief) || "Not recorded."}
              </p>
              <p className={wrapText}>
                <span className="text-muted-foreground">Checked by: </span>
                {modelLabel(brief.models?.check) || "Not checked by a second model."}
              </p>
              {brief.models?.brief && !brief.models?.check ? (
                <p className="text-warn">
                  These claims were not double-checked. Run the analysis again, or check them
                  yourself first.
                </p>
              ) : null}
            </>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
