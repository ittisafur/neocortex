import { expect, test } from "./test";
import { openSignedIn } from "./helpers/session";
import { businesses } from "./fixtures/businesses";
import { queuedCall, todayBooking } from "./fixtures/voice";
import { catalogBusinesses } from "./fixtures/catalog";

test.describe("home", () => {
  test("shows strong leads, calls waiting, and bookings today", async ({ page, api }) => {
    await openSignedIn(page, api, "/");
    await expect(page.getByRole("heading", { name: "Start of the day" })).toBeVisible();

    const strongCount = api.catalog.filter((row) => row.verdict === "strong").length;
    await expect(page.getByRole("link", { name: new RegExp(`Strong leads\\s*${strongCount}`) })).toBeVisible();
    await expect(page.getByRole("link", { name: /Calls waiting\s*2/ })).toBeVisible();
    await expect(page.getByRole("link", { name: /Bookings today\s*1/ })).toBeVisible();
    await expect(page.getByRole("link", { name: businesses.strong.name })).toBeVisible();
    await expect(page.getByText(queuedCall.lead_name).first()).toBeVisible();
    await expect(page.getByText(todayBooking().name).first()).toBeVisible();
  });

  test("next step is create a campaign when nothing is in yet", async ({ page, api }) => {
    api.clearHome();
    await openSignedIn(page, api, "/");
    await expect(page.getByRole("link", { name: "Create a campaign" })).toBeVisible();
    await page.getByRole("link", { name: "Create a campaign" }).click();
    await expect(page).toHaveURL(/\/leads\/campaigns$/);
    await expect(page.getByRole("heading", { name: "Campaigns" })).toBeVisible();
  });

  test("next step is review businesses when leads exist but none are strong", async ({
    page,
    api,
  }) => {
    api.catalog = catalogBusinesses.filter((row) => row.verdict !== "strong");
    api.callTasks = [];
    api.appointments = [];
    await openSignedIn(page, api, "/");
    await expect(page.getByRole("link", { name: "Review businesses" })).toBeVisible();
    await page.getByRole("link", { name: "Review businesses" }).click();
    await expect(page).toHaveURL(/\/leads\/businesses/);
    await expect(page.getByRole("heading", { name: "Businesses" })).toBeVisible();
  });

  test("next step is review strong leads when any are strong", async ({ page, api }) => {
    await openSignedIn(page, api, "/");
    await expect(page.getByRole("link", { name: "Review strong leads" })).toBeVisible();
    await page.getByRole("link", { name: "Review strong leads" }).click();
    await expect(page).toHaveURL(/\/leads\/businesses\?verdict=strong/);
  });

  test("next step is the call queue when calls are waiting and none are strong", async ({
    page,
    api,
  }) => {
    api.catalog = catalogBusinesses.filter((row) => row.verdict !== "strong");
    api.appointments = [];
    await openSignedIn(page, api, "/");
    await expect(page.getByRole("link", { name: "Open the call queue" }).first()).toBeVisible();
    await page.getByRole("link", { name: "Open the call queue" }).first().click();
    await expect(page).toHaveURL(/\/voice\/queue/);
    await expect(page.getByRole("heading", { name: "Call queue" })).toBeVisible();
  });

  test("summary cards and lead names go to the right place", async ({ page, api }) => {
    await openSignedIn(page, api, "/");
    await expect(page.getByRole("heading", { name: "Start of the day" })).toBeVisible();

    await page.getByRole("link", { name: /Strong leads\s*\d+/ }).click();
    await expect(page).toHaveURL(/verdict=strong/);

    await page.goto("/");
    await page.getByRole("link", { name: /Calls waiting\s*\d+/ }).click();
    await expect(page).toHaveURL(/\/voice\/queue/);

    await page.goto("/");
    await page.getByRole("link", { name: /Bookings today\s*\d+/ }).click();
    await expect(page).toHaveURL(/\/voice\/bookings/);

    await page.goto("/");
    await page.getByRole("link", { name: businesses.strong.name }).click();
    await expect(page).toHaveURL(new RegExp(`/leads/businesses/${businesses.strong.id}`));
    await expect(page.getByRole("heading", { level: 1, name: businesses.strong.name })).toBeVisible();
  });
});
