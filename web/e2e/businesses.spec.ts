import { expect, test } from "./test";
import { openSignedIn } from "./helpers/session";
import { chooseLeadFilter, chooseOption } from "./helpers/page";
import { businesses } from "./fixtures/businesses";
import { portlandBakeries } from "./fixtures/campaigns";
import { POSSIBLE_LEAD_NAME, STRONG_LEAD_NAME } from "./fixtures/catalog";

async function openBusinesses(page: Parameters<typeof openSignedIn>[0], api: Parameters<typeof openSignedIn>[1]) {
  await openSignedIn(page, api, "/leads/businesses");
  await expect(page.getByRole("heading", { name: "Businesses" })).toBeVisible();
  await expect(page.getByRole("link", { name: STRONG_LEAD_NAME })).toBeVisible();
}

test.describe("businesses", () => {
  test("search writes the URL and asks the API for that text", async ({ page, api }) => {
    await openBusinesses(page, api);
    await page.getByLabel("Search").fill("Harbor");
    await expect(page).toHaveURL(/q=Harbor/);
    await expect.poll(() => api.lastBusinessesQuery().get("q")).toBe("Harbor");
    await expect(page.getByRole("link", { name: STRONG_LEAD_NAME })).toBeVisible();
    await expect(page.getByRole("link", { name: POSSIBLE_LEAD_NAME })).toHaveCount(0);
  });

  test("verdict, service, and campaign filters reach the API", async ({ page, api }) => {
    await openBusinesses(page, api);

    await chooseLeadFilter(page, "Verdict", "Strong");
    await expect(page).toHaveURL(/verdict=strong/);
    await expect.poll(() => api.lastBusinessesQuery().get("verdict")).toBe("strong");
    await expect(page.getByRole("link", { name: STRONG_LEAD_NAME })).toBeVisible();
    await expect(page.getByRole("link", { name: POSSIBLE_LEAD_NAME })).toHaveCount(0);

    await chooseLeadFilter(page, "Verdict", "Any");
    await chooseLeadFilter(page, "Service", "Website");
    await expect(page).toHaveURL(/service=website/);
    await expect.poll(() => api.lastBusinessesQuery().get("service")).toBe("website");
    await expect(page.getByRole("link", { name: STRONG_LEAD_NAME })).toBeVisible();

    await chooseLeadFilter(page, "Service", "Any");
    await chooseLeadFilter(page, "Campaign", portlandBakeries.name);
    await expect(page).toHaveURL(new RegExp(`campaign_id=${portlandBakeries.id}`));
    await expect.poll(() => api.lastBusinessesQuery().get("campaign_id")).toBe(portlandBakeries.id);
    await expect(page.getByRole("link", { name: STRONG_LEAD_NAME })).toBeVisible();
    await expect(page.getByRole("link", { name: POSSIBLE_LEAD_NAME })).toHaveCount(0);
  });

  test("More filters write the URL and reach the API", async ({ page, api }) => {
    await openBusinesses(page, api);
    await page.getByRole("button", { name: /More filters/ }).click();
    await expect(page.getByRole("heading", { name: "More filters" })).toBeVisible();
    await chooseOption(page, "Industry", "Bakery");
    await expect(page).toHaveURL(/industry=Bakery/);
    await expect.poll(() => api.lastBusinessesQuery().get("industry")).toBe("Bakery");
    await page.keyboard.press("Escape");
    await expect(page.getByRole("link", { name: STRONG_LEAD_NAME })).toBeVisible();
    await expect(page.getByRole("link", { name: POSSIBLE_LEAD_NAME })).toHaveCount(0);
  });

  test("industry filter lists real industries and keeps a URL value", async ({ page, api }) => {
    await openBusinesses(page, api);
    expect(api.requestsTo("GET", "/api/insights/segments")).toHaveLength(0);

    await page.getByRole("button", { name: /More filters/ }).click();
    await expect(page.getByRole("heading", { name: "More filters" })).toBeVisible();
    await expect.poll(() => api.requestsTo("GET", "/api/insights/segments").length).toBeGreaterThan(0);

    await page.getByRole("combobox", { name: "Industry" }).click();
    await expect(page.getByRole("option", { name: /Bakery/ })).toBeVisible();
    await expect(page.getByRole("option", { name: /unknown/i })).toHaveCount(0);
    await page.getByRole("option", { name: "Any industry" }).click();

    await page.goto("/leads/businesses?industry=Night%20bakery");
    await expect(page.getByRole("heading", { name: "Businesses" })).toBeVisible();
    await page.getByRole("button", { name: /More filters/ }).click();
    await expect(page.getByRole("combobox", { name: "Industry" })).toContainText("Night bakery");
  });

  test("chips remove one filter and clear all removes the rest", async ({ page, api }) => {
    await openSignedIn(page, api, "/leads/businesses?q=Harbor&verdict=strong");
    await expect(page.getByRole("button", { name: /Search: Harbor/ })).toBeVisible();
    await expect(page.getByRole("button", { name: /Verdict: Strong/ })).toBeVisible();

    await page.getByRole("button", { name: /Search: Harbor/ }).click();
    await expect(page).not.toHaveURL(/q=Harbor/);
    await expect(page).toHaveURL(/verdict=strong/);
    await expect.poll(() => api.lastBusinessesQuery().get("q")).toBeNull();
    await expect.poll(() => api.lastBusinessesQuery().get("verdict")).toBe("strong");

    await page.getByRole("button", { name: "Clear filters" }).click();
    await expect(page).not.toHaveURL(/verdict=/);
    await expect(page).not.toHaveURL(/q=/);
    await expect(page.getByRole("link", { name: POSSIBLE_LEAD_NAME })).toBeVisible();
  });

  test("paging resets when a filter changes", async ({ page, api }) => {
    await openBusinesses(page, api);
    await page.getByRole("button", { name: "Next" }).click();
    await expect(page).toHaveURL(/offset=50/);
    await expect.poll(() => api.lastBusinessesQuery().get("offset")).toBe("50");

    await chooseLeadFilter(page, "Verdict", "Strong");
    await expect(page).toHaveURL(/verdict=strong/);
    await expect(page).not.toHaveURL(/offset=/);
    await expect.poll(() => api.lastBusinessesQuery().get("offset")).toBe("0");
    await expect.poll(() => api.lastBusinessesQuery().get("verdict")).toBe("strong");
  });

  test("reload keeps filters, and coming back from a lead keeps them too", async ({ page, api }) => {
    await openSignedIn(page, api, "/leads/businesses?q=Harbor&verdict=strong");
    await expect(page.getByRole("link", { name: STRONG_LEAD_NAME })).toBeVisible();

    await page.reload();
    await expect(page).toHaveURL(/q=Harbor/);
    await expect(page).toHaveURL(/verdict=strong/);
    await expect(page.getByLabel("Search")).toHaveValue("Harbor");
    await expect(page.getByRole("button", { name: /Search: Harbor/ })).toBeVisible();

    await page.getByRole("link", { name: STRONG_LEAD_NAME }).click();
    await expect(page.getByRole("heading", { level: 1, name: businesses.strong.name })).toBeVisible();
    await page.goBack();
    await expect(page).toHaveURL(/q=Harbor/);
    await expect(page).toHaveURL(/verdict=strong/);
    await expect(page.getByRole("link", { name: STRONG_LEAD_NAME })).toBeVisible();
    await expect(page.getByRole("link", { name: POSSIBLE_LEAD_NAME })).toHaveCount(0);
  });
});
