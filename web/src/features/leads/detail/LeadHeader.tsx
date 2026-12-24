import type { ReactNode } from "react";
import { ArrowLeft, ChevronDown } from "lucide-react";
import { Link, useSearchParams } from "react-router-dom";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { formatInt, formatRelative, formatWhen, sentenceCase } from "@/features/leads/brief/format";
import { VerdictBadge } from "@/features/leads/brief/VerdictBadge";
import {
  briefStatus,
  notDoubleChecked,
  outsideHref,
  phoneHref,
  placeLabel,
  stageLabel,
} from "@/features/leads/detail/LeadBits";
import type { LeadTabProps } from "@/features/leads/detail/useLeadDetail";
import { tapLink, wrapText } from "@/features/phone/wrap";

function Notice({
  tone,
  children,
}: {
  tone: "warn" | "danger";
  children: ReactNode;
}) {
  return (
    <p
      role={tone === "danger" ? "alert" : "status"}
      className={tone === "danger" ? "text-sm text-destructive" : "text-sm text-warn"}
    >
      {children}
    </p>
  );
}

function MetaSep() {
  return (
    <span aria-hidden="true" className="hidden sm:inline">
      ·
    </span>
  );
}

const metaLinkClass =
  `${tapLink} underline decoration-border underline-offset-2 hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40`;

