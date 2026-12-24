import type { Page } from "@playwright/test";
import { expect, test } from "./test";
import { openSignedIn } from "./helpers/session";
import type { ApiMock } from "./fixtures/api";
import { type LeadScenarioId } from "./fixtures/businesses";
import { portlandBakeries } from "./fixtures/campaigns";
import { adminUser, operatorUser } from "./fixtures/users";
import { digestInsight, funnelInsight, segmentsInsight } from "./fixtures/insights";

const WIDTHS = [320, 390] as const;

const LONG_NAME =
  "NorthwaterAndPineNeighborhoodBakeryWithAnUnbrokenLegalNameForPhoneLayoutChecksLLC";
const LONG_EMAIL =
  "alexandra.montgomery.whitfield.unbroken@northwater-pine-bakery-holdings.example.test";
const LONG_URL =
  "https://orders.northwater-pine-bakery-holdings-unbroken-subdomain.example.test/weekend-cakes/custom-orders";
const LONG_CITIES = [
  "SanBuenaventuraHarborDistrict",
  "RanchoSantaMargaritaHighlands",
  "TruthOrConsequencesHotSprings",
  "Llanfairpwllgwyngyllgogerychwyrndrobwllllantysiliogogogoch",
];
const LONG_PHONE = "+15035550148";
const LONG_ROOM = "call-northwater-pine-bakery-unbroken-room-name-4411";
const LONG_FILE = "northwater-pine-bakery-hours-and-weekend-cake-ordering-guide.pdf";

const LEAD_TABS = [
  "qualification",
  "angles",
  "services",
  "pitch",
  "contacts",
  "business",
  "details",
] as const;

const LEAD_SCENARIOS: LeadScenarioId[] = [
  "strong",
  "possible",
  "skip",
  "never",
  "stale",
  "failed",
  "unchecked",
  "writePitch",
];

const SETTINGS_TABS = [
  "Voice",
  "Language and place",
  "Call timing",
  "Booking value",
  "Bangla unlock",
] as const;

const CAMPAIGN_TABS = ["Leads", "Progress", "Settings"] as const;

type LayoutIssue = {
  doc: number;
  main: number;
  scrollers: string[];
  cut: string[];
  off: string[];
};

function applyLongFixtures(api: ApiMock) {
  api.profiles = api.profiles.map((profile, index) => ({
    ...profile,
    name: index === 0 ? LONG_NAME : `${LONG_NAME}${index}`,
    website_url: LONG_URL,
    description: `${LONG_NAME} builds sites for shops that still take orders by phone.`,
  }));
  api.campaigns = api.campaigns.map((campaign, index) => ({
    ...campaign,
    name: index === 0 ? LONG_NAME : `${LONG_NAME} ${index}`,
    description: `${LONG_CITIES.join(", ")} bakeries that still take orders by phone.`,
    geography: {
      ...campaign.geography,
      cities: LONG_CITIES,
      states: ["California", "NewMexico"],
    },
  }));
  api.catalog = api.catalog.map((row, index) => ({
    ...row,
    name: index === 0 ? LONG_NAME : `${LONG_NAME}${index}`,
    website_url: LONG_URL,
    domain: "orders.northwater-pine-bakery-holdings-unbroken-subdomain.example.test",
    phone: LONG_PHONE,
    city: LONG_CITIES[0],
    headline: `${LONG_NAME} still takes weekend cake orders by phone.`,
  }));
  api.users = api.users.map((user, index) => ({
    ...user,
    email: index === 0 ? LONG_EMAIL : `${index}.${LONG_EMAIL}`,
    name: `${LONG_NAME}${index}`,
  }));
  api.icps = api.icps.map((icp) => ({
    ...icp,
    title: LONG_NAME,
    prompt: `${LONG_NAME} in ${LONG_CITIES.join(", ")} that still take orders by phone.`,
    icp: {
      ...icp.icp,
      geographies: LONG_CITIES.map((city) => ({ city, state: "California", country: "US" })),
    },
  }));
  for (const [profileId, docs] of api.documents) {
    api.documents.set(
      profileId,
      docs.map((doc) => ({ ...doc, filename: LONG_FILE })),
    );
  }
  api.calls = api.calls.map((call) => ({
    ...call,
    lead_name: LONG_NAME,
    phone_number: LONG_PHONE,
    room: LONG_ROOM,
    reason: `${LONG_NAME} asked for a Saturday tasting after seeing ${LONG_URL}.`,
  }));
  api.appointments = api.appointments.map((row) => ({
    ...row,
    name: LONG_NAME,
    phone: LONG_PHONE,
    service: `${LONG_NAME} cake tasting`,
  }));
  api.callTasks = api.callTasks.map((task) => ({
    ...task,
    lead_name: LONG_NAME,
    company_name: LONG_NAME,
    phone: LONG_PHONE,
    room: LONG_ROOM,
    call_opener: `Hi, I was looking at ${LONG_NAME} and ${LONG_URL}.`,
  }));
}

