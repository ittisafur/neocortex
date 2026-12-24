import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  flexRender,
  getCoreRowModel,
  useReactTable,
  type ColumnDef,
} from "@tanstack/react-table";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { ListSkeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { api } from "@/lib/api";
import type { Business, Campaign } from "@/lib/types";
import { PageHeader } from "@/features/leads/PageHeader";
import { type ComboOption } from "@/components/ui/combobox";
import { intlCountryName, useCountries } from "@/features/location/geo";
import { VerdictBadge } from "@/features/leads/brief/VerdictBadge";
import { ServiceTags } from "@/features/leads/ServiceTags";
import {
  FilterChips,
  LeadsFilters,
  chipClearKeys,
  leadFilterChips,
  readLeadFilters,
} from "@/features/leads/LeadsFilters";
import { tapLink, wrapText } from "@/features/phone/wrap";

type Facets = {
  countries: { country: string; count: number }[];
  states: Record<string, { state: string; count: number }[]>;
};

const PAGE_SIZE = 50;

const FILTER_KEYS = [
  "q",
  "campaign_id",
  "industry",
  "country",
  "state",
  "verdict",
  "service",
  "has_website",
  "has_phone",
  "has_email",
  "claimed",
  "rating_min",
  "rating_max",
  "reviews_min",
  "reviews_max",
  "photos_min",
  "photos_max",
  "score_min",
  "score_max",
] as const;

function lifecycleLabel(status: string | undefined): string {
  const s = (status || "").toLowerCase();
  if (s === "discovered") return "Found";
  if (s === "researching") return "Reading website";
  if (s === "analyzing") return "Scoring";
  if (s === "enriching") return "Finding contacts";
  if (s === "contact_found") return "Contacts found";
  if (s === "qualified") return "Qualified";
  if (s === "outreach_ready") return "Ready to contact";
  if (s === "contacted") return "Contacted";
  if (s === "replied") return "Replied";
  if (s === "meeting_booked") return "Meeting booked";
  if (s === "won") return "Won";
  return status || "—";
}

export function BusinessesPage() {
  const [params, setParams] = useSearchParams();
  const filters = readLeadFilters(params);
  const offset = Math.max(0, Number(params.get("offset") || 0) || 0);

  const businesses = useQuery({
    queryKey: ["businesses", { ...filters, offset }],
    queryFn: async () => {
      const qs = new URLSearchParams();
      if (filters.campaignId) qs.set("campaign_id", filters.campaignId);
      if (filters.industry) qs.set("industry", filters.industry);
      if (filters.country) qs.set("country", filters.country);
      if (filters.state) qs.set("state", filters.state);
      if (filters.q) qs.set("q", filters.q);
      if (filters.verdict) qs.set("verdict", filters.verdict);
      if (filters.service) qs.set("service", filters.service);
      if (filters.hasWebsite) qs.set("has_website", filters.hasWebsite);
      if (filters.hasPhone) qs.set("has_phone", filters.hasPhone);
      if (filters.hasEmail) qs.set("has_email", filters.hasEmail);
      if (filters.claimed) qs.set("claimed", filters.claimed);
      if (filters.ratingMin) qs.set("rating_min", filters.ratingMin);
      if (filters.ratingMax) qs.set("rating_max", filters.ratingMax);
      if (filters.reviewsMin) qs.set("reviews_min", filters.reviewsMin);
      if (filters.reviewsMax) qs.set("reviews_max", filters.reviewsMax);
      if (filters.photosMin) qs.set("photos_min", filters.photosMin);
      if (filters.photosMax) qs.set("photos_max", filters.photosMax);
      if (filters.scoreMin) qs.set("score_min", filters.scoreMin);
      if (filters.scoreMax) qs.set("score_max", filters.scoreMax);
      qs.set("limit", String(PAGE_SIZE));
      qs.set("offset", String(offset));

      const res = await api.get<{ ok: boolean; items: Business[]; total: number }>(
        `/api/businesses?${qs.toString()}`,
      );
      return { items: res.items ?? [], total: res.total ?? 0 };
    },
  });

  const facets = useQuery({
    queryKey: ["businesses", "facets"],
    queryFn: () => api.get<{ ok: boolean } & Facets>("/api/businesses/facets"),
    staleTime: 60_000,
  });
  const countries = useCountries();
  const campaigns = useQuery({
    queryKey: ["campaigns"],
    queryFn: async () => {
      const res = await api.get<{ ok: boolean; campaigns: Campaign[] }>("/api/campaigns");
      return res.campaigns ?? [];
    },
  });

  const countryOptions = useMemo<ComboOption[]>(() => {
    const names = new Map((countries.data ?? []).map((c) => [c.code, c.name]));
    return (facets.data?.countries ?? []).map(({ country: code, count }) => ({
      value: code,
      label: `${names.get(code) ?? intlCountryName(code)}${code.length === 2 ? ` (${code})` : ""}`,
      hint: String(count),
    }));
  }, [facets.data, countries.data]);

  const stateOptions = useMemo<ComboOption[]>(
    () =>
      (facets.data?.states?.[filters.country] ?? []).map(({ state: name, count }) => ({
        value: name,
        label: name,
        hint: String(count),
      })),
    [facets.data, filters.country],
  );

  const items = businesses.data?.items ?? [];
  const total = businesses.data?.total ?? 0;
  const error =
    businesses.isError && businesses.error instanceof Error
      ? businesses.error.message
      : businesses.isError
        ? "Failed to load businesses"
        : null;

  function updateFilter(key: string, value: string, clear: string[] = []) {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    for (const k of clear) next.delete(k);
    next.delete("offset");
    setParams(next, { replace: true });
  }

  function setOffset(nextOffset: number) {
    const next = new URLSearchParams(params);
    if (nextOffset > 0) next.set("offset", String(nextOffset));
    else next.delete("offset");
    setParams(next, { replace: true });
  }

  const countryLabel = filters.country
    ? (countries.data ?? []).find((c) => c.code === filters.country)?.name ??
      intlCountryName(filters.country)
    : undefined;
  const chips = leadFilterChips(filters, {
    campaigns: campaigns.data,
    countryLabel,
  });
  const pageStart = total === 0 ? 0 : offset + 1;
  const pageEnd = Math.min(offset + items.length, total);
  const canPrev = offset > 0;
  const canNext = offset + PAGE_SIZE < total;

  const columns = useMemo<ColumnDef<Business>[]>(
    () => [
      {
        accessorKey: "name",
        header: "Name",
        cell: ({ row }) => (
          <div className={`min-w-40 ${wrapText}`}>
            <Link
              className="font-semibold text-accent hover:underline"
              to={`/leads/businesses/${row.original.id}`}
            >
              {row.original.name}
            </Link>
            {row.original.headline ? (
              <p className="mt-0.5 max-w-xs text-xs text-muted-foreground">{row.original.headline}</p>
            ) : null}
          </div>
        ),
      },
      {
        id: "verdict",
        header: "Verdict",
        cell: ({ row }) => (
          <span className="inline-flex whitespace-nowrap">
            <VerdictBadge verdict={row.original.verdict} score={row.original.verdict_score} />
          </span>
        ),
      },
      {
        id: "services",
        header: "Services",
        cell: ({ row }) => <ServiceTags services={row.original.services} />,
      },
      {
        accessorKey: "industry",
        header: "Industry",
        cell: ({ getValue }) => String(getValue() || "—"),
      },
      {
        id: "location",
        header: "Location",
        cell: ({ row }) =>
          [row.original.city, row.original.state, row.original.country]
            .filter(Boolean)
            .join(", ") || "—",
      },
      {
        accessorKey: "lifecycle_status",
        header: "Stage",
        cell: ({ getValue }) => (
          <Badge variant="outline">{lifecycleLabel(String(getValue() || ""))}</Badge>
        ),
      },
    ],
    [],
  );

  const table = useReactTable({
    data: items,
    columns,
    getCoreRowModel: getCoreRowModel(),
  });

  return (
    <div className="space-y-4">
      <PageHeader
        title="Businesses"
        subtitle={
          <span className="font-mono text-xs">
            {businesses.isPending ? "…" : `${total.toLocaleString()} total`}
          </span>
        }
      />

      <LeadsFilters
        filters={filters}
        countryOptions={countryOptions}
        stateOptions={stateOptions}
        facetsPending={facets.isPending}
        countryFallback={filters.country ? intlCountryName(filters.country) : undefined}
        campaigns={campaigns.data ?? []}
        campaignsPending={campaigns.isPending}
        onChange={updateFilter}
      />

      <FilterChips
        chips={chips}
        onRemove={(chip) => {
          const next = new URLSearchParams(params);
          for (const key of chipClearKeys(chip.key)) next.delete(key);
          next.delete("offset");
          setParams(next, { replace: true });
        }}
        onClear={() => {
          const next = new URLSearchParams(params);
          for (const key of FILTER_KEYS) next.delete(key);
          next.delete("offset");
          setParams(next, { replace: true });
        }}
      />

      {error ? (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      ) : null}

      {businesses.isPending ? (
        <ListSkeleton rows={8} className="reveal reveal-delay-2" />
      ) : (
        <>
          <div className="reveal reveal-delay-2 space-y-3 md:hidden">
            {items.length ? (
              items.map((biz) => (
                <Card key={biz.id}>
                  <CardContent className="p-4">
                    <Link
                      className={`${tapLink} font-semibold text-accent hover:underline`}
                      to={`/leads/businesses/${biz.id}`}
                    >
                      {biz.name}
                    </Link>
                    {biz.headline ? (
                      <p className={`mt-1 text-sm text-muted-foreground ${wrapText}`}>{biz.headline}</p>
                    ) : null}
                    <div className="mt-2 flex flex-wrap items-center gap-2">
                      <VerdictBadge verdict={biz.verdict} score={biz.verdict_score} />
                      <Badge variant="outline">{lifecycleLabel(biz.lifecycle_status)}</Badge>
                    </div>
                    <div className="mt-3 min-w-0">
                      <ServiceTags services={biz.services} />
                    </div>
                    <p className={`mt-3 text-xs text-muted-foreground ${wrapText}`}>
                      {[biz.industry, biz.city, biz.state, biz.country].filter(Boolean).join(" · ") ||
                        "—"}
                    </p>
                  </CardContent>
                </Card>
              ))
            ) : (
              <Card>
                <CardContent className="px-4 py-6 text-sm text-muted-foreground">
                  No businesses match these filters. Clear a filter or start a campaign to find more.
                </CardContent>
              </Card>
            )}
          </div>

          <Card className="reveal reveal-delay-2 hidden overflow-hidden md:block">
            <Table>
              <TableHeader>
                {table.getHeaderGroups().map((hg) => (
                  <TableRow key={hg.id}>
                    {hg.headers.map((header) => (
                      <TableHead key={header.id}>
                        {header.isPlaceholder
                          ? null
                          : flexRender(header.column.columnDef.header, header.getContext())}
                      </TableHead>
                    ))}
                  </TableRow>
                ))}
              </TableHeader>
              <TableBody>
                {table.getRowModel().rows.length ? (
                  table.getRowModel().rows.map((row) => (
                    <TableRow key={row.id}>
                      {row.getVisibleCells().map((cell) => (
                        <TableCell key={cell.id}>
                          {flexRender(cell.column.columnDef.cell, cell.getContext())}
                        </TableCell>
                      ))}
                    </TableRow>
                  ))
                ) : (
                  <TableRow>
                    <TableCell colSpan={columns.length} className="py-6 text-muted-foreground">
                      No businesses match these filters. Clear a filter or start a campaign to find more.
                    </TableCell>
                  </TableRow>
                )}
              </TableBody>
            </Table>
          </Card>
        </>
      )}

      {!businesses.isPending && total > 0 ? (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="font-mono text-xs text-muted-foreground">
            {pageStart.toLocaleString()}–{pageEnd.toLocaleString()} of {total.toLocaleString()}
          </p>
          <div className="flex gap-2">
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={!canPrev}
              onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
            >
              Previous
            </Button>
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={!canNext}
              onClick={() => setOffset(offset + PAGE_SIZE)}
            >
              Next
            </Button>
          </div>
        </div>
      ) : null}
    </div>
  );
}