export function LeadHeader({ lead, data, brief }: LeadTabProps) {
  const business = data.business;
  const [params] = useSearchParams();
  const campaignId = params.get("campaign_id");
  const backTo = campaignId
    ? `/leads/businesses?campaign_id=${encodeURIComponent(campaignId)}`
    : "/leads/businesses";
  const place = placeLabel(business);
  const rating = Number(business.rating);
  const reviews = Number(business.review_count);
  const hasRating = Number.isFinite(rating) && rating > 0;
  const hasReviews = Number.isFinite(reviews) && reviews > 0;
  const website = (business.website_url || "").trim();
  const websiteLink = outsideHref(website);
  const maps = (business.google_maps_uri || "").trim();
  const mapsLink = outsideHref(maps);
  const phone = (business.phone || "").trim();
  const status = briefStatus(brief);
  const headline = sentenceCase(brief?.headline || data.business.headline || "") || "No headline yet";
  const ratingBits = [
    hasRating ? rating.toFixed(1) : null,
    hasReviews ? `${formatInt(reviews)} ${reviews === 1 ? "review" : "reviews"}` : null,
  ].filter(Boolean);

  const details: ReactNode[] = [];
  if (place) details.push(<span key="place" className={wrapText}>{place}</span>);
  if (ratingBits.length) details.push(<span key="rating">{ratingBits.join(" · ")}</span>);
  details.push(<span key="stage">{stageLabel(business.lifecycle_status)}</span>);

  const links: ReactNode[] = [];
  if (websiteLink) {
    links.push(
      <a key="website" href={websiteLink} target="_blank" rel="noreferrer" className={metaLinkClass}>
        Website
      </a>,
    );
  } else if (website) {
    links.push(
      <span key="website" className={wrapText}>
        {website}
      </span>,
    );
  }
  if (mapsLink) {
    links.push(
      <a key="maps" href={mapsLink} target="_blank" rel="noreferrer" className={metaLinkClass}>
        Google Maps
      </a>,
    );
  }
  if (phone) {
    links.push(
      <a key="phone" href={phoneHref(phone)} className={metaLinkClass}>
        {phone}
      </a>,
    );
  }

  return (
    <TooltipProvider>
      <header className="space-y-2">
        <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
          <div className="min-w-0 flex-1">
            <Link
              to={backTo}
              className={`${tapLink} gap-1 text-sm font-medium text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40`}
            >
              <ArrowLeft className="size-4" aria-hidden="true" />
              Back to businesses
            </Link>
            <h1 className={`font-display mt-1 text-2xl font-semibold tracking-tight ${wrapText}`}>
              {business.name}
            </h1>
            <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-muted-foreground">
              {details.map((item, i) => (
                <span key={i} className="inline-flex min-w-0 max-w-full items-center gap-x-2">
                  {i > 0 ? <MetaSep /> : null}
                  {item}
                </span>
              ))}
            </p>
            {links.length ? (
              <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted-foreground">
                {links.map((item, i) => (
                  <span key={i} className="inline-flex min-w-0 max-w-full items-center gap-x-2">
                    {i > 0 ? <MetaSep /> : null}
                    {item}
                  </span>
                ))}
              </p>
            ) : null}
          </div>

          {lead.canSpend ? (
            <div className="grid w-full grid-cols-2 gap-2 sm:flex sm:w-auto sm:flex-wrap sm:items-center">
              <Tooltip>
                <TooltipTrigger asChild>
                  <span className="inline-flex w-full sm:w-auto">
                    <Button
                      type="button"
                      className="w-full sm:w-auto"
                      disabled={lead.busy}
                      onClick={() => lead.updateLead()}
                    >
                      {lead.busy ? "Working…" : "Update lead"}
                    </Button>
                  </span>
                </TooltipTrigger>
                <TooltipContent>Re-reads the website, contacts and analysis</TooltipContent>
              </Tooltip>
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button type="button" variant="outline" className="w-full sm:w-auto" disabled={lead.busy}>
                    More
                    <ChevronDown className="size-4" aria-hidden="true" />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end">
                  <DropdownMenuItem
                    disabled={lead.busy}
                    onSelect={() => lead.redoAnalysis()}
                  >
                    Redo the analysis only
                  </DropdownMenuItem>
                  <DropdownMenuItem
                    disabled={lead.busy}
                    onSelect={() => lead.findContacts()}
                  >
                    Find contacts again
                  </DropdownMenuItem>
                  <DropdownMenuItem disabled={lead.busy} onSelect={() => lead.rescore()}>
                    Recalculate the old score
                  </DropdownMenuItem>
                  <DropdownMenuItem
                    disabled={lead.busy}
                    onSelect={() => lead.rewriteNote()}
                  >
                    Rewrite the quick note
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            </div>
          ) : null}
        </div>

        {lead.briefLoading ? (
          <p className="text-sm text-muted-foreground">Loading the analysis…</p>
        ) : null}

        {lead.briefError ? (
          <Notice tone="danger">Could not load the analysis. {lead.briefError}</Notice>
        ) : null}

        {!lead.briefLoading && !lead.briefError && brief ? (
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <VerdictBadge verdict={brief.verdict} score={brief.verdict_score} />
              {status === "stale" ? (
                <Badge variant="warn" className="normal-case tracking-normal">
                  Out of date
                </Badge>
              ) : null}
              {status === "failed" ? (
                <Badge variant="danger" className="normal-case tracking-normal">
                  Last run failed
                </Badge>
              ) : null}
              <h2 className={`font-display min-w-0 text-xl font-semibold tracking-tight ${wrapText}`}>
                {headline}
              </h2>
            </div>
            <Tooltip>
              <TooltipTrigger asChild>
                <button
                  type="button"
                  className="inline-flex min-h-10 items-center text-xs text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40"
                >
                  Updated {formatRelative(brief.updated_at)}
                </button>
              </TooltipTrigger>
              <TooltipContent>{formatWhen(brief.updated_at)}</TooltipContent>
            </Tooltip>
          </div>
        ) : null}

        {!lead.briefLoading && !lead.briefError && !brief ? (
          <Notice tone="warn">This lead has never been analysed.</Notice>
        ) : null}
        {status === "stale" ? (
          <Notice tone="warn">This analysis is out of date. Update the lead to use the latest facts.</Notice>
        ) : null}
        {status === "failed" ? (
          <Notice tone="danger">
            {brief?.error
              ? `The last analysis did not finish. ${brief.error}`
              : "The last analysis did not finish."}
          </Notice>
        ) : null}
        {notDoubleChecked(brief) ? (
          <Notice tone="warn">
            These claims were not double-checked. Redo the analysis, or check them yourself first.
          </Notice>
        ) : null}
      </header>
    </TooltipProvider>
  );
}
