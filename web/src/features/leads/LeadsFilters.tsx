import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Combobox, type ComboOption } from "@/components/ui/combobox";
import { api } from "@/lib/api";
import type { Campaign, SegmentsInsight } from "@/lib/types";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from "@/components/ui/sheet";
import { SERVICE_OPTIONS } from "@/features/leads/brief/types";
import { useIsPhone } from "@/lib/useIsPhone";
import { wrapSelectTrigger } from "@/features/phone/wrap";

const ANY = "__any__";

export type LeadFilterState = {
  q: string;
  campaignId: string;
  industry: string;
  country: string;
  state: string;
  verdict: string;
  service: string;
  hasWebsite: string;
  hasPhone: string;
  hasEmail: string;
  claimed: string;
  ratingMin: string;
  ratingMax: string;
  reviewsMin: string;
  reviewsMax: string;
  photosMin: string;
  photosMax: string;
  scoreMin: string;
  scoreMax: string;
};

export type FilterChip = { key: string; label: string };

const BOOL_LABEL: Record<string, string> = { true: "Yes", false: "No" };

const VERDICT_LABEL: Record<string, string> = {
  strong: "Strong",
  possible: "Possible",
  skip: "Skip",
};

export function readLeadFilters(params: URLSearchParams): LeadFilterState {
  return {
    q: params.get("q") ?? "",
    campaignId: params.get("campaign_id") ?? "",
    industry: params.get("industry") ?? "",
    country: params.get("country") ?? "",
    state: params.get("state") ?? "",
    verdict: params.get("verdict") ?? "",
    service: params.get("service") ?? "",
    hasWebsite: params.get("has_website") ?? "",
    hasPhone: params.get("has_phone") ?? "",
    hasEmail: params.get("has_email") ?? "",
    claimed: params.get("claimed") ?? "",
    ratingMin: params.get("rating_min") ?? "",
    ratingMax: params.get("rating_max") ?? "",
    reviewsMin: params.get("reviews_min") ?? "",
    reviewsMax: params.get("reviews_max") ?? "",
    photosMin: params.get("photos_min") ?? "",
    photosMax: params.get("photos_max") ?? "",
    scoreMin: params.get("score_min") ?? "",
    scoreMax: params.get("score_max") ?? "",
  };
}

export function moreFilterCount(filters: LeadFilterState): number {
  let n = 0;
  if (filters.industry) n += 1;
  if (filters.country) n += 1;
  if (filters.state) n += 1;
  if (filters.hasWebsite) n += 1;
  if (filters.hasPhone) n += 1;
  if (filters.hasEmail) n += 1;
  if (filters.claimed) n += 1;
  if (filters.ratingMin || filters.ratingMax) n += 1;
  if (filters.reviewsMin || filters.reviewsMax) n += 1;
  if (filters.photosMin || filters.photosMax) n += 1;
  if (filters.scoreMin || filters.scoreMax) n += 1;
  return n;
}

export function leadFilterChips(
  filters: LeadFilterState,
  extras?: {
    campaigns?: Pick<Campaign, "id" | "name">[];
    countryLabel?: string;
  },
): FilterChip[] {
  const chips: FilterChip[] = [];
  if (filters.q) chips.push({ key: "q", label: `Search: ${filters.q}` });
  if (filters.campaignId) {
    const campaign = extras?.campaigns?.find((c) => c.id === filters.campaignId);
    chips.push({
      key: "campaign_id",
      label: `Campaign: ${campaign?.name || filters.campaignId}`,
    });
  }
  if (filters.industry) chips.push({ key: "industry", label: `Industry: ${filters.industry}` });
  if (filters.country) {
    chips.push({
      key: "country",
      label: `Country: ${extras?.countryLabel || filters.country}`,
    });
  }
  if (filters.state) chips.push({ key: "state", label: `State: ${filters.state}` });
  if (filters.verdict) {
    chips.push({
      key: "verdict",
      label: `Verdict: ${VERDICT_LABEL[filters.verdict] ?? filters.verdict}`,
    });
  }
  if (filters.service) {
    const svc = SERVICE_OPTIONS.find((s) => s.key === filters.service);
    chips.push({ key: "service", label: `Service: ${svc?.label ?? filters.service}` });
  }
  if (filters.hasWebsite)
    chips.push({
      key: "has_website",
      label: `Website: ${BOOL_LABEL[filters.hasWebsite] ?? filters.hasWebsite}`,
    });
  if (filters.hasPhone)
    chips.push({
      key: "has_phone",
      label: `Phone: ${BOOL_LABEL[filters.hasPhone] ?? filters.hasPhone}`,
    });
  if (filters.hasEmail)
    chips.push({
      key: "has_email",
      label: `Email: ${BOOL_LABEL[filters.hasEmail] ?? filters.hasEmail}`,
    });
  if (filters.claimed)
    chips.push({
      key: "claimed",
      label: `Claimed: ${BOOL_LABEL[filters.claimed] ?? filters.claimed}`,
    });
  if (filters.ratingMin || filters.ratingMax) {
    chips.push({
      key: "rating",
      label: `Rating: ${filters.ratingMin || "any"}–${filters.ratingMax || "any"}`,
    });
  }
  if (filters.reviewsMin || filters.reviewsMax) {
    chips.push({
      key: "reviews",
      label: `Reviews: ${filters.reviewsMin || "any"}–${filters.reviewsMax || "any"}`,
    });
  }
  if (filters.photosMin || filters.photosMax) {
    chips.push({
      key: "photos",
      label: `Photos: ${filters.photosMin || "any"}–${filters.photosMax || "any"}`,
    });
  }
  if (filters.scoreMin || filters.scoreMax) {
    chips.push({
      key: "score",
      label: `Older score: ${filters.scoreMin || "any"}–${filters.scoreMax || "any"}`,
    });
  }
  return chips;
}

