import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { Link } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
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
import { NichePicker } from "@/features/leads/NichePicker";
import { campaignNiches } from "@/features/leads/niches";
import { DesktopOnly, EmptyRecord, PhoneOnly, RecordCard } from "@/features/phone/RecordCards";
import { phoneFormButton, tapLink, wrapText } from "@/features/phone/wrap";
import {
  CityMultiSelect,
  CountrySelect,
  StateMultiSelect,
} from "@/features/location/LocationSelects";
import { intlCountryName, pruneCities, type CityPick } from "@/features/location/geo";

type CreateForm = {
  name: string;
  description: string;
  industries: string[];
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
  industries: [],
  country: "US",
  states: [],
  cities: [],
  max_results: 20,
};

/** Searches this run needs at least, after sharing leads across niches. */
function minGoogleSearches(nicheCount: number, cityCount: number, leads: number): number {
  if (nicheCount <= 0) return 0;
  const leadCount = Math.max(1, leads);
  const usedNiches = Math.min(nicheCount, leadCount);
  const places = Math.max(1, cityCount);
  const base = Math.floor(leadCount / usedNiches);
  const extra = leadCount % usedNiches;
  let total = 0;
  for (let i = 0; i < usedNiches; i++) {
    const share = base + (i < extra ? 1 : 0);
    total += Math.min(places, Math.max(1, share));
  }
  return total;
}

function searchHint(nicheCount: number, cityCount: number, searches: number): string {
  const nicheWord = nicheCount === 1 ? "niche" : "niches";
  const searchWord = searches === 1 ? "Google search" : "Google searches";
  if (cityCount > 0) {
    const cityWord = cityCount === 1 ? "city" : "cities";
    return `Uses at least ${searches} ${searchWord} (${nicheCount} ${nicheWord} in ${cityCount} ${cityWord}).`;
  }
  return `Uses at least ${searches} ${searchWord} (${nicheCount} ${nicheWord}).`;
}

function geographyPayload(form: CreateForm) {
  const cities = [...new Set(form.cities.map((c) => c.name))];
  const city_states: Record<string, string> = {};
  for (const c of form.cities) if (c.state) city_states[c.name] = c.state;
  return { country: form.country, states: form.states, cities, city_states };
}

function errText(err: unknown, fallback: string): string {
  return err instanceof Error ? err.message : fallback;
}

function campaignStatusLabel(status: string): string {
  const s = (status || "").toLowerCase();
  if (s === "draft") return "Draft";
  if (s === "active") return "Active";
  return status || "—";
}

