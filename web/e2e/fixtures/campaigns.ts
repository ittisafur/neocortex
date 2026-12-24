import type { Campaign } from "../../src/lib/types";

function campaign(partial: Pick<Campaign, "id" | "name" | "industry"> & Partial<Campaign>): Campaign {
  const industries = partial.industries ?? (partial.industry ? [partial.industry] : []);
  return {
    description: "",
    geography: { country: "US", states: ["Oregon"], cities: ["Portland"], city_states: { Portland: "Oregon" } },
    filters: { maxResults: 20 },
    status: "draft",
    atlas_icp_id: "",
    atlas_icp_json: {},
    atlas_profile_id: "",
    autopilot_enabled: false,
    autopilot_target_leads: 0,
    autopilot_min_score: 0,
    created_at: "2026-11-01T00:00:00Z",
    updated_at: "2026-12-01T00:00:00Z",
    ...partial,
    industries,
    industry: industries.join(", ") || partial.industry,
  };
}

export const portlandBakeries = campaign({
  id: "camp_portland_bakeries",
  name: "Portland bakeries",
  industry: "Bakery",
  industries: ["Bakery"],
  description: "Neighborhood bakeries that still take orders by phone.",
  status: "active",
});

export const eugeneCycles = campaign({
  id: "camp_eugene_cycles",
  name: "Eugene bike shops",
  industry: "Bicycle shop",
  industries: ["Bicycle shop"],
  description: "Repair shops that still book by phone.",
  geography: { country: "US", states: ["Oregon"], cities: ["Eugene"], city_states: { Eugene: "Oregon" } },
});

export const campaigns: Campaign[] = [portlandBakeries, eugeneCycles];
