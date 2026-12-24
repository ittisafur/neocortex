import type { Icp, KnowledgeDocument } from "../../src/lib/types";
import { agencyProfile, studioProfile } from "./profiles";

export type IcpRow = Icp & {
  icp?: {
    target_industries?: string[];
    geographies?: { country?: string; state?: string; city?: string }[];
    discovery_hints?: { industries?: string[] };
  };
};

export const studioIcp: IcpRow = {
  id: "icp_studio_bakers",
  profile_id: studioProfile.id,
  version: 1,
  status: "draft",
  title: "Portland bakery owners",
  prompt: "Independent bakeries that still take custom cake orders by phone.",
  icp_json: {},
  approved_at: "",
  created_at: "2026-12-01T00:00:00Z",
  updated_at: "2026-12-01T00:00:00Z",
  icp: {
    target_industries: ["Bakery"],
    geographies: [{ city: "Portland", state: "Oregon", country: "US" }],
  },
};

export const agencyIcp: IcpRow = {
  id: "icp_agency_cycles",
  profile_id: agencyProfile.id,
  version: 2,
  status: "approved",
  title: "Eugene bike shops",
  prompt: "Repair shops that still book service by phone.",
  icp_json: {},
  approved_at: "2026-12-10T00:00:00Z",
  created_at: "2026-12-02T00:00:00Z",
  updated_at: "2026-12-10T00:00:00Z",
  icp: {
    target_industries: ["Bicycle shop", "Bike repair"],
    geographies: [{ city: "Eugene", state: "Oregon", country: "US" }],
    discovery_hints: { industries: ["Bicycle shop"] },
  },
};

export const icps: IcpRow[] = [studioIcp, agencyIcp];

export const studioDocument: KnowledgeDocument = {
  id: "doc_studio_hours",
  profile_id: studioProfile.id,
  filename: "studio-hours.txt",
  r2_key: "profiles/profile_studio/studio-hours.txt",
  content_type: "text/plain",
  byte_size: 84,
  status: "indexed",
  version: 1,
  active: 1,
  error: "",
  uploaded_at: "2026-12-05T10:00:00Z",
  processed_at: "2026-12-05T10:01:00Z",
};

export const SEARCH_QUESTION = "What are our service areas?";
export const SEARCH_SNIPPET = "Rivera Studio builds sites for shops in Portland and Eugene.";
export const SEARCH_FILENAME = "studio-hours.txt";