export function chipClearKeys(chipKey: string): string[] {
  if (chipKey === "rating") return ["rating_min", "rating_max"];
  if (chipKey === "reviews") return ["reviews_min", "reviews_max"];
  if (chipKey === "photos") return ["photos_min", "photos_max"];
  if (chipKey === "score") return ["score_min", "score_max"];
  if (chipKey === "country") return ["country", "state"];
  return [chipKey];
}

function FilterSelect({
  id,
  label,
  value,
  anyLabel,
  onChange,
  options,
}: {
  id: string;
  label: string;
  value: string;
  anyLabel: string;
  onChange: (value: string) => void;
  options: { value: string; label: string }[];
}) {
  return (
    <div className="min-w-0 space-y-1.5">
      <Label htmlFor={id}>{label}</Label>
      <Select
        value={value || ANY}
        onValueChange={(next) => onChange(next === ANY ? "" : next)}
      >
        <SelectTrigger id={id} className={`${wrapSelectTrigger} h-10 min-h-10`}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={ANY}>{anyLabel}</SelectItem>
          {options.map((opt) => (
            <SelectItem key={opt.value} value={opt.value}>
              {opt.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  );
}

function RangeFields({
  legend,
  minId,
  maxId,
  min,
  max,
  step,
  onMin,
  onMax,
}: {
  legend: string;
  minId: string;
  maxId: string;
  min: string;
  max: string;
  step?: string;
  onMin: (value: string) => void;
  onMax: (value: string) => void;
}) {
  return (
    <fieldset className="space-y-1.5">
      <legend className="text-sm font-medium text-muted-foreground">{legend}</legend>
      <div className="grid grid-cols-2 gap-2">
        <div>
          <Label htmlFor={minId} className="sr-only">
            {legend} minimum
          </Label>
          <Input
            id={minId}
            type="number"
            inputMode="decimal"
            step={step}
            value={min}
            onChange={(e) => onMin(e.target.value)}
            placeholder="Min"
          />
        </div>
        <div>
          <Label htmlFor={maxId} className="sr-only">
            {legend} maximum
          </Label>
          <Input
            id={maxId}
            type="number"
            inputMode="decimal"
            step={step}
            value={max}
            onChange={(e) => onMax(e.target.value)}
            placeholder="Max"
          />
        </div>
      </div>
    </fieldset>
  );
}

export function LeadsFilters({
  filters,
  countryOptions,
  stateOptions,
  facetsPending,
  countryFallback,
  campaigns,
  campaignsPending,
  onChange,
}: {
  filters: LeadFilterState;
  countryOptions: ComboOption[];
  stateOptions: ComboOption[];
  facetsPending: boolean;
  countryFallback?: string;
  campaigns: Pick<Campaign, "id" | "name">[];
  campaignsPending: boolean;
  onChange: (key: string, value: string, clear?: string[]) => void;
}) {
  const [moreOpen, setMoreOpen] = useState(false);
  const isPhone = useIsPhone();
  const extraCount =
    moreFilterCount(filters) +
    (isPhone
      ? (filters.verdict ? 1 : 0) + (filters.service ? 1 : 0) + (filters.campaignId ? 1 : 0)
      : 0);
  const segments = useQuery({
    queryKey: ["insights", "segments"],
    queryFn: () => api<SegmentsInsight>("/api/insights/segments"),
    enabled: moreOpen,
  });
  const industryOptions = useMemo<ComboOption[]>(() => {
    const rows = (segments.data?.byIndustry ?? [])
      .filter((row) => row.industry && row.industry.toLowerCase() !== "unknown")
      .map((row) => ({
        value: row.industry,
        label: row.industry,
        hint: String(row.leads),
      }));
    if (
      filters.industry &&
      !rows.some((row) => row.value === filters.industry)
    ) {
      rows.unshift({ value: filters.industry, label: filters.industry, hint: "" });
    }
    return rows;
  }, [segments.data, filters.industry]);
  const campaignOptions = campaigns.map((c) => ({ value: c.id, label: c.name || c.id }));
  if (
    filters.campaignId &&
    !campaignOptions.some((opt) => opt.value === filters.campaignId)
  ) {
    campaignOptions.unshift({ value: filters.campaignId, label: filters.campaignId });
  }

  const verdictFilter = (
    <FilterSelect
      id="biz-verdict"
      label="Verdict"
      value={filters.verdict}
      anyLabel="Any"
      onChange={(v) => onChange("verdict", v)}
      options={[
        { value: "strong", label: "Strong" },
        { value: "possible", label: "Possible" },
        { value: "skip", label: "Skip" },
      ]}
    />
  );
  const serviceFilter = (
    <FilterSelect
      id="biz-service"
      label="Service"
      value={filters.service}
      anyLabel="Any"
      onChange={(v) => onChange("service", v)}
      options={SERVICE_OPTIONS.map((svc) => ({ value: svc.key, label: svc.label }))}
    />
  );
  const campaignFilter = (
    <div className="min-w-0 space-y-1.5">
      <Label htmlFor="biz-campaign">Campaign</Label>
      <Select
        value={filters.campaignId || ANY}
        onValueChange={(next) => onChange("campaign_id", next === ANY ? "" : next)}
        disabled={campaignsPending && !filters.campaignId}
      >
        <SelectTrigger id="biz-campaign" className={`${wrapSelectTrigger} h-10 min-h-10`}>
          <SelectValue placeholder="Any campaign" />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={ANY}>Any campaign</SelectItem>
          {campaignOptions.map((opt) => (
            <SelectItem key={opt.value} value={opt.value}>
              {opt.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  );

  return (
    <div className="reveal reveal-delay-1">
      <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-[minmax(12rem,1.5fr)_9.5rem_11rem_minmax(10rem,1.1fr)_auto] xl:items-end">
        <div className="min-w-0 space-y-1 sm:col-span-2 xl:col-span-1">
          <Label htmlFor="biz-q">Search</Label>
          <Input
            id="biz-q"
            value={filters.q}
            onChange={(e) => onChange("q", e.target.value)}
            placeholder="Name, domain, city"
          />
        </div>
        {isPhone ? null : (
          <>
            {verdictFilter}
            {serviceFilter}
            {campaignFilter}
          </>
        )}
        <div className="flex items-end sm:col-span-2 xl:col-span-1">
          <Sheet open={moreOpen} onOpenChange={setMoreOpen}>
            <SheetTrigger asChild>
              <Button type="button" variant="outline" className="h-10 w-full xl:w-auto">
                More filters
                {extraCount ? (
                  <span className="font-mono text-xs tabular-nums">{extraCount}</span>
                ) : null}
              </Button>
            </SheetTrigger>
            <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-md">
              <SheetHeader>
                <SheetTitle>More filters</SheetTitle>
                <SheetDescription>
                  Narrow the list by place, contact details, listing, or the older score.
                </SheetDescription>
              </SheetHeader>
              <div className="space-y-6 px-4 pb-6">
                {isPhone ? (
                  <section className="space-y-3">
                    <h2 className="font-display text-sm font-semibold">List</h2>
                    {verdictFilter}
                    {serviceFilter}
                    {campaignFilter}
                  </section>
                ) : null}
                <section className="space-y-3">
                  <h2 className="font-display text-sm font-semibold">Place</h2>
                  <div className="space-y-1.5">
                    <Label htmlFor="biz-industry">Industry</Label>
                    <Combobox
                      id="biz-industry"
                      value={filters.industry}
                      onChange={(v) => onChange("industry", v)}
                      options={industryOptions}
                      loading={segments.isPending}
                      clearLabel="Any industry"
                      placeholder="Any industry"
                      searchPlaceholder="Search industries…"
                      emptyText="No industries recorded."
                      fallbackLabel={filters.industry}
                    />
                  </div>
                  <div className="space-y-1.5">
                    <Label htmlFor="biz-country">Country</Label>
                    <Combobox
                      id="biz-country"
                      value={filters.country}
                      onChange={(v) =>
                        onChange("country", v, v === filters.country ? [] : ["state"])
                      }
                      options={countryOptions}
                      loading={facetsPending}
                      clearLabel="All countries"
                      placeholder="All countries"
                      searchPlaceholder="Search countries…"
                      fallbackLabel={countryFallback}
                    />
                  </div>
                  <div className="space-y-1.5">
                    <Label htmlFor="biz-state">State</Label>
                    <Combobox
                      id="biz-state"
                      value={filters.state}
                      onChange={(v) => onChange("state", v)}
                      options={stateOptions}
                      loading={facetsPending}
                      clearLabel="All states"
                      placeholder={filters.country ? "All states" : "Pick a country"}
                      searchPlaceholder="Search states…"
                      emptyText="No states recorded."
                      disabled={!filters.country && !filters.state}
                    />
                  </div>
                </section>

                <section className="space-y-3">
                  <h2 className="font-display text-sm font-semibold">Contact</h2>
                  <div className="grid gap-3 sm:grid-cols-2">
                    <FilterSelect
                      id="biz-website"
                      label="Website"
                      value={filters.hasWebsite}
                      anyLabel="Any"
                      onChange={(v) => onChange("has_website", v)}
                      options={[
                        { value: "true", label: "Yes" },
                        { value: "false", label: "No" },
                      ]}
                    />
                    <FilterSelect
                      id="biz-phone"
                      label="Phone"
                      value={filters.hasPhone}
                      anyLabel="Any"
                      onChange={(v) => onChange("has_phone", v)}
                      options={[
                        { value: "true", label: "Yes" },
                        { value: "false", label: "No" },
                      ]}
                    />
                    <FilterSelect
                      id="biz-email"
                      label="Email"
                      value={filters.hasEmail}
                      anyLabel="Any"
                      onChange={(v) => onChange("has_email", v)}
                      options={[
                        { value: "true", label: "Yes" },
                        { value: "false", label: "No" },
                      ]}
                    />
                    <FilterSelect
                      id="biz-claimed"
                      label="Claimed listing"
                      value={filters.claimed}
                      anyLabel="Any"
                      onChange={(v) => onChange("claimed", v)}
                      options={[
                        { value: "true", label: "Yes" },
                        { value: "false", label: "No" },
                      ]}
                    />
                  </div>
                </section>

                <section className="space-y-3">
                  <h2 className="font-display text-sm font-semibold">Listing</h2>
                  <RangeFields
                    legend="Rating"
                    minId="biz-rating-min"
                    maxId="biz-rating-max"
                    min={filters.ratingMin}
                    max={filters.ratingMax}
                    step="0.1"
                    onMin={(v) => onChange("rating_min", v)}
                    onMax={(v) => onChange("rating_max", v)}
                  />
                  <RangeFields
                    legend="Reviews"
                    minId="biz-reviews-min"
                    maxId="biz-reviews-max"
                    min={filters.reviewsMin}
                    max={filters.reviewsMax}
                    step="1"
                    onMin={(v) => onChange("reviews_min", v)}
                    onMax={(v) => onChange("reviews_max", v)}
                  />
                  <RangeFields
                    legend="Photos"
                    minId="biz-photos-min"
                    maxId="biz-photos-max"
                    min={filters.photosMin}
                    max={filters.photosMax}
                    step="1"
                    onMin={(v) => onChange("photos_min", v)}
                    onMax={(v) => onChange("photos_max", v)}
                  />
                </section>

                <section className="space-y-3">
                  <h2 className="font-display text-sm font-semibold">Older score</h2>
                  <RangeFields
                    legend="Older score"
                    minId="biz-score-min"
                    maxId="biz-score-max"
                    min={filters.scoreMin}
                    max={filters.scoreMax}
                    step="1"
                    onMin={(v) => onChange("score_min", v)}
                    onMax={(v) => onChange("score_max", v)}
                  />
                </section>
              </div>
            </SheetContent>
          </Sheet>
        </div>
      </div>
    </div>
  );
}

export function FilterChips({
  chips,
  onRemove,
  onClear,
}: {
  chips: FilterChip[];
  onRemove: (chip: FilterChip) => void;
  onClear: () => void;
}) {
  if (!chips.length) return null;
  return (
    <div className="flex flex-wrap items-center gap-2" aria-label="Active filters">
      {chips.map((chip) => (
        <Button
          key={chip.key}
          type="button"
          variant="outline"
          size="sm"
          onClick={() => onRemove(chip)}
        >
          <span className="max-w-full wrap-anywhere break-words">{chip.label}</span>
          <span aria-hidden>×</span>
          <span className="sr-only">Remove {chip.label}</span>
        </Button>
      ))}
      <Button type="button" variant="ghost" size="sm" onClick={onClear}>
        Clear filters
      </Button>
    </div>
  );
}
