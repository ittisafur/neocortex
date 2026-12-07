import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { Button } from "@/components/ui/button";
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
import type { Campaign, Job } from "@/lib/types";
import { PageHeader } from "@/features/leads/PageHeader";
import {
  CityMultiSelect,
  CountrySelect,
  StateMultiSelect,
} from "@/features/location/LocationSelects";
import { intlCountryName, pruneCities, type CityPick } from "@/features/location/geo";

type CreateForm = {
  name: string;
  description: string;
  industry: string;
  /** ISO-2 code. */
  country: string;
  /** GeoNames admin1 names, e.g. "Texas", "Dhaka Division". */
  states: string[];
  cities: CityPick[];
  max_results: number;
};

const emptyForm: CreateForm = {
  name: "",
  description: "",
  industry: "",
  country: "US",
  states: [],
  cities: [],
  max_results: 20,
};

function geographyPayload(form: CreateForm) {
  const cities = [...new Set(form.cities.map((c) => c.name))];
  const city_states: Record<string, string> = {};
  for (const c of form.cities) if (c.state) city_states[c.name] = c.state;
  return { country: form.country, states: form.states, cities, city_states };
}

function errText(err: unknown, fallback: string): string {
  return err instanceof Error ? err.message : fallback;
}

export function CampaignsPage() {
  const qc = useQueryClient();
  const [form, setForm] = useState(emptyForm);

  const campaigns = useQuery({
    queryKey: ["campaigns"],
    queryFn: async () => {
      const res = await api.get<{ ok: boolean; campaigns: Campaign[] }>("/api/campaigns");
      return res.campaigns ?? [];
    },
  });

  const createCampaign = useMutation({
    mutationFn: () =>
      api.post("/api/campaigns", {
        name: form.name,
        description: form.description,
        industry: form.industry,
        geography: geographyPayload(form),
        filters: {
          max_results: form.max_results,
          target_decision_makers: [],
          target_services: [],
        },
      }),
    onSuccess: () => {
      setForm(emptyForm);
      void qc.invalidateQueries({ queryKey: ["campaigns"] });
    },
  });

  const discover = useMutation({
    mutationFn: (campaignId: string) =>
      api.post<{ ok: boolean; job: Job }>(`/api/campaigns/${campaignId}/discover`, {}),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["campaigns"] }),
  });

  const listError = campaigns.isError
    ? errText(campaigns.error, "Failed to load campaigns")
    : null;
  const formError = createCampaign.isError
    ? errText(createCampaign.error, "Create failed")
    : null;
  const discoverError =
    discover.isError && discover.variables
      ? errText(discover.error, "Discover failed")
      : null;

  function onSubmit(event: React.FormEvent) {
    event.preventDefault();
    createCampaign.mutate();
  }

  const rows = campaigns.data ?? [];

  return (
    <div className="space-y-8">
      <PageHeader
        title="Campaigns"
        subtitle="Create a geo/industry search, then run discovery."
      />

      <form
        onSubmit={onSubmit}
        className="reveal reveal-delay-1 grid gap-4 border border-line bg-panel p-5 md:grid-cols-2"
      >
        <div className="space-y-1.5">
          <Label htmlFor="campaign-name">Name</Label>
          <Input
            id="campaign-name"
            value={form.name}
            onChange={(e) => setForm({ ...form, name: e.target.value })}
            required
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="campaign-industry">Industry</Label>
          <Input
            id="campaign-industry"
            value={form.industry}
            onChange={(e) => setForm({ ...form, industry: e.target.value })}
            required
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="campaign-country">Country</Label>
          <CountrySelect
            id="campaign-country"
            value={form.country}
            onChange={(country) =>
              setForm({
                ...form,
                country,
                ...(country !== form.country ? { states: [], cities: [] } : {}),
              })
            }
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="campaign-max">Max results</Label>
          <Input
            id="campaign-max"
            type="number"
            min={1}
            max={200}
            value={form.max_results}
            onChange={(e) =>
              setForm({ ...form, max_results: Number(e.target.value) || 20 })
            }
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="campaign-states">States / regions</Label>
          <StateMultiSelect
            id="campaign-states"
            country={form.country}
            values={form.states}
            onChange={(states) =>
              setForm({ ...form, states, cities: pruneCities(form.cities, states) })
            }
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="campaign-cities">Cities</Label>
          <CityMultiSelect
            id="campaign-cities"
            country={form.country}
            states={form.states}
            values={form.cities}
            onChange={(cities) => setForm({ ...form, cities })}
          />
        </div>
        <div className="space-y-1.5 md:col-span-2">
          <Label htmlFor="campaign-description">Description</Label>
          <Input
            id="campaign-description"
            value={form.description}
            onChange={(e) => setForm({ ...form, description: e.target.value })}
          />
        </div>
        <div className="flex justify-end md:col-span-2">
          <Button type="submit" variant="accent" disabled={createCampaign.isPending}>
            {createCampaign.isPending ? "Creating…" : "Create campaign"}
          </Button>
        </div>
        {formError ? <p className="text-sm text-danger md:col-span-2">{formError}</p> : null}
      </form>

      {listError ? <p className="text-sm text-danger">{listError}</p> : null}
      {discoverError ? <p className="text-sm text-danger">{discoverError}</p> : null}

      {campaigns.isPending ? (
        <ListSkeleton rows={6} className="reveal reveal-delay-2" />
      ) : (
        <div className="reveal reveal-delay-2 overflow-hidden border border-line bg-panel">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Name</TableHead>
                <TableHead>Industry</TableHead>
                <TableHead>Geo</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Actions</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {rows.length === 0 ? (
                <TableRow>
                  <TableCell colSpan={5} className="py-8 text-center text-ink/50">
                    No campaigns yet.
                  </TableCell>
                </TableRow>
              ) : (
                rows.map((campaign) => {
                  const geo = campaign.geography || {};
                  const cities = geo.cities ?? [];
                  const states = geo.states ?? [];
                  const isDiscovering =
                    discover.isPending && discover.variables === campaign.id;
                  return (
                    <TableRow key={campaign.id}>
                      <TableCell>
                        <Link
                          to={`/leads/campaigns/${campaign.id}`}
                          className="font-medium text-accent hover:underline"
                        >
                          {campaign.name}
                        </Link>
                      </TableCell>
                      <TableCell>{campaign.industry}</TableCell>
                      <TableCell className="text-ink/70">
                        {cities.join(", ") || states.join(", ") || "—"} ·{" "}
                        <span title={geo.country ? intlCountryName(geo.country) : undefined}>
                          {geo.country || "—"}
                        </span>
                      </TableCell>
                      <TableCell>
                        <Badge variant="outline">{campaign.status}</Badge>
                      </TableCell>
                      <TableCell>
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          disabled={isDiscovering}
                          onClick={() => discover.mutate(campaign.id)}
                        >
                          {isDiscovering ? "Starting…" : "Discover"}
                        </Button>
                      </TableCell>
                    </TableRow>
                  );
                })
              )}
            </TableBody>
          </Table>
        </div>
      )}
    </div>
  );
}
