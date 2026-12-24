import { expect, test } from "./test";
import { expectNamedRoles } from "./helpers/a11y";
import {
  expectNoHorizontalScroll,
  expectPageChrome,
  watchConsole,
} from "./helpers/page";
import { openSignedIn } from "./helpers/session";
import { businesses } from "./fixtures/businesses";
import { portlandBakeries } from "./fixtures/campaigns";
import { adminUser, demoUser, operatorUser } from "./fixtures/users";

const PAGES: { path: string; heading: string; admin?: boolean }[] = [
  { path: "/", heading: "Start of the day" },
  { path: "/knowledge/profiles", heading: "Company profiles" },
  { path: "/knowledge/documents", heading: "Documents" },
  { path: "/knowledge/search", heading: "Search" },
  { path: "/knowledge/icps", heading: "Target customers" },
  { path: "/leads/campaigns", heading: "Campaigns" },
  { path: `/leads/campaigns/${portlandBakeries.id}`, heading: portlandBakeries.name },
  { path: "/leads/businesses", heading: "Businesses" },
  { path: `/leads/businesses/${businesses.strong.id}`, heading: businesses.strong.name },
  { path: "/voice/dial", heading: "Dial" },
  { path: "/voice/queue", heading: "Call queue" },
  { path: "/voice/calls", heading: "Call log" },
  { path: "/voice/bookings", heading: "Bookings" },
  { path: "/insights/funnel", heading: "Funnel" },
  { path: "/insights/segments", heading: "Segments" },
  { path: "/insights/digest", heading: "Weekly digest" },
  { path: "/settings", heading: "Call settings" },
  { path: "/settings/users", heading: "Users", admin: true },
];

test.describe("every page", () => {
  test("sign-in page has one heading, named controls, and no console errors", async ({ page }) => {
    const errors = watchConsole(page);
    await page.goto("/login");
    await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
    await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
    await expectNamedRoles(page);
    await expectNoHorizontalScroll(page);
    expect(errors, errors.join("\n")).toEqual([]);
  });

  for (const entry of PAGES) {
    test(`${entry.path} holds together`, async ({ page, api }) => {
      const errors = watchConsole(page);
      if (entry.path.startsWith("/leads/businesses/")) api.loadLead("strong");
      await openSignedIn(page, api, entry.path, entry.admin ? adminUser : operatorUser);
      await expect(page.getByRole("heading", { level: 1, name: entry.heading })).toBeVisible();
      await expectPageChrome(page, errors);
    });
  }

  test("demo user sees no control the API would refuse", async ({ page, api }) => {
    api.loadLead("strong");

    await openSignedIn(page, api, "/settings", demoUser);
    await expect(page.getByRole("button", { name: "Save for next call" })).toBeDisabled();

    await page.goto("/knowledge/profiles");
    await page.getByRole("tab", { name: "Add a profile" }).click();
    await expect(page.getByRole("button", { name: "Create profile" })).toHaveCount(0);

    await page.goto("/knowledge/documents");
    await expect(page.getByRole("button", { name: "Upload" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Edit" })).toHaveCount(0);

    await page.goto("/knowledge/icps");
    await page.getByRole("tab", { name: "Create" }).click();
    await expect(page.getByRole("button", { name: "Create" })).toHaveCount(0);
    await page.getByRole("tab", { name: "Saved" }).click();
    await expect(page.getByRole("button", { name: "Approve" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Find leads" })).toHaveCount(0);

    await page.goto("/voice/dial");
    await expect(page.getByRole("button", { name: "Call now" })).toBeDisabled();

    await page.goto("/voice/queue");
    await expect(page.getByRole("button", { name: "Dial now" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "More actions" })).toHaveCount(0);

    await page.goto(`/leads/businesses/${businesses.strong.id}`);
    await expect(page.getByRole("button", { name: "Update lead" })).toHaveCount(0);

    await page.goto("/settings/users");
    await expect(page.getByRole("button", { name: "Create user" })).toHaveCount(0);
    await expect(page.getByText("Forbidden. Only admins can manage users.")).toBeVisible();
  });
});