export function CampaignsPage() {
  const qc = useQueryClient();
  const [form, setForm] = useState(emptyForm);
  const [nicheError, setNicheError] = useState(false);
  const creating = useRef(false);
  const discovering = useRef(false);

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
        industries: form.industries,
        geography: geographyPayload(form),
        filters: {
          max_results: form.max_results,
          target_decision_makers: [],
          target_services: [],
        },
      }),
    onSuccess: () => {
      setForm(emptyForm);
      setNicheError(false);
      void qc.invalidateQueries({ queryKey: ["campaigns"] });
    },
    onSettled: () => {
      creating.current = false;
    },
  });

  const discover = useMutation({
    mutationFn: (campaignId: string) =>
      api.post<{ ok: boolean; job: Job }>(`/api/campaigns/${campaignId}/discover`, {}),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["campaigns"] }),
    onSettled: () => {
      discovering.current = false;
    },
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
    if (form.industries.length === 0) {
      setNicheError(true);
      document.getElementById("campaign-industries")?.focus();
      return;
    }
    if (creating.current || createCampaign.isPending) return;
    creating.current = true;
    createCampaign.mutate();
  }

  function findLeads(campaignId: string) {
    if (discovering.current || discover.isPending) return;
    discovering.current = true;
    discover.mutate(campaignId);
  }

  const rows = campaigns.data ?? [];

  return (
    <div className="space-y-8">
      <PageHeader
        title="Campaigns"
        subtitle="Search a place and industry, then find businesses to contact."
      />

      <Card className="reveal reveal-delay-1">
        <CardHeader>
          <CardTitle>New campaign</CardTitle>
          <CardDescription>Name the search, pick where to look, then create it.</CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={onSubmit} className="grid gap-4 md:grid-cols-2">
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
              <Label htmlFor="campaign-industries">Industries or niches</Label>
              <NichePicker
                id="campaign-industries"
                values={form.industries}
                onChange={(industries) => {
                  setForm({ ...form, industries });
                  if (industries.length) setNicheError(false);
                }}
              />
              <p className="text-xs text-muted-foreground">
                Pick up to 5, or type your own. Leads are shared evenly between them.
              </p>
              {form.industries.length > 1 ? (
                <p className="text-xs text-muted-foreground">
                  {searchHint(
                    form.industries.length,
                    form.cities.length,
                    minGoogleSearches(
                      form.industries.length,
                      form.cities.length,
                      form.max_results,
                    ),
                  )}
                </p>
              ) : null}
              {nicheError ? (
                <p role="alert" className="text-sm text-destructive">
                  Pick at least one industry or niche.
                </p>
              ) : null}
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
              <Label htmlFor="campaign-max">How many to find</Label>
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
              <Textarea
                id="campaign-description"
                value={form.description}
                onChange={(e) => setForm({ ...form, description: e.target.value })}
              />
            </div>
            <div className="flex justify-end md:col-span-2">
              <Button type="submit" variant="accent" className={phoneFormButton} disabled={createCampaign.isPending}>
                {createCampaign.isPending ? "Creating…" : "Create campaign"}
              </Button>
            </div>
            {formError ? (
              <p role="alert" className="text-sm text-destructive md:col-span-2">
                {formError}
              </p>
            ) : null}
          </form>
        </CardContent>
      </Card>

      {listError ? (
        <p role="alert" className="text-sm text-destructive">
          {listError}
        </p>
      ) : null}
      {discoverError ? (
        <p role="alert" className="text-sm text-destructive">
          {discoverError}
        </p>
      ) : null}

      {campaigns.isPending ? (
        <ListSkeleton rows={6} className="reveal reveal-delay-2" />
      ) : (
        <>
          <PhoneOnly className="reveal reveal-delay-2">
            {rows.length === 0 ? (
              <EmptyRecord>No campaigns yet. Create one above, then find leads.</EmptyRecord>
            ) : (
              rows.map((campaign) => {
                const geo = campaign.geography || {};
                const cities = geo.cities ?? [];
                const states = geo.states ?? [];
                const isDiscovering = discover.isPending && discover.variables === campaign.id;
                const where = `${cities.join(", ") || states.join(", ") || "—"} · ${
                  geo.country ? intlCountryName(geo.country) : "—"
                }`;
                return (
                  <RecordCard
                    key={campaign.id}
                    title={
                      <Link
                        to={`/leads/campaigns/${campaign.id}`}
                        className={`${tapLink} font-medium text-accent hover:underline`}
                      >
                        {campaign.name}
                      </Link>
                    }
                    fields={[
                      { label: "Industry", value: campaignNiches(campaign).join(", ") || "—" },
                      { label: "Where", value: where },
                      {
                        label: "Status",
                        value: <Badge variant="outline">{campaignStatusLabel(campaign.status)}</Badge>,
                      },
                    ]}
                    actions={
                      <Button
                        type="button"
                        variant="outline"
                        disabled={isDiscovering}
                        onClick={() => findLeads(campaign.id)}
                      >
                        {isDiscovering ? "Starting…" : "Find leads"}
                      </Button>
                    }
                  />
                );
              })
            )}
          </PhoneOnly>
          <DesktopOnly>
            <Card className="reveal reveal-delay-2 overflow-hidden">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Name</TableHead>
                    <TableHead>Industry</TableHead>
                    <TableHead>Where</TableHead>
                    <TableHead>Status</TableHead>
                    <TableHead>Actions</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {rows.length === 0 ? (
                    <TableRow>
                      <TableCell colSpan={5} className="py-8 text-center text-muted-foreground">
                        No campaigns yet. Create one above, then find leads.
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
                              className={`font-medium text-accent hover:underline ${wrapText}`}
                            >
                              {campaign.name}
                            </Link>
                          </TableCell>
                          <TableCell className={wrapText}>
                            {campaignNiches(campaign).join(", ") || "—"}
                          </TableCell>
                          <TableCell className={`text-muted-foreground ${wrapText}`}>
                            {cities.join(", ") || states.join(", ") || "—"} ·{" "}
                            <span title={geo.country ? intlCountryName(geo.country) : undefined}>
                              {geo.country ? intlCountryName(geo.country) : "—"}
                            </span>
                          </TableCell>
                          <TableCell>
                            <Badge variant="outline">{campaignStatusLabel(campaign.status)}</Badge>
                          </TableCell>
                          <TableCell>
                            <Button
                              type="button"
                              size="sm"
                              variant="outline"
                              disabled={isDiscovering}
                              onClick={() => findLeads(campaign.id)}
                            >
                              {isDiscovering ? "Starting…" : "Find leads"}
                            </Button>
                          </TableCell>
                        </TableRow>
                      );
                    })
                  )}
                </TableBody>
              </Table>
            </Card>
          </DesktopOnly>
        </>
      )}
    </div>
  );
}
