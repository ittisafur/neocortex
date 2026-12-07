import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  flexRender,
  getCoreRowModel,
  useReactTable,
  type ColumnDef,
} from "@tanstack/react-table";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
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
import type { Business } from "@/lib/types";
import { PageHeader } from "@/features/leads/PageHeader";
import { Combobox, type ComboOption } from "@/components/ui/combobox";
import { intlCountryName, useCountries } from "@/features/location/geo";

type Facets = {
  countries: { country: string; count: number }[];
  states: Record<string, { state: string; count: number }[]>;
};

export function BusinessesPage() {
  const [params, setParams] = useSearchParams();

  const q = params.get("q") ?? "";
  const campaignId = params.get("campaign_id") ?? "";
  const industry = params.get("industry") ?? "";
  const country = params.get("country") ?? "";
  const state = params.get("state") ?? "";

  const businesses = useQuery({
    queryKey: ["businesses", { campaignId, industry, country, state, q }],
    queryFn: async () => {
      const qs = new URLSearchParams();
      if (campaignId) qs.set("campaign_id", campaignId);
      if (industry) qs.set("industry", industry);
      if (country) qs.set("country", country);
      if (state) qs.set("state", state);
      if (q) qs.set("q", q);
      qs.set("limit", "100");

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
      (facets.data?.states?.[country] ?? []).map(({ state: name, count }) => ({
        value: name,
        label: name,
        hint: String(count),
      })),
    [facets.data, country],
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
    setParams(next, { replace: true });
  }

  const columns = useMemo<ColumnDef<Business>[]>(
    () => [
      {
        accessorKey: "name",
        header: "Name",
        cell: ({ row }) => (
          <Link
            className="font-semibold text-accent hover:underline"
            to={`/leads/businesses/${row.original.id}`}
          >
            {row.original.name}
          </Link>
        ),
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
        accessorKey: "gbp_claim_status",
        header: "GBP",
        cell: ({ getValue }) => (
          <Badge variant="outline">{String(getValue() || "—")}</Badge>
        ),
      },
      {
        accessorKey: "source",
        header: "Source",
        cell: ({ getValue }) => (
          <span className="font-mono text-xs">{String(getValue() || "—")}</span>
        ),
      },
      {
        accessorKey: "lifecycle_status",
        header: "Lifecycle",
        cell: ({ getValue }) => (
          <span className="font-mono text-xs text-accent">
            {String(getValue() || "—")}
          </span>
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
    <div className="space-y-6">
      <PageHeader
        title="Businesses"
        subtitle={
          <span className="font-mono text-xs">
            {businesses.isPending ? "…" : total} total
          </span>
        }
      />

      <div className="reveal reveal-delay-1 grid gap-3 border border-line bg-panel p-4 md:grid-cols-6">
        <div className="space-y-1.5 md:col-span-2">
          <Label htmlFor="biz-q">Search</Label>
          <Input
            id="biz-q"
            value={q}
            onChange={(e) => updateFilter("q", e.target.value)}
            placeholder="Name, domain, city"
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="biz-campaign">Campaign ID</Label>
          <Input
            id="biz-campaign"
            value={campaignId}
            onChange={(e) => updateFilter("campaign_id", e.target.value)}
            placeholder="camp_…"
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="biz-industry">Industry</Label>
          <Input
            id="biz-industry"
            value={industry}
            onChange={(e) => updateFilter("industry", e.target.value)}
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="biz-country">Country</Label>
          <Combobox
            id="biz-country"
            value={country}
            onChange={(v) => updateFilter("country", v, v === country ? [] : ["state"])}
            options={countryOptions}
            loading={facets.isPending}
            clearLabel="All countries"
            placeholder="All countries"
            searchPlaceholder="Search countries…"
            fallbackLabel={country ? intlCountryName(country) : undefined}
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="biz-state">State</Label>
          <Combobox
            id="biz-state"
            value={state}
            onChange={(v) => updateFilter("state", v)}
            options={stateOptions}
            loading={facets.isPending}
            clearLabel="All states"
            placeholder={country ? "All states" : "Pick a country"}
            searchPlaceholder="Search states…"
            emptyText="No states recorded."
            disabled={!country && !state}
          />
        </div>
      </div>

      {error ? <p className="text-sm text-danger">{error}</p> : null}

      {businesses.isPending ? (
        <ListSkeleton rows={8} className="reveal reveal-delay-2" />
      ) : (
        <div className="reveal reveal-delay-2 overflow-hidden border border-line bg-panel">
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
                  <TableCell colSpan={columns.length} className="py-6 text-ink/50">
                    No businesses found.
                  </TableCell>
                </TableRow>
              )}
            </TableBody>
          </Table>
        </div>
      )}
    </div>
  );
}
