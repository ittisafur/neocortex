import { expect, test } from "./test";
import { openSignedIn } from "./helpers/session";
import { portlandBakeries } from "./fixtures/campaigns";
import { NEEDS_LOOK_NAME, STRONG_LEAD_NAME } from "./fixtures/catalog";
import type { Page } from "@playwright/test";

const CREATE_BODY = {
  name: "Salem florists",
  description: "Shops that still take orders by phone.",
  industries: ["Florist"],
  geography: { country: "US", states: [], cities: [], city_states: {} },
  filters: {
    max_results: 12,
    target_decision_makers: [],
    target_services: [],
  },
};

async function openNichePicker(page: Page, label = "Industries or niches") {
  const combo = page.getByRole("combobox", { name: label });
  if ((await combo.getAttribute("aria-expanded")) !== "true") await combo.click();
  return page.getByPlaceholder("Search, or type your own…");
}

async function pickNiche(page: Page, name: string, label = "Industries or niches") {
  const search = await openNichePicker(page, label);
  await search.fill(name);
  await page.getByRole("option", { name: new RegExp(`^${name}\\b`) }).click();
}

test.describe("campaigns", () => {
  test("creates a campaign with the exact body", async ({ page, api }) => {
    await openSignedIn(page, api, "/leads/campaigns");
    await expect(page.getByRole("heading", { name: "Campaigns" })).toBeVisible();

    await page.getByLabel("Name").fill(CREATE_BODY.name);
    await pickNiche(page, "Florist");
    await page.keyboard.press("Escape");
    await page.getByLabel("How many to find").fill(String(CREATE_BODY.filters.max_results));
    await page.getByLabel("Description").fill(CREATE_BODY.description);
    await page.getByRole("button", { name: "Create campaign" }).click();

    await expect(page.getByRole("link", { name: CREATE_BODY.name })).toBeVisible();
    expect(api.campaignCreates).toHaveLength(1);
    expect(api.campaignCreates[0]).toEqual(CREATE_BODY);
    expect(api.campaignCreates[0]).not.toHaveProperty("industry");
  });

  test("picks niches, types a custom one, and keeps the five-niche limit", async ({
    page,
    api,
  }) => {
    await openSignedIn(page, api, "/leads/campaigns");
    await page.getByLabel("Name").fill("Salem shops");

    const search = await openNichePicker(page);
    await search.fill("dent");
    await search.press("Enter");
    await expect(page.getByRole("button", { name: "Remove Dentist" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Remove dent", exact: true })).toHaveCount(0);

    await pickNiche(page, "Med spa");
    await search.fill("Night bakery");
    await page.getByRole("option", { name: /Add/ }).click();
    await expect(page.getByRole("button", { name: "Remove Night bakery" })).toBeVisible();

    await search.fill("night bakery");
    await expect(page.getByRole("option", { name: /Add/ })).toBeVisible();
    await page.getByRole("option", { name: /Add/ }).click();
    await expect(page.getByRole("button", { name: /Remove Night bakery/i })).toHaveCount(1);

    await pickNiche(page, "Florist");
    await pickNiche(page, "Bakery");
    await expect(page.getByText("5 selected of 5")).toBeVisible();
    await search.fill("Cafe");
    await expect(page.getByRole("option", { name: /^Cafe\b/ })).toBeDisabled();

    await page.getByLabel("How many to find").fill("20");
    await page.getByRole("button", { name: "Create campaign" }).click();
    await expect.poll(() => api.campaignCreates).toHaveLength(1);
    expect(api.campaignCreates[0]?.industries).toEqual([
      "Dentist",
      "Med spa",
      "Night bakery",
      "Florist",
      "Bakery",
    ]);
  });

  test("asks for a niche before creating a campaign", async ({ page, api }) => {
    await openSignedIn(page, api, "/leads/campaigns");
    await page.getByLabel("Name").fill("No niche yet");
    await page.getByRole("button", { name: "Create campaign" }).click();

    await expect(page.getByRole("alert")).toHaveText("Pick at least one industry or niche.");
    await expect(page.getByRole("combobox", { name: "Industries or niches" })).toBeFocused();
    expect(api.campaignCreates).toHaveLength(0);
  });

  test("shows how many searches more than one niche needs", async ({ page, api }) => {
    await openSignedIn(page, api, "/leads/campaigns");
    await pickNiche(page, "Dentist");
    await pickNiche(page, "Med spa");
    await pickNiche(page, "Florist");
    await page.keyboard.press("Escape");

    await page.getByRole("combobox", { name: "Cities" }).click();
    await page.getByPlaceholder("Search, or type a town to add it…").fill("Portland");
    await page.getByRole("option", { name: /^Portland\b/ }).first().click();
    await page.getByPlaceholder("Search, or type a town to add it…").fill("Salem");
    await page.getByRole("option", { name: /^Salem\b/ }).first().click();
    await page.keyboard.press("Escape");

    await expect(
      page.getByText("Uses at least 6 Google searches (3 niches in 2 cities)."),
    ).toBeVisible();
  });

  test("state and city pickers still add places to the campaign", async ({ page, api }) => {
    await openSignedIn(page, api, "/leads/campaigns");
    await page.getByLabel("Name").fill("Oregon dentists");
    await pickNiche(page, "Dentist");
    await page.keyboard.press("Escape");

    await page.getByRole("combobox", { name: "States / regions" }).click();
    await page.getByPlaceholder("Search states…").fill("Oregon");
    await page.getByRole("option", { name: "Oregon" }).click();
    await page.keyboard.press("Escape");

    await page.getByRole("combobox", { name: "Cities" }).click();
    await page.getByPlaceholder("Search, or type a town to add it…").fill("Portland");
    await page.getByRole("option", { name: /^Portland\b/ }).first().click();
    await page.keyboard.press("Escape");

    await page.getByRole("button", { name: "Create campaign" }).click();
    await expect.poll(() => api.campaignCreates).toHaveLength(1);
    expect(api.campaignCreates[0]).toMatchObject({
      industries: ["Dentist"],
      geography: {
        country: "US",
        states: ["Oregon"],
        cities: ["Portland"],
        city_states: { Portland: "Oregon" },
      },
    });
  });

  test("finds leads and shows progress", async ({ page, api }) => {
    await openSignedIn(page, api, `/leads/campaigns/${portlandBakeries.id}`);
    await expect(page.getByRole("heading", { name: portlandBakeries.name })).toBeVisible();

    await page.getByRole("button", { name: "Find leads" }).click();
    await expect(page.getByRole("tab", { name: "Progress" })).toHaveAttribute("aria-selected", "true");
    await expect(page.getByRole("status")).toContainText("Finding businesses");

    api.releaseJobs("completed");
    await expect(page.getByText("The search for businesses finished.")).toBeVisible();
    await expect(page.getByRole("button", { name: "Find leads" })).toBeEnabled();
  });

  test("detail tabs show leads, progress, and settings", async ({ page, api }) => {
    await openSignedIn(page, api, `/leads/campaigns/${portlandBakeries.id}`);
    await expect(page.getByRole("heading", { name: portlandBakeries.name })).toBeVisible();

    await expect(page.getByRole("tab", { name: "Leads" })).toHaveAttribute("aria-selected", "true");
    await expect(page.getByRole("link", { name: STRONG_LEAD_NAME })).toBeVisible();

    await page.getByRole("tab", { name: "Progress" }).click();
    await expect(page.getByRole("heading", { name: "Qualified leads" })).toBeVisible();
    await expect(page.getByText("Found", { exact: true })).toBeVisible();

    await page.getByRole("tab", { name: "Settings" }).click();
    await expect(page.getByRole("heading", { name: "Campaign settings" })).toBeVisible();
    await expect(page.getByText(portlandBakeries.industry).first()).toBeVisible();
    await expect(page.getByText("Portland", { exact: true })).toBeVisible();
  });

  test("leads needing a look can be shown on their own", async ({ page, api }) => {
    await openSignedIn(page, api, `/leads/campaigns/${portlandBakeries.id}`);
    await expect(page.getByText(/needs a manual look/)).toBeVisible();
    await expect(page.getByRole("link", { name: STRONG_LEAD_NAME })).toBeVisible();
    await expect(page.getByRole("link", { name: NEEDS_LOOK_NAME })).toBeVisible();

    await page.getByRole("button", { name: "Show only those leads" }).click();
    await expect(page.getByRole("link", { name: NEEDS_LOOK_NAME })).toBeVisible();
    await expect(page.getByRole("link", { name: STRONG_LEAD_NAME })).toHaveCount(0);
    await expect(page.getByText("Needs a look").filter({ visible: true })).toBeVisible();
  });
});
