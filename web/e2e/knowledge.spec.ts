import { expect, test } from "./test";
import { openSignedIn } from "./helpers/session";
import { chooseOption } from "./helpers/page";
import { agencyProfile, studioProfile } from "./fixtures/profiles";
import { agencyIcp, SEARCH_QUESTION, SEARCH_SNIPPET, studioIcp } from "./fixtures/knowledge";

test.describe("profiles, target customers, documents, and search", () => {
  test("adds a profile and switches tabs", async ({ page, api }) => {
    await openSignedIn(page, api, "/knowledge/profiles");
    await expect(page.getByRole("heading", { name: "Company profiles" })).toBeVisible();
    await expect(page.getByRole("tab", { name: "Your profiles" })).toHaveAttribute("aria-selected", "true");
    await expect(page.getByRole("cell", { name: studioProfile.name })).toBeVisible();

    await page.getByRole("tab", { name: "Add a profile" }).click();
    await page.getByLabel("Name").fill("Cedar Desk");
    await page.getByLabel("Website").fill("https://cedardesk.example.test");
    await page.getByLabel("Description").fill("A second studio for local shops.");
    await page.getByRole("button", { name: "Create profile" }).click();

    await expect(page.getByRole("tab", { name: "Your profiles" })).toHaveAttribute("aria-selected", "true");
    await expect(page.getByRole("cell", { name: "Cedar Desk" })).toBeVisible();
    expect(api.requestsTo("POST", "/api/profiles")[0]?.body).toEqual({
      name: "Cedar Desk",
      kind: "freelancer",
      description: "A second studio for local shops.",
      website_url: "https://cedardesk.example.test",
    });
  });

  test("adds a target customer, uses the tabs, and filters by profile", async ({ page, api }) => {
    await openSignedIn(page, api, "/knowledge/icps");
    await expect(page.getByRole("heading", { name: "Target customers" })).toBeVisible();
    await expect(page.getByRole("tab", { name: "Saved" })).toHaveAttribute("aria-selected", "true");
    await expect(page.getByRole("heading", { name: studioIcp.title })).toBeVisible();
    await expect(page.getByRole("heading", { name: agencyIcp.title })).toBeVisible();

    await chooseOption(page, "Profile", agencyProfile.name);
    await expect.poll(() => api.lastRequest("GET", "/api/icps")?.search ?? "").toContain(
      `profile_id=${agencyProfile.id}`,
    );
    await expect(page.getByRole("heading", { name: agencyIcp.title })).toBeVisible();
    await expect(page.getByRole("heading", { name: studioIcp.title })).toHaveCount(0);

    await page.getByRole("tab", { name: "Create" }).click();
    await chooseOption(page, "Profile", studioProfile.name);
    await page.getByLabel("Title (optional)").fill("Salem florists");
    await page.getByLabel("Who you want to reach").fill("Independent florists that still take orders by phone.");
    await page.getByRole("button", { name: "Create" }).click();

    await expect(page.getByRole("tab", { name: "Saved" })).toHaveAttribute("aria-selected", "true");
    await expect(page.getByRole("heading", { name: "Salem florists" })).toBeVisible();
  });

  test("finds leads from a target customer with the niche picker", async ({ page, api }) => {
    await openSignedIn(page, api, "/knowledge/icps");
    await expect(page.getByRole("heading", { name: agencyIcp.title })).toBeVisible();

    const picker = page.getByRole("combobox", { name: "Industries or niches" });
    await expect(picker).toBeVisible();
    await expect(page.getByRole("button", { name: "Remove Bicycle shop" })).toBeVisible();

    await picker.click();
    const search = page.getByPlaceholder("Search, or type your own…");
    await search.fill("Bike repair");
    await page.getByRole("option", { name: /Bike repair/ }).click();
    await page.keyboard.press("Escape");

    await page.getByRole("button", { name: "Find leads" }).click();
    await expect(page).toHaveURL(/\/leads\/campaigns\//);
    expect(api.requestsTo("POST", "/api/campaigns/from-icp")[0]?.body).toEqual({
      icp_id: agencyIcp.id,
      industries: ["Bicycle shop", "Bike repair"],
    });
  });

  test("uploads a text file", async ({ page, api }) => {
    await openSignedIn(page, api, "/knowledge/documents");
    await expect(page.getByRole("heading", { name: "Documents" })).toBeVisible();
    await expect(page.getByRole("combobox", { name: "Profile" })).toBeVisible();

    await page.getByLabel("File (PDF or text)").setInputFiles({
      name: "service-areas.txt",
      mimeType: "text/plain",
      buffer: Buffer.from("Rivera Studio serves Portland and Eugene."),
    });
    await page.getByRole("button", { name: "Upload" }).click();
    await expect(page.getByText("Indexing your file…")).toBeVisible();

    api.releaseJobs("completed");
    await expect(page.getByText("File indexed.")).toBeVisible();
    await expect(page.getByRole("cell", { name: "service-areas.txt" })).toBeVisible();

    const upload = api.requestsTo("POST", `/api/profiles/${studioProfile.id}/documents`)[0];
    expect(upload?.body).toMatchObject({
      filename: "service-areas.txt",
      content_type: "text/plain",
    });
    expect(String((upload?.body as { content_base64?: string }).content_base64 || "")).not.toEqual("");
  });

  test("search shows a result", async ({ page, api }) => {
    await openSignedIn(page, api, "/knowledge/search");
    await expect(page.getByRole("heading", { name: "Search" })).toBeVisible();
    await expect(page.getByRole("combobox", { name: "Profile" })).toBeVisible();

    await page.getByLabel("Question").fill(SEARCH_QUESTION);
    await page.getByRole("button", { name: "Search" }).click();

    await expect(page.getByRole("heading", { name: "Passages" })).toBeVisible();
    await expect(page.getByText(SEARCH_SNIPPET).first()).toBeVisible();
    expect(api.requestsTo("POST", "/api/knowledge/search")[0]?.body).toEqual({
      profile_id: studioProfile.id,
      question: SEARCH_QUESTION,
      top_k: 5,
    });
  });
});
