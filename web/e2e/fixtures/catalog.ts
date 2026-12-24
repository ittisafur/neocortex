import type { Business } from "../../src/lib/types";
import { businesses } from "./businesses";
import { eugeneCycles, portlandBakeries } from "./campaigns";

export type CatalogBusiness = Business & { campaign_id: string };

function withCampaign(
  business: Business,
  campaignId: string,
  extras: Partial<CatalogBusiness> = {},
): CatalogBusiness {
  return { ...business, campaign_id: campaignId, ...extras };
}

function filler(index: number): CatalogBusiness {
  const n = String(index).padStart(2, "0");
  return {
    ...businesses.possible,
    id: `biz_filler_${n}`,
    name: `Filler Shop ${n}`,
    legal_name: `Filler Shop ${n} LLC`,
    domain: `filler${n}.example.test`,
    website_url: `https://filler${n}.example.test`,
    industry: "Retail",
    city: "Salem",
    phone: `+1 503 555 02${n}`,
    verdict: "possible",
    verdict_score: 55,
    headline: "A filler shop used to test paging.",
    campaign_id: portlandBakeries.id,
    services: [{ key: "seo", label: "SEO", reason: "Thin website.", offered: true }],
  };
}

export const catalogBusinesses: CatalogBusiness[] = [
  withCampaign(businesses.strong, portlandBakeries.id, {
    services: [
      { key: "website", label: "Website", reason: "The current site cannot take an order.", offered: true },
      { key: "booking", label: "Online booking", reason: "Customers still have to call.", offered: true },
    ],
  }),
  withCampaign(businesses.possible, eugeneCycles.id, {
    services: [{ key: "booking", label: "Online booking", reason: "Repair slots are booked by phone.", offered: true }],
  }),
  withCampaign(businesses.skip, portlandBakeries.id),
  withCampaign(businesses.never, portlandBakeries.id),
  withCampaign(businesses.stale, portlandBakeries.id, {
    services: [{ key: "website", label: "Website", reason: "Last year's prices are still listed.", offered: true }],
  }),
  withCampaign(businesses.failed, portlandBakeries.id, { research_status: "failed" }),
  withCampaign(businesses.unchecked, portlandBakeries.id, {
    services: [{ key: "booking", label: "Online booking", reason: "Appointments still come in by phone.", offered: true }],
  }),
  withCampaign(businesses.writePitch, portlandBakeries.id, {
    services: [{ key: "booking", label: "Online booking", reason: "Class bookings still go to voicemail.", offered: true }],
  }),
  ...Array.from({ length: 50 }, (_, i) => filler(i + 1)),
];

export const NEEDS_LOOK_NAME = businesses.failed.name;
export const STRONG_LEAD_NAME = businesses.strong.name;
export const POSSIBLE_LEAD_NAME = businesses.possible.name;
