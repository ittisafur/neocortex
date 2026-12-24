import type { Page } from "@playwright/test";
import { expect, test } from "./test";
import { openLead, openTab } from "./helpers/lead";
import { openSignedIn } from "./helpers/session";
import { businesses } from "./fixtures/businesses";
import { agencyProfile } from "./fixtures/profiles";

async function goToLead(page: Page, id: string) {
  await page.evaluate((path) => {
    window.history.pushState({}, "", path);
    window.dispatchEvent(new PopStateEvent("popstate"));
  }, `/leads/businesses/${id}`);
}

test.describe("lead review fixes", () => {
  test("opening another lead drops the previous job, failure, and queued call", async ({
    page,
    api,
  }) => {
    api.loadLead("possible");
    await openLead(page, api, "strong");
    await page.getByRole("button", { name: "Update lead" }).click();
    await expect(page.getByRole("button", { name: "Working…" })).toBeVisible();
    await expect(page.getByRole("status")).toContainText("Reading the website");

    await goToLead(page, businesses.possible.id);
    await expect(
      page.getByRole("heading", { level: 1, name: businesses.possible.name }),
    ).toBeVisible();
    await expect(page.getByRole("button", { name: "Update lead" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Working…" })).toHaveCount(0);
    await expect(page.getByText("Reading the website")).toHaveCount(0);

    api.releaseJobs("failed", "The website timed out.");
    await expect(page.getByRole("heading", { level: 1, name: businesses.possible.name })).toBeVisible();
    await expect(page.getByText("The website timed out.")).toHaveCount(0);
    await expect(page.getByText("This took too long and stopped.")).toHaveCount(0);

    await openLead(page, api, "strong");
    await openTab(page, "Contacts");
    await page.getByRole("combobox", { name: "Profile for the call" }).click();
    await page.getByRole("option", { name: agencyProfile.name }).click();
    await page.getByRole("button", { name: "Call with Jake" }).click();
    await expect(page.getByText("Queued for a call.")).toBeVisible();

    api.loadLead("possible");
    await goToLead(page, businesses.possible.id);
    await expect(
      page.getByRole("heading", { level: 1, name: businesses.possible.name }),
    ).toBeVisible();
    await openTab(page, "Contacts");
    await expect(page.getByText("Queued for a call.")).toHaveCount(0);
  });

  test("a second Update lead click before the first request settles does nothing", async ({
    page,
    api,
  }) => {
    const posts: string[] = [];
    page.on("request", (req) => {
      if (req.method() === "POST" && req.url().includes("/research")) posts.push(req.url());
    });
    await openLead(page, api, "strong");
    const update = page.getByRole("button", { name: "Update lead" });
    await update.evaluate((button: HTMLButtonElement) => {
      button.click();
      button.click();
    });
    await expect(page.getByRole("status")).toContainText("Reading the website");
    expect(posts).toHaveLength(1);
  });

  test("a finished job keeps its result, and a failure stays in plain words", async ({
    page,
    api,
  }) => {
    await openLead(page, api, "strong");
    await page.getByRole("button", { name: "Update lead" }).click();
    await expect(page.getByRole("status")).toContainText("Reading the website");
    await openTab(page, "Details");
    api.releaseJobs("completed");
    await expect(page.getByRole("status")).toContainText("The website was read.");
    await expect(page.getByRole("button", { name: "Update lead" })).toBeEnabled();

    api.holdJobs = true;
    api.updateShouldFail = true;
    await page.getByRole("button", { name: "Update lead" }).click();
    await expect(page.getByRole("status")).toContainText("Reading the website");
    api.releaseJobs("failed", "The website timed out.");
    const alert = page.getByRole("alert");
    await expect(alert).toContainText("The website could not be read.");
    await expect(alert).toContainText("This took too long and stopped.");
    await expect(page.getByRole("button", { name: "Show the original message" })).toBeVisible();
    await page.getByRole("button", { name: "Show the original message" }).click();
    await expect(page.getByText("The website timed out.", { exact: true }).last()).toBeVisible();
    await page.getByRole("button", { name: "Dismiss" }).click();
    await expect(page.getByRole("alert")).toHaveCount(0);
  });

  test("old service keys and empty cost stay readable", async ({ page, api }) => {
    const record = api.loadLead("strong");
    if (!record.brief) throw new Error("strong lead needs a brief");
    record.brief.angles[0].service_key = "gbp";
    record.brief.angles[0].cost = "";
    if (record.brief.angles[1]) record.brief.angles[1].cost = "";
    record.brief.services = [
      {
        key: "gbp",
        label: "",
        reason: "The listing is thin.",
        evidence: ["site.hours"],
        confidence: 0.7,
        offered: true,
        profile_service: "",
      },
    ];
    if (record.brief.analysis) record.brief.analysis.first_job = undefined;
    await openSignedIn(page, api, `/leads/businesses/${record.business.id}`);
    await expect(page.getByRole("heading", { level: 1, name: businesses.strong.name })).toBeVisible();

    await openTab(page, "Angles");
    await expect(page.getByText("Google profile")).toBeVisible();
    await expect(page.getByText("gbp", { exact: true })).toHaveCount(0);
    await expect(page.getByText("What it may cost them")).toHaveCount(0);
    await expect(page.getByText("Nothing written yet.")).toHaveCount(0);

    await openTab(page, "Services");
    await expect(page.getByRole("heading", { name: "Google profile" })).toBeVisible();
    await expect(page.getByText("gbp", { exact: true })).toHaveCount(0);
  });

  test("a stored 0-1 score is shown as a percentage", async ({ page, api }) => {
    const record = api.loadLead("strong");
    if (!record.score) throw new Error("strong lead needs a score");
    record.score.overall_score = 0.75;
    record.score.fit_score = 0.8;
    await openSignedIn(page, api, `/leads/businesses/${record.business.id}?tab=details`);
    await expect(page.getByRole("heading", { level: 1, name: businesses.strong.name })).toBeVisible();
    await expect(page.getByText("75")).toBeVisible();
    await expect(page.getByText("out of 100")).toBeVisible();
    await expect(page.getByText("1 out of 100")).toHaveCount(0);
    await expect(page.getByText("How well they match: 80")).toBeVisible();
  });

  test("website, maps, and LinkedIn links only keep http(s)", async ({ page, api }) => {
    const record = api.loadLead("strong");
    record.business.website_url = "javascript:alert(1)";
    record.business.google_maps_uri = "javascript:alert(1)";
    record.contacts[0].linkedin_url = "javascript:alert(1)";
    await openSignedIn(page, api, `/leads/businesses/${record.business.id}`);
    await expect(page.getByRole("heading", { level: 1, name: businesses.strong.name })).toBeVisible();
    await expect(page.getByRole("link", { name: "Website" })).toHaveCount(0);
    await expect(page.getByRole("link", { name: "Google Maps" })).toHaveCount(0);
    await expect(page.locator('a[href^="javascript:"]')).toHaveCount(0);
    await expect(page.locator('a[href*="javascript:"]')).toHaveCount(0);

    await openTab(page, "Contacts");
    await expect(page.getByRole("link", { name: /LinkedIn/ })).toHaveCount(0);

    const bare = api.loadLead("possible");
    bare.business.website_url = "maplestreetcycles.example.test";
    await openSignedIn(page, api, `/leads/businesses/${bare.business.id}`);
    await expect(page.getByRole("link", { name: "Website" })).toHaveAttribute(
      "href",
      "https://maplestreetcycles.example.test/",
    );
  });

  test("empty states say Update lead, and Details uses friendly model names", async ({
    page,
    api,
  }) => {
    await openLead(page, api, "never");
    await openTab(page, "Services");
    await expect(page.getByRole("button", { name: "Update lead" }).first()).toBeVisible();
    await expect(page.getByRole("button", { name: "Analyze this lead" })).toHaveCount(0);

    await openTab(page, "Pitch");
    await expect(page.getByRole("button", { name: "Update lead" }).first()).toBeVisible();

    await openTab(page, "Business analysis");
    await expect(page.getByRole("button", { name: "Update lead" }).first()).toBeVisible();
    await expect(page.getByRole("button", { name: "Run the analysis" })).toHaveCount(0);

    const record = api.loadLead("strong");
    if (!record.brief) throw new Error("strong lead needs a brief");
    record.brief.models = {
      brief: "deepseek/deepseek-v4.1-flash",
      check: "anthropic/claude-haiku-5.5",
    };
    await openSignedIn(page, api, `/leads/businesses/${record.business.id}?tab=details`);
    await expect(page.getByText("DeepSeek V4.1 Flash")).toBeVisible();
    await expect(page.getByText("Claude Haiku 5.5")).toBeVisible();
    await expect(page.getByText("deepseek/deepseek-v4.1-flash")).toHaveCount(0);
  });
});