async function applyLongInsights(page: Page) {
  await page.route("**/api/insights/funnel", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        ...funnelInsight,
        lifecycle: [
          ...funnelInsight.lifecycle,
          { stage: LONG_NAME, count: 2 },
        ],
      }),
    });
  });
  await page.route("**/api/insights/segments", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        ...segmentsInsight,
        byIndustry: [
          { industry: LONG_NAME, leads: 6, engaged: 2, booked: 1 },
          ...segmentsInsight.byIndustry,
        ],
        byGeo: [{ state: "California", city: LONG_CITIES[3], leads: 8, booked: 1 }],
      }),
    });
  });
  await page.route("**/api/insights/digest", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        ...digestInsight,
        atlasFeedbackHint: `${LONG_NAME} still books by phone at ${LONG_URL}.`,
        learnings: [`${LONG_NAME} cannot take weekend orders through ${LONG_URL}.`],
        angles: { angles: [{ angle: LONG_NAME, dossiers: 3, engaged: 1, booked: 1 }] },
        costs: {
          ...digestInsight.costs,
          providerUsage: [
            {
              provider: LONG_NAME,
              units: 20,
              cost_usd: 1.2,
              events: 4,
            },
          ],
        },
      }),
    });
  });
}

function applyLongLead(api: ApiMock, scenario: LeadScenarioId) {
  const record = api.loadLead(scenario);
  record.business = {
    ...record.business,
    name: LONG_NAME,
    website_url: LONG_URL,
    domain: "orders.northwater-pine-bakery-holdings-unbroken-subdomain.example.test",
    phone: LONG_PHONE,
    city: LONG_CITIES[0],
    google_maps_uri: LONG_URL,
    headline: `${LONG_NAME} still takes weekend cake orders by phone.`,
  };
  record.contacts = record.contacts.map((contact) => ({
    ...contact,
    full_name: LONG_NAME,
    email: LONG_EMAIL,
    phone: LONG_PHONE,
  }));
  if (record.brief) {
    record.brief = {
      ...record.brief,
      headline: `${LONG_NAME} still takes weekend cake orders by phone.`,
    };
  }
  api.leads.set(record.business.id, record);
  return record;
}

