import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Combobox, type ComboOption } from "@/components/ui/combobox";
import { SERVICE_OPTIONS } from "@/features/leads/brief/types";

export const selectClass =
  "flex h-10 w-full border border-line bg-panel px-3 py-2 text-sm text-ink outline-none transition focus-visible:border-accent focus-visible:ring-2 focus-visible:ring-accent/20";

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

export function leadFilterChips(filters: LeadFilterState): FilterChip[] {
  const chips: FilterChip[] = [];
  if (filters.q) chips.push({ key: "q", label: `Search: ${filters.q}` });
  if (filters.campaignId) chips.push({ key: "campaign_id", label: `Campaign: ${filters.campaignId}` });
  if (filters.industry) chips.push({ key: "industry", label: `Industry: ${filters.industry}` });
  if (filters.country) chips.push({ key: "country", label: `Country: ${filters.country}` });
  if (filters.state) chips.push({ key: "state", label: `State: ${filters.state}` });
  if (filters.verdict) chips.push({ key: "verdict", label: `Verdict: ${filters.verdict}` });
  if (filters.service) {
    const svc = SERVICE_OPTIONS.find((s) => s.key === filters.service);
    chips.push({ key: "service", label: `Service: ${svc?.label ?? filters.service}` });
  }
  if (filters.hasWebsite)
    chips.push({ key: "has_website", label: `Website: ${BOOL_LABEL[filters.hasWebsite] ?? filters.hasWebsite}` });
  if (filters.hasPhone)
    chips.push({ key: "has_phone", label: `Phone: ${BOOL_LABEL[filters.hasPhone] ?? filters.hasPhone}` });
  if (filters.hasEmail)
    chips.push({ key: "has_email", label: `Email: ${BOOL_LABEL[filters.hasEmail] ?? filters.hasEmail}` });
  if (filters.claimed)
    chips.push({ key: "claimed", label: `Claimed: ${BOOL_LABEL[filters.claimed] ?? filters.claimed}` });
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
      label: `Score: ${filters.scoreMin || "any"}–${filters.scoreMax || "any"}`,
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

function BoolSelect({
  id,
  label,
  value,
  onChange,
}: {
  id: string;
  label: string;
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <div className="space-y-1.5">
      <Label htmlFor={id}>{label}</Label>
      <select id={id} className={selectClass} value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">Any</option>
        <option value="true">Yes</option>
        <option value="false">No</option>
      </select>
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
      <legend className="text-sm font-medium text-ink/70">{legend}</legend>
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
  onChange,
}: {
  filters: LeadFilterState;
  countryOptions: ComboOption[];
  stateOptions: ComboOption[];
  facetsPending: boolean;
  countryFallback?: string;
  onChange: (key: string, value: string, clear?: string[]) => void;
}) {
  return (
    <div className="reveal reveal-delay-1 space-y-3">
      <fieldset className="grid gap-3 border border-line bg-panel p-4 sm:grid-cols-2 lg:grid-cols-6">
        <legend className="px-1 text-sm font-semibold text-ink">Find</legend>
        <div className="space-y-1.5 sm:col-span-2">
          <Label htmlFor="biz-q">Search</Label>
          <Input
            id="biz-q"
            value={filters.q}
            onChange={(e) => onChange("q", e.target.value)}
            placeholder="Name, domain, city"
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="biz-campaign">Campaign ID</Label>
          <Input
            id="biz-campaign"
            value={filters.campaignId}
            onChange={(e) => onChange("campaign_id", e.target.value)}
            placeholder="camp_…"
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="biz-industry">Industry</Label>
          <Input
            id="biz-industry"
            value={filters.industry}
            onChange={(e) => onChange("industry", e.target.value)}
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="biz-country">Country</Label>
          <Combobox
            id="biz-country"
            value={filters.country}
            onChange={(v) => onChange("country", v, v === filters.country ? [] : ["state"])}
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
      </fieldset>

      <details className="border border-line bg-panel p-4" open>
        <summary className="cursor-pointer text-sm font-semibold text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/40">
          Qualification
        </summary>
        <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <div className="space-y-1.5">
            <Label htmlFor="biz-verdict">Verdict</Label>
            <select
              id="biz-verdict"
              className={selectClass}
              value={filters.verdict}
              onChange={(e) => onChange("verdict", e.target.value)}
            >
              <option value="">Any</option>
              <option value="strong">Strong</option>
              <option value="possible">Possible</option>
              <option value="skip">Skip</option>
            </select>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="biz-service">Service</Label>
            <select
              id="biz-service"
              className={selectClass}
              value={filters.service}
              onChange={(e) => onChange("service", e.target.value)}
            >
              <option value="">Any</option>
              {SERVICE_OPTIONS.map((svc) => (
                <option key={svc.key} value={svc.key}>
                  {svc.label}
                </option>
              ))}
            </select>
          </div>
          <RangeFields
            legend="Score"
            minId="biz-score-min"
            maxId="biz-score-max"
            min={filters.scoreMin}
            max={filters.scoreMax}
            step="1"
            onMin={(v) => onChange("score_min", v)}
            onMax={(v) => onChange("score_max", v)}
          />
        </div>
      </details>

      <details className="border border-line bg-panel p-4">
        <summary className="cursor-pointer text-sm font-semibold text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/40">
          Contact
        </summary>
        <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <BoolSelect
            id="biz-website"
            label="Website"
            value={filters.hasWebsite}
            onChange={(v) => onChange("has_website", v)}
          />
          <BoolSelect
            id="biz-phone"
            label="Phone"
            value={filters.hasPhone}
            onChange={(v) => onChange("has_phone", v)}
          />
          <BoolSelect
            id="biz-email"
            label="Email"
            value={filters.hasEmail}
            onChange={(v) => onChange("has_email", v)}
          />
          <BoolSelect
            id="biz-claimed"
            label="Claimed"
            value={filters.claimed}
            onChange={(v) => onChange("claimed", v)}
          />
        </div>
      </details>

      <details className="border border-line bg-panel p-4">
        <summary className="cursor-pointer text-sm font-semibold text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/40">
          Listing
        </summary>
        <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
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
        </div>
      </details>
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
        <button
          key={chip.key}
          type="button"
          className="inline-flex items-center gap-1 border border-line bg-panel px-2 py-1 text-xs text-ink hover:border-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/40"
          onClick={() => onRemove(chip)}
        >
          {chip.label}
          <span aria-hidden>×</span>
          <span className="sr-only">Remove filter</span>
        </button>
      ))}
      <Button type="button" variant="ghost" size="sm" onClick={onClear}>
        Clear filters
      </Button>
    </div>
  );
}
