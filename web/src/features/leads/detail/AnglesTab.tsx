import { Button } from "@/components/ui/button";
import { AngleCard } from "@/features/leads/detail/AngleCard";
import {
  LeadGate,
  UNREAD_SITE_NEXT,
  briefStatus,
  isSkip,
  siteCouldNotBeRead,
} from "@/features/leads/detail/LeadBits";
import type { LeadTabProps } from "@/features/leads/detail/useLeadDetail";

export function AnglesTab({ lead, data, brief }: LeadTabProps) {
  const emptyAction = () => lead.updateLead();
  const emptyLabel = "Update lead";

  return (
    <LeadGate
      lead={lead}
      brief={brief}
      emptyAction={emptyAction}
      emptyLabel={emptyLabel}
    >
      {brief ? <AnglesBody lead={lead} data={data} brief={brief} /> : null}
    </LeadGate>
  );
}

function UnreadSiteHint({
  lead,
}: {
  lead: LeadTabProps["lead"];
}) {
  return (
    <div className="space-y-2">
      <p className="text-sm text-warn">The website could not be read. {UNREAD_SITE_NEXT}</p>
      {lead.canSpend ? (
        <Button
          type="button"
          variant="outline"
          disabled={lead.busy}
          onClick={() => lead.updateLead()}
        >
          {lead.busy ? "Working…" : "Update lead"}
        </Button>
      ) : null}
    </div>
  );
}

function AnglesBody({
  lead,
  data,
  brief,
}: {
  lead: LeadTabProps["lead"];
  data: LeadTabProps["data"];
  brief: NonNullable<LeadTabProps["brief"]>;
}) {
  const facts = brief.facts ?? {};
  const angles = brief.angles ?? [];
  const services = brief.services ?? [];
  const headline = (brief.headline || "").trim();
  const skipped = isSkip(brief);
  const failed = briefStatus(brief) === "failed";
  const unreadSkip =
    skipped && Boolean(data.business.website_url) && siteCouldNotBeRead(brief, data.research);

  if (!angles.length) {
    return (
      <section className="border border-border bg-card p-4">
        <h2 className="font-display text-lg font-semibold">How do I open?</h2>
        {skipped ? (
          <div className="mt-2 space-y-2">
            <p className="text-sm break-words">
              This lead is a skip, so there is no opening angle.
              {headline ? ` ${headline}` : ""}
            </p>
            {unreadSkip ? <UnreadSiteHint lead={lead} /> : null}
          </div>
        ) : failed ? (
          <>
            <p className="mt-2 text-sm text-muted-foreground">
              The last analysis did not finish, so there are no angles yet.
            </p>
            {lead.canSpend ? (
              <Button
                type="button"
                variant="outline"
                className="mt-3"
                disabled={lead.busy}
                onClick={() => lead.updateLead()}
              >
                {lead.busy ? "Working…" : "Update lead"}
              </Button>
            ) : null}
          </>
        ) : (
          <>
            <p className="mt-2 text-sm text-muted-foreground">
              No angles yet. Update the lead to look for a way in.
            </p>
            {lead.canSpend ? (
              <Button
                type="button"
                variant="outline"
                className="mt-3"
                disabled={lead.busy}
                onClick={() => lead.updateLead()}
              >
                {lead.busy ? "Working…" : "Update lead"}
              </Button>
            ) : null}
          </>
        )}
      </section>
    );
  }

  const [best, ...rest] = angles;

  return (
    <div className="space-y-6">
      <section>
        <h2 className="font-display text-xl font-semibold tracking-tight">How do I open?</h2>
        <p className="mt-2 max-w-2xl text-sm text-muted-foreground">
          Start with the first angle. If that one does not land, try the next.
        </p>
      </section>

      <AngleCard
        angle={best}
        service={services.find((s) => s.key === best.service_key)}
        facts={facts}
        leadAngle
        number={1}
        canSpend={lead.canSpend}
        busy={lead.busy}
        writing={lead.writingAngleId === best.id}
        onWritePitch={() => lead.writePitch(best.id)}
      />

      {rest.length ? (
        <section aria-labelledby="other-angles-heading" className="space-y-3">
          <h3 id="other-angles-heading" className="font-display text-base font-semibold">
            Other angles
          </h3>
          <ul className="space-y-3">
            {rest.map((angle, index) => (
              <li key={angle.id}>
                <AngleCard
                  angle={angle}
                  service={services.find((s) => s.key === angle.service_key)}
                  facts={facts}
                  leadAngle={false}
                  number={index + 2}
                  canSpend={lead.canSpend}
                  busy={lead.busy}
                  writing={lead.writingAngleId === angle.id}
                  onWritePitch={() => lead.writePitch(angle.id)}
                />
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </div>
  );
}
