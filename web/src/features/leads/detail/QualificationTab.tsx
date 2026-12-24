import { Button } from "@/components/ui/button";
import { Separator } from "@/components/ui/separator";
import { CopyButton } from "@/features/leads/brief/CopyButton";
import { Evidence } from "@/features/leads/brief/Evidence";
import { ratingLabel, sentenceCase } from "@/features/leads/brief/format";
import type { BriefClaim, BriefFact } from "@/features/leads/brief/types";
import {
  CHECKS,
  LeadGate,
  UNREAD_SITE_NEXT,
  briefStatus,
  isSkip,
  siteCouldNotBeRead,
  verdictSentence,
} from "@/features/leads/detail/LeadBits";
import type { LeadTabProps } from "@/features/leads/detail/useLeadDetail";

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
  if (!rows.length) return <p className="text-sm text-muted-foreground">{empty}</p>;
  return (
    <ul className="space-y-3">
      {rows.map((claim, i) => (
        <li key={i}>
          <p className="text-sm break-words">{sentenceCase(claim.text)}</p>
          <Evidence ids={claim.evidence} facts={facts} />
        </li>
      ))}
    </ul>
  );
}

function ratingClass(rating?: string | null): string {
  const value = (rating || "").toLowerCase();
  if (value === "good") return "text-sm font-medium text-ok";
  if (value === "mixed") return "text-sm font-medium text-warn";
  if (value === "poor") return "text-sm font-medium text-destructive";
  return "text-sm font-medium text-muted-foreground";
}

export function QualificationTab({ lead, data, brief }: LeadTabProps) {
  const emptyAction = () => lead.updateLead();
  const emptyLabel = "Update lead";

  return (
    <LeadGate
      lead={lead}
      brief={brief}
      emptyAction={emptyAction}
      emptyLabel={emptyLabel}
    >
      {brief ? (
        <QualificationBody
          leadCanSpend={lead.canSpend}
          leadBusy={lead.busy}
          onUpdate={() => lead.updateLead()}
          brief={brief}
          research={data.research}
          websiteUrl={data.business.website_url}
        />
      ) : null}
    </LeadGate>
  );
}

function QualificationBody({
  brief,
  research,
  websiteUrl,
  leadCanSpend,
  leadBusy,
  onUpdate,
}: {
  brief: NonNullable<LeadTabProps["brief"]>;
  research: LeadTabProps["data"]["research"];
  websiteUrl: string;
  leadCanSpend: boolean;
  leadBusy: boolean;
  onUpdate: () => void;
}) {
  const facts = brief.facts ?? {};
  const qualification = brief.qualification;
  const questions = qualification?.questions ?? [];
  const questionsText = questions.join("\n");
  const failed = briefStatus(brief) === "failed";
  const hasChecks = CHECKS.some(({ key }) => Boolean(qualification?.[key]?.reason));
  const unreadSkip =
    isSkip(brief) && Boolean(websiteUrl) && siteCouldNotBeRead(brief, research);

  if (failed && !hasChecks && !brief.headline) {
    return (
      <section className="border border-border bg-card p-4">
        <h2 className="font-display text-lg font-semibold">The last analysis did not finish</h2>
        <p className="mt-2 text-sm text-muted-foreground">
          There are no qualification answers to read yet.
        </p>
        {leadCanSpend ? (
          <Button type="button" variant="outline" className="mt-3 w-full sm:w-auto" disabled={leadBusy} onClick={onUpdate}>
            {leadBusy ? "Working…" : "Update lead"}
          </Button>
        ) : null}
      </section>
    );
  }

  return (
    <div className="space-y-6">
      <section>
        <h2 className="font-display text-xl font-semibold tracking-tight">Is it worth my time?</h2>
        <p className="mt-2 max-w-2xl text-base break-words">
          {verdictSentence(brief.verdict, brief.headline, qualification)}
        </p>
        {unreadSkip ? (
          <div className="mt-3 space-y-2">
            <p className="text-sm text-warn">The website could not be read. {UNREAD_SITE_NEXT}</p>
            {leadCanSpend ? (
              <Button type="button" variant="outline" disabled={leadBusy} onClick={onUpdate}>
                {leadBusy ? "Working…" : "Update lead"}
              </Button>
            ) : null}
          </div>
        ) : null}
      </section>

      <section aria-labelledby="checks-heading">
        <h3 id="checks-heading" className="font-display text-lg font-semibold">
          Five checks
        </h3>
        <ul className="mt-3 divide-y divide-border border border-border bg-card">
          {CHECKS.map(({ key, label }) => {
            const check = qualification?.[key];
            return (
              <li
                key={key}
                className="grid gap-1 px-4 py-3 sm:grid-cols-[minmax(0,1fr)_8.5rem] sm:items-start"
              >
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center justify-between gap-2 sm:block">
                    <span className="text-sm font-semibold">{label}</span>
                    <span className={`${ratingClass(check?.rating)} sm:hidden`}>
                      {ratingLabel(check?.rating)}
                    </span>
                  </div>
                  <p className="mt-1 text-sm text-muted-foreground break-words">
                    {sentenceCase(check?.reason) || "No reason given."}
                  </p>
                  <Evidence ids={check?.evidence} facts={facts} />
                </div>
                <span className={`${ratingClass(check?.rating)} hidden sm:block sm:pt-0.5 sm:text-right`}>
                  {ratingLabel(check?.rating)}
                </span>
              </li>
            );
          })}
        </ul>
      </section>

      <Separator />

      <section aria-labelledby="blockers-heading">
        <h3 id="blockers-heading" className="font-display text-lg font-semibold">
          What could stop the deal
        </h3>
        <div className="mt-2">
          <ClaimList
            items={qualification?.blockers}
            facts={facts}
            empty="Nothing listed that would stop the deal."
          />
        </div>
      </section>

      <section aria-labelledby="questions-heading">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <h3 id="questions-heading" className="font-display text-lg font-semibold">
            Questions to ask on the first call
          </h3>
          {questionsText ? <CopyButton text={questionsText} label="questions" /> : null}
        </div>
        {questions.length ? (
          <ol className="mt-2 list-decimal space-y-1 pl-5 text-sm">
            {questions.map((q, i) => (
              <li key={i} className="break-words">
                {sentenceCase(q)}
              </li>
            ))}
          </ol>
        ) : (
          <p className="mt-2 text-sm text-muted-foreground">No questions listed.</p>
        )}
      </section>
    </div>
  );
}