async function measureLayout(page: Page): Promise<LayoutIssue> {
  return page.evaluate(() => {
    const vw = innerWidth;
    const name = (e: Element) =>
      `${e.tagName.toLowerCase()}${e.id ? `#${e.id}` : ""}.${String(
        (e as HTMLElement).className?.toString?.() ?? "",
      )
        .split(" ")
        .slice(0, 5)
        .join(".")} "${(e.textContent || "").trim().slice(0, 40)}"`;
    const scrollers: string[] = [];
    const cut: string[] = [];
    const off: string[] = [];
    const inScroller = (e: Element) => {
      for (let q = e.parentElement; q && q.tagName !== "MAIN"; q = q.parentElement) {
        if (/auto|scroll|hidden|clip/.test(getComputedStyle(q).overflowX)) return true;
      }
      return false;
    };
    for (const e of document.querySelectorAll("body *")) {
      const s = getComputedStyle(e);
      const box = e.getBoundingClientRect();
      if (!box.width || !box.height || s.visibility === "hidden") continue;
      if (/auto|scroll/.test(s.overflowX) && e.scrollWidth > e.clientWidth + 1) {
        scrollers.push(`${name(e)} +${e.scrollWidth - e.clientWidth}`);
      }
      if (
        /hidden|clip/.test(s.overflowX) &&
        e.scrollWidth > e.clientWidth + 1 &&
        e.clientWidth > 8 &&
        (e.textContent || "").trim()
      ) {
        cut.push(name(e));
      }
      if (box.right > vw + 1 && !inScroller(e)) {
        off.push(`${name(e)} right=${Math.round(box.right)}`);
      }
    }
    const main = document.querySelector("main");
    return {
      doc: document.documentElement.scrollWidth - vw,
      main: main ? main.scrollWidth - main.clientWidth : 0,
      scrollers,
      cut,
      off,
    };
  });
}

async function expectPhoneLayout(page: Page, label: string) {
  await page.waitForLoadState("networkidle").catch(() => {});
  const issues = await measureLayout(page);
  expect(issues.doc, `${label} document overflow`).toBeLessThanOrEqual(1);
  expect(issues.main, `${label} main overflow`).toBeLessThanOrEqual(1);
  expect(issues.scrollers, `${label} sideways scrollers: ${issues.scrollers.join(" | ")}`).toEqual(
    [],
  );
  expect(issues.off, `${label} off-screen: ${issues.off.join(" | ")}`).toEqual([]);
  expect(issues.cut, `${label} cut-off text: ${issues.cut.join(" | ")}`).toEqual([]);
}

test.describe("phone layout", () => {
  test.beforeEach(({}, testInfo) => {
    test.skip(testInfo.project.name !== "phone", "phone project only");
  });

  for (const width of WIDTHS) {
    test(`sign-in stays on screen at ${width}px`, async ({ page }) => {
      await page.route("**/api/auth/login", async (route) => {
        await route.fulfill({
          status: 401,
          contentType: "application/json",
          body: JSON.stringify({ ok: false, error: LONG_NAME }),
        });
      });
      await page.setViewportSize({ width, height: 740 });
      await page.goto("/login");
      await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
      await page.getByLabel("Email").fill(LONG_EMAIL);
      await page.getByLabel("Password").fill("correct-horse");
      await page.getByRole("button", { name: "Sign in" }).click();
      await expect(page.getByRole("alert")).toHaveText(LONG_NAME);
      const alertOverflow = await page.getByRole("alert").evaluate((el) => el.scrollWidth - el.clientWidth);
      expect(alertOverflow, `/login @ ${width} error overflow`).toBeLessThanOrEqual(1);
      await expectPhoneLayout(page, `/login @ ${width}`);
    });

    const staticPages: { path: string; heading: string; admin?: boolean }[] = [
      { path: "/", heading: "Start of the day" },
      { path: "/knowledge/profiles", heading: "Company profiles" },
      { path: "/knowledge/documents", heading: "Documents" },
      { path: "/knowledge/search", heading: "Search" },
      { path: "/knowledge/icps", heading: "Target customers" },
      { path: "/leads/campaigns", heading: "Campaigns" },
      { path: "/leads/businesses", heading: "Businesses" },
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

    for (const entry of staticPages) {
      test(`${entry.path} stays on screen at ${width}px`, async ({ page, api }) => {
        applyLongFixtures(api);
        await applyLongInsights(page);
        await page.setViewportSize({ width, height: 740 });
        await openSignedIn(page, api, entry.path, entry.admin ? adminUser : operatorUser);
        await expect(page.getByRole("heading", { level: 1, name: entry.heading })).toBeVisible();
        if (entry.path === "/voice/dial") {
          await page.getByRole("combobox", { name: "Company profile" }).click();
          await page.getByRole("option", { name: LONG_NAME, exact: true }).click();
        }
        await expectPhoneLayout(page, `${entry.path} @ ${width}`);
      });
    }

    for (const tab of SETTINGS_TABS) {
      test(`/settings ${tab} stays on screen at ${width}px`, async ({ page, api }) => {
        applyLongFixtures(api);
        await page.setViewportSize({ width, height: 740 });
        await openSignedIn(page, api, "/settings");
        await page.getByRole("tab", { name: tab }).click();
        await expect(page.getByRole("tab", { name: tab })).toHaveAttribute("aria-selected", "true");
        await expectPhoneLayout(page, `/settings ${tab} @ ${width}`);
      });
    }

    for (const tab of CAMPAIGN_TABS) {
      test(`campaign ${tab} stays on screen at ${width}px`, async ({ page, api }) => {
        applyLongFixtures(api);
        await page.setViewportSize({ width, height: 740 });
        await openSignedIn(page, api, `/leads/campaigns/${portlandBakeries.id}`);
        await page.getByRole("tab", { name: tab }).click();
        await expect(page.getByRole("tab", { name: tab })).toHaveAttribute("aria-selected", "true");
        await expectPhoneLayout(page, `campaign ${tab} @ ${width}`);
      });
    }

    for (const scenario of LEAD_SCENARIOS) {
      test(`lead ${scenario} stays on screen at ${width}px`, async ({ page, api }) => {
        applyLongFixtures(api);
        const record = applyLongLead(api, scenario);
        await page.setViewportSize({ width, height: 740 });
        await openSignedIn(page, api, `/leads/businesses/${record.business.id}`);
        await expect(page.getByRole("heading", { level: 1, name: LONG_NAME })).toBeVisible();
        await expectPhoneLayout(page, `lead ${scenario} @ ${width}`);
      });
    }

    for (const tab of LEAD_TABS) {
      test(`lead tab ${tab} stays on screen at ${width}px`, async ({ page, api }) => {
        applyLongFixtures(api);
        const record = applyLongLead(api, "strong");
        await page.setViewportSize({ width, height: 740 });
        await openSignedIn(page, api, `/leads/businesses/${record.business.id}?tab=${tab}`);
        await expect(page.getByRole("heading", { level: 1, name: LONG_NAME })).toBeVisible();
        await expectPhoneLayout(page, `lead tab ${tab} @ ${width}`);
      });
    }
  }

  test("Find leads stays disabled until a niche is picked", async ({ page, api }) => {
    api.icps = api.icps.map((icp) =>
      icp.status === "approved"
        ? {
            ...icp,
            icp: { ...icp.icp, target_industries: [], discovery_hints: { industries: [] } },
          }
        : icp,
    );
    await openSignedIn(page, api, "/knowledge/icps");
    await expect(page.getByRole("button", { name: "Find leads" })).toBeDisabled();
    await expect(page.getByText("Pick a niche first.")).toBeVisible();
  });
});
