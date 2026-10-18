import { useEffect, useMemo, useState } from "react";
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

export function BusinessesPage() {
  const [params, setParams] = useSearchParams();
  const [items, setItems] = useState<Business[]>([]);
  const [total, setTotal] = useState(0);
  const [error, setError] = useState<string | null>(null);

  const q = params.get("q") ?? "";
  const campaignId = params.get("campaign_id") ?? "";
  const industry = params.get("industry") ?? "";
  const country = params.get("country") ?? "";
  const state = params.get("state") ?? "";

  useEffect(() => {
    const qs = new URLSearchParams();
    if (campaignId) qs.set("campaign_id", campaignId);
    if (industry) qs.set("industry", industry);
    if (country) qs.set("country", country);
    if (state) qs.set("state", state);
    if (q) qs.set("q", q);
    qs.set("limit", "100");

    void api
      .get<{ ok: boolean; items: Business[]; total: number }>(
        `/api/businesses?${qs.toString()}`,
      )
      .then((res) => {
        setItems(res.items ?? []);
        setTotal(res.total ?? 0);
      })
      .catch((err: unknown) =>
        setError(err instanceof Error ? err.message : "Failed to load businesses"),
      );
  }, [campaignId, industry, country, state, q]);

  function updateFilter(key: string, value: string) {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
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
        subtitle={<span className="font-mono text-xs">{total} total</span>}
      />

      <div className="reveal reveal-delay-1 grid gap-3 border border-line bg-panel p-4 md:grid-cols-5">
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
          <Input
            id="biz-country"
            value={country}
            onChange={(e) => updateFilter("country", e.target.value)}
          />
        </div>
      </div>

      {error ? <p className="text-sm text-danger">{error}</p> : null}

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
    </div>
  );
}
