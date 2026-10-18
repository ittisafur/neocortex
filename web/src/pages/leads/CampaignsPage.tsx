import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Button } from "@/components/ui/button";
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
import type { Campaign, Job } from "@/lib/types";
import { PageHeader } from "@/features/leads/PageHeader";

type CreateForm = {
  name: string;
  description: string;
  industry: string;
  country: string;
  states: string;
  cities: string;
  max_results: number;
};

const emptyForm: CreateForm = {
  name: "",
  description: "",
  industry: "",
  country: "US",
  states: "",
  cities: "",
  max_results: 20,
};

function splitList(raw: string): string[] {
  return raw
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
}

export function CampaignsPage() {
  const [campaigns, setCampaigns] = useState<Campaign[]>([]);
  const [form, setForm] = useState(emptyForm);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [discovering, setDiscovering] = useState<string | null>(null);

  const load = useCallback(async () => {
    const res = await api.get<{ ok: boolean; campaigns: Campaign[] }>("/api/campaigns");
    setCampaigns(res.campaigns ?? []);
  }, []);

  useEffect(() => {
    void load().catch((err: unknown) =>
      setError(err instanceof Error ? err.message : "Failed to load campaigns"),
    );
  }, [load]);

  async function createCampaign(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.post("/api/campaigns", {
        name: form.name,
        description: form.description,
        industry: form.industry,
        geography: {
          country: form.country,
          states: splitList(form.states),
          cities: splitList(form.cities),
        },
        filters: {
          max_results: form.max_results,
          target_decision_makers: [],
          target_services: [],
        },
      });
      setForm(emptyForm);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Create failed");
    } finally {
      setBusy(false);
    }
  }

  async function discover(campaignId: string) {
    setDiscovering(campaignId);
    setError(null);
    try {
      await api.post<{ ok: boolean; job: Job }>(`/api/campaigns/${campaignId}/discover`, {});
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Discover failed");
    } finally {
      setDiscovering(null);
    }
  }

  return (
    <div className="space-y-8">
      <PageHeader
        title="Campaigns"
        subtitle="Create a geo/industry search, then run discovery."
      />

      <form
        onSubmit={(e) => void createCampaign(e)}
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
          <Input
            id="campaign-country"
            value={form.country}
            onChange={(e) => setForm({ ...form, country: e.target.value })}
            required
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
          <Label htmlFor="campaign-states">States (comma-separated)</Label>
          <Input
            id="campaign-states"
            value={form.states}
            onChange={(e) => setForm({ ...form, states: e.target.value })}
            placeholder="TX, OK"
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="campaign-cities">Cities (comma-separated)</Label>
          <Input
            id="campaign-cities"
            value={form.cities}
            onChange={(e) => setForm({ ...form, cities: e.target.value })}
            placeholder="Austin, Dallas"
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
          <Button type="submit" variant="accent" disabled={busy}>
            {busy ? "Creating…" : "Create campaign"}
          </Button>
        </div>
        {error ? <p className="text-sm text-danger md:col-span-2">{error}</p> : null}
      </form>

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
            {campaigns.length === 0 ? (
              <TableRow>
                <TableCell colSpan={5} className="py-8 text-center text-ink/50">
                  No campaigns yet.
                </TableCell>
              </TableRow>
            ) : (
              campaigns.map((campaign) => {
                const geo = campaign.geography || {};
                const cities = geo.cities ?? [];
                const states = geo.states ?? [];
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
                      {cities.join(", ") || states.join(", ") || "—"} · {geo.country || "—"}
                    </TableCell>
                    <TableCell>
                      <Badge variant="outline">{campaign.status}</Badge>
                    </TableCell>
                    <TableCell>
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        disabled={discovering === campaign.id}
                        onClick={() => void discover(campaign.id)}
                      >
                        {discovering === campaign.id ? "Starting…" : "Discover"}
                      </Button>
                    </TableCell>
                  </TableRow>
                );
              })
            )}
          </TableBody>
        </Table>
      </div>
    </div>
  );
}
