import type { Page } from "@playwright/test";
import { expect } from "../test";
import type { ApiMock } from "../fixtures/api";
import { businesses, type LeadScenarioId } from "../fixtures/businesses";
import { openSignedIn } from "./session";
import type { User } from "../../src/lib/types";
import { operatorUser } from "../fixtures/users";

export const TAB_ORDER = [
  "Qualification",
  "Angles",
  "Services",
  "Pitch",
  "Contacts",
  "Business analysis",
  "Details",
] as const;

export function tabName(label: (typeof TAB_ORDER)[number]) {
  return new RegExp(`^${label}`);
}

export async function openLead(
  page: Page,
  api: ApiMock,
  scenario: LeadScenarioId,
  user: User = operatorUser,
) {
  const record = api.loadLead(scenario);
  await openSignedIn(page, api, `/leads/businesses/${record.business.id}`, user);
  await expect(page.getByRole("heading", { level: 1, name: businesses[scenario].name })).toBeVisible();
  return record;
}

export async function openTab(page: Page, label: (typeof TAB_ORDER)[number]) {
  await page.getByRole("tab", { name: tabName(label) }).click();
  await expect(page.getByRole("tab", { name: tabName(label) })).toHaveAttribute("aria-selected", "true");
}

export async function expectTabOrder(page: Page) {
  const tabs = page.getByRole("tab");
  await expect(tabs).toHaveCount(TAB_ORDER.length);
  for (let i = 0; i < TAB_ORDER.length; i++) {
    await expect(tabs.nth(i)).toHaveAccessibleName(tabName(TAB_ORDER[i]));
  }
}
