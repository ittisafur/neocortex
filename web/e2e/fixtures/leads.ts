import type { LeadBrief } from "../../src/features/leads/brief/types";
import type { Business } from "../../src/lib/types";
import type {
  ContactDto,
  DossierDto,
  EnrichmentDto,
  LeadScoreDto,
  ResearchDto,
  SourceDto,
} from "../../src/features/leads/types";
import {
  businesses,
  contactsFor,
  dossierFor,
  enrichmentFor,
  researchFor,
  scoreFor,
  sourceFor,
  type LeadScenarioId,
} from "./businesses";
import { briefFor } from "./briefs";

export type LeadRecord = {
  scenario: LeadScenarioId;
  business: Business;
  sources: SourceDto[];
  research: ResearchDto | null;
  score: LeadScoreDto | null;
  contacts: ContactDto[];
  enrichment: EnrichmentDto | null;
  dossier: DossierDto | null;
  brief: LeadBrief | null;
};

export function leadRecord(scenario: LeadScenarioId): LeadRecord {
  const business = businesses[scenario];
  if (scenario === "never") {
    return {
      scenario,
      business,
      sources: [sourceFor(business.id)],
      research: null,
      score: null,
      contacts: [],
      enrichment: null,
      dossier: null,
      brief: null,
    };
  }

  return {
    scenario,
    business,
    sources: [sourceFor(business.id)],
    research: researchFor(business, scenario === "failed" ? "failed" : "completed"),
    score: scoreFor(business),
    contacts: contactsFor(business),
    enrichment: enrichmentFor(business),
    dossier: dossierFor(business),
    brief: briefFor(scenario),
  };
}

export const scenarioByBusinessId: Record<string, LeadScenarioId> = Object.fromEntries(
  (Object.keys(businesses) as LeadScenarioId[]).map((id) => [businesses[id].id, id]),
) as Record<string, LeadScenarioId>;
