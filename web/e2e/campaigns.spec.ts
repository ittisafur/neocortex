import { expect, test } from "./test";
import { openSignedIn } from "./helpers/session";
import { portlandBakeries } from "./fixtures/campaigns";
import { NEEDS_LOOK_NAME, STRONG_LEAD_NAME } from "./fixtures/catalog";

const CREATE_BODY = {
  name: "Salem florists",
  description: "Shops that still take orders by phone.",
  industry: "Florist",
  geography: { country: "US", states: [], cities: [], city_states: {} },
  filters: {
    max_results: 12,
    target_decision_makers: [],
    target_services: [],
  },
};

test.describe("campaigns", () => {
  test("creates a campaign with the exact body", async ({ page, api }) => {
    await openSignedIn(page, api, "/leads/campaigns");
    await expect(page.getByRole("heading", { name: "Campaigns" })).toBeVisible();

    await page.getByLabel("Name").fill(CREATE_BODY.name);
    await page.getByLabel("Industry").fill(CREATE_BODY.industry);
    await page.getByLabel("How many to find").fill(String(CREATE_BODY.filters.max_results));
    await page.getByLabel("Description").fill(CREATE_BODY.description);
    await page.getByRole("button", { name: "Create campaign" }).click();

    await expect(page.getByRole("link", { name: CREATE_BODY.name })).toBeVisible();
    expect(api.campaignCreates).toHaveLength(1);
    expect(api.campaignCreates[0]).toEqual(CREATE_BODY);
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
