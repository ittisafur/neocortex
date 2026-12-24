import type { CDPSession, Page } from "@playwright/test";
import { expect, test } from "./test";
import { openSignedIn } from "./helpers/session";
import { businesses } from "./fixtures/businesses";
import { portlandBakeries } from "./fixtures/campaigns";
import { adminUser, operatorUser } from "./fixtures/users";

const PAGES: { path: string; heading: string; admin?: boolean; lead?: boolean }[] = [
  { path: "/", heading: "Start of the day" },
  { path: "/knowledge/profiles", heading: "Company profiles" },
  { path: "/knowledge/documents", heading: "Documents" },
  { path: "/knowledge/search", heading: "Search" },
  { path: "/knowledge/icps", heading: "Target customers" },
  { path: "/leads/campaigns", heading: "Campaigns" },
  { path: `/leads/campaigns/${portlandBakeries.id}`, heading: portlandBakeries.name },
  { path: "/leads/businesses", heading: "Businesses" },
  { path: `/leads/businesses/${businesses.strong.id}`, heading: businesses.strong.name, lead: true },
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

test.describe("phone touch", () => {
  test.beforeEach(async ({ page }, testInfo) => {
    test.skip(testInfo.project.name !== "phone", "phone project only");
    await page.setViewportSize({ width: 393, height: 660 });
  });

  test("dragging from each trigger opens nothing and scrolls the page", async ({ page, api }) => {
    await openSignedIn(page, api, "/leads/campaigns");
    await expect(page.getByRole("heading", { name: "Campaigns" })).toBeVisible();
    await dragTrigger(page, page.locator("#campaign-industries"));
    await expect(page.getByPlaceholder("Search, or type your own…")).toHaveCount(0);

    await dragTrigger(page, page.getByRole("combobox", { name: "Country" }));
    await expect(page.getByPlaceholder("Search countries…")).toHaveCount(0);

    await openSignedIn(page, api, "/voice/dial");
    await expect(page.getByRole("heading", { name: "Dial" })).toBeVisible();
    await dragTrigger(page, page.locator("#company_profile_id"));
    await expect(page.locator("[data-slot=select-content]")).toHaveCount(0);

    api.loadLead("strong");
    await page.goto(`/leads/businesses/${businesses.strong.id}`);
    await expect(page.getByRole("heading", { name: businesses.strong.name })).toBeVisible();
    await dragTrigger(page, page.getByRole("button", { name: "More" }));
    await expect(page.getByRole("menu")).toHaveCount(0);
  });

  test("a tap opens each kind of dropdown", async ({ page, api }) => {
    await openSignedIn(page, api, "/leads/campaigns");
    await tap(page, page.locator("#campaign-industries"));
    await expect(page.getByPlaceholder("Search, or type your own…")).toBeVisible();
    await expect(page.getByRole("button", { name: "Done" })).toBeVisible();
    await page.keyboard.press("Escape");

    await tap(page, page.getByRole("combobox", { name: "Country" }));
    await expect(page.getByPlaceholder("Search countries…")).toBeVisible();
    await page.keyboard.press("Escape");

    await openSignedIn(page, api, "/voice/dial");
    await tap(page, page.locator("#company_profile_id"));
    await expect(page.locator("[data-slot=select-content]")).toBeVisible();
    await page.keyboard.press("Escape");

    api.loadLead("strong");
    await page.goto(`/leads/businesses/${businesses.strong.id}`);
    await tap(page, page.getByRole("button", { name: "More" }));
    await expect(page.getByRole("menu")).toBeVisible();
  });

  test("scrolling inside a list neither picks nor closes", async ({ page, api }) => {
    await openSignedIn(page, api, "/leads/campaigns");
    await tap(page, page.locator("#campaign-industries"));
    const panel = page.locator("[data-slot=phone-fullscreen]");
    await expect(panel).toBeVisible();
    const list = panel.locator("[cmdk-list]");
    await expect(list).toBeVisible();
    const before = await page.locator("#campaign-industries").innerText();
    await dragInside(page, list, -120);
    await expect(panel).toBeVisible();
    await expect(page.locator("#campaign-industries")).toHaveText(before);

    await page.keyboard.press("Escape");
    await openSignedIn(page, api, "/voice/dial");
    await tap(page, page.locator("#company_profile_id"));
    const select = page.locator("[data-slot=select-content]");
    await expect(select).toBeVisible();
    const verdict = await page.locator("#company_profile_id").innerText();
    await dragInside(page, select, -80);
    await expect(select).toBeVisible();
    await expect(page.locator("#company_profile_id")).toHaveText(verdict);
  });

  test("a tap picks an item", async ({ page, api }) => {
    await openSignedIn(page, api, "/voice/dial");
    await tap(page, page.locator("#company_profile_id"));
    await expect(page.locator("[data-slot=select-content]")).toBeVisible();
    const option = page.getByRole("option").nth(1);
    const label = (await option.innerText()).trim();
    await tap(page, option);
    await expect(page.locator("[data-slot=select-content]")).toHaveCount(0);
    await expect(page.locator("#company_profile_id")).toContainText(label);

    api.loadLead("strong");
    await page.goto(`/leads/businesses/${businesses.strong.id}`);
    await tap(page, page.getByRole("button", { name: "More" }));
    await tap(page, page.getByRole("menuitem", { name: "Redo the analysis only" }));
    await expect(page.getByRole("menu")).toHaveCount(0);
  });

  test("viewport resize keeps an open dropdown open", async ({ page, api }) => {
    await openSignedIn(page, api, "/voice/dial");
    await tap(page, page.locator("#company_profile_id"));
    await expect(page.locator("[data-slot=select-content]")).toBeVisible();
    await page.setViewportSize({ width: 393, height: 720 });
    await expect(page.locator("[data-slot=select-content]")).toBeVisible();
    await page.setViewportSize({ width: 393, height: 660 });
    await expect(page.locator("[data-slot=select-content]")).toBeVisible();

    await page.keyboard.press("Escape");
    await openSignedIn(page, api, "/leads/campaigns");
    await tap(page, page.locator("#campaign-industries"));
    await expect(page.locator("[data-slot=phone-fullscreen]")).toBeVisible();
    await page.setViewportSize({ width: 393, height: 600 });
    await expect(page.locator("[data-slot=phone-fullscreen]")).toBeVisible();
  });

  test("an open panel stays inside the screen", async ({ page, api }) => {
    await openSignedIn(page, api, "/voice/dial");
    await tap(page, page.locator("#company_profile_id"));
    await expectInsideScreen(page, page.locator("[data-slot=select-content]"));

    await page.keyboard.press("Escape");
    api.loadLead("strong");
    await page.goto(`/leads/businesses/${businesses.strong.id}`);
    await tap(page, page.getByRole("button", { name: "More" }));
    await expectInsideScreen(page, page.locator("[data-slot=dropdown-menu-content]"));

    await page.keyboard.press("Escape");
    await openSignedIn(page, api, "/leads/campaigns");
    await tap(page, page.locator("#campaign-industries"));
    await expectInsideScreen(page, page.locator("[data-slot=phone-fullscreen]"));
    const search = page.getByPlaceholder("Search, or type your own…");
    const searchBox = await search.boundingBox();
    const title = page.locator("[data-slot=phone-fullscreen] h2, [data-slot=phone-fullscreen] [id]").first();
    expect(searchBox).toBeTruthy();
    if (searchBox) expect(searchBox.y).toBeLessThan(180);
    await expect(page.getByRole("button", { name: "Done" })).toBeVisible();
    await expect(title).toBeVisible();
  });

  test("lists and menus fill the bottom of the screen", async ({ page, api }) => {
    await openSignedIn(page, api, "/voice/dial");
    await tap(page, page.locator("#company_profile_id"));
    await expectBottomPanel(page, page.locator("[data-slot=select-content]"));

    api.loadLead("strong");
    await page.goto(`/leads/businesses/${businesses.strong.id}`);
    await tap(page, page.getByRole("button", { name: "More" }));
    await expectBottomPanel(page, page.locator("[data-slot=dropdown-menu-content]"));
  });

  test("picking a niche does not move the list under the finger", async ({ page, api }) => {
    await openSignedIn(page, api, "/leads/campaigns");
    await tap(page, page.locator("#campaign-industries"));
    const options = page.locator("[data-slot=phone-fullscreen] [cmdk-item]");
    const before = await middle(options.nth(3));
    await tapPoint(page, await middle(options.nth(1)));
    expect(await middle(options.nth(3))).toEqual(before);
    await tapPoint(page, before);
    await expect(page.getByRole("button", { name: /^Remove / })).toHaveCount(2);
    await tap(page, page.getByRole("button", { name: "Done" }));
    await expect(page.locator("#campaign-industries")).toContainText("2 selected");
  });

  test("a tap on the dimmed page only closes the list", async ({ page, api }) => {
    api.loadLead("strong");
    await openSignedIn(page, api, `/leads/businesses/${businesses.strong.id}`);
    await expect(page.getByRole("button", { name: "More" })).toBeVisible();
    const back = await middle(page.getByRole("link", { name: "Back to businesses" }));
    await tap(page, page.getByRole("button", { name: "More" }));
    await expect(page.getByRole("menu")).toBeVisible();
    await tapPoint(page, back);
    await expect(page.getByRole("menu")).toHaveCount(0);
    await expect(page).toHaveURL(new RegExp(`/leads/businesses/${businesses.strong.id}`));
    await tapPoint(page, back);
    await expect(page.getByRole("heading", { name: "Businesses" })).toBeVisible();

    await openSignedIn(page, api, "/voice/dial");
    await expect(page.getByRole("heading", { name: "Dial" })).toBeVisible();
    const menuButton = await middle(page.getByRole("button", { name: "Menu" }));
    await tapPoint(page, await middle(page.locator("#company_profile_id")));
    await expect(page.locator("[data-slot=select-content]")).toBeVisible();
    await tapPoint(page, menuButton);
    await expect(page.locator("[data-slot=select-content]")).toHaveCount(0);
    await expect(page.locator("[data-slot=sheet-content]")).toHaveCount(0);
  });

  test("text inputs use at least 16 px type on the sign-in page", async ({ page }) => {
    await page.goto("/login");
    await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
    await expectInputFonts(page);
  });

  for (const entry of PAGES) {
    test(`text inputs use at least 16 px type on ${entry.path}`, async ({ page, api }) => {
      if (entry.lead) api.loadLead("strong");
      await openSignedIn(page, api, entry.path, entry.admin ? adminUser : operatorUser);
      await expect(page.getByRole("heading", { level: 1, name: entry.heading })).toBeVisible();
      await expectInputFonts(page);
    });
  }

  test("the niche search box is 16 px and waits for a tap", async ({ page, api }) => {
    await openSignedIn(page, api, "/leads/campaigns");
    await tap(page, page.locator("#campaign-industries"));
    const search = page.getByPlaceholder("Search, or type your own…");
    await expect(search).toBeVisible();
    await expectInputFonts(page);
    await expect(search).not.toBeFocused();
  });

  test("phone menu opens, locks the page, and lists every entry", async ({ page, api }) => {
    await page.setViewportSize({ width: 375, height: 568 });
    await openSignedIn(page, api, "/");
    const menu = page.getByRole("button", { name: "Menu" });
    await tap(page, menu);
    const sheet = page.locator("[data-slot=sheet-content]");
    await expect(sheet).toBeVisible();

    const locked = await page.evaluate(() => {
      const body = getComputedStyle(document.body);
      const html = getComputedStyle(document.documentElement);
      return (
        body.overflow === "hidden" ||
        html.overflow === "hidden" ||
        document.body.hasAttribute("data-scroll-locked") ||
        document.body.style.overflow === "hidden"
      );
    });
    expect(locked).toBeTruthy();

    const nav = page.locator("#app-nav");
    await expect(nav).toBeVisible();
    const links = nav.getByRole("link");
    const count = await links.count();
    expect(count).toBeGreaterThan(5);
    for (let i = 0; i < count; i++) {
      const link = links.nth(i);
      await link.scrollIntoViewIfNeeded();
      await expect(link).toBeVisible();
      const box = await link.boundingBox();
      expect(box?.height ?? 0).toBeGreaterThanOrEqual(44);
    }

    await tap(page, page.getByRole("link", { name: "Campaigns" }));
    await expect(page.getByRole("heading", { name: "Campaigns" })).toBeVisible();
    await expect(sheet).toHaveCount(0);

    await tap(page, menu);
    await expect(sheet).toBeVisible();
    await tap(page, page.getByRole("button", { name: "Close" }));
    await expect(sheet).toHaveCount(0);
  });

  test("Back closes an open list and keeps the campaign form", async ({ page, api }) => {
    await openSignedIn(page, api, "/leads/campaigns");
    await page.getByLabel("Name").fill("Harbor morning run");
    const historyBefore = await page.evaluate(() => history.length);
    await tap(page, page.locator("#campaign-industries"));
    await expect(page.locator("[data-slot=phone-fullscreen]")).toBeVisible();
    expect(await page.evaluate(() => history.length)).toBe(historyBefore + 1);
    await page.goBack();
    await expect(page.locator("[data-slot=phone-fullscreen]")).toHaveCount(0);
    await expect(page).toHaveURL(/\/leads\/campaigns/);
    await expect(page.getByLabel("Name")).toHaveValue("Harbor morning run");
  });

  test("closing the list returns focus to the trigger", async ({ page, api }) => {
    await openSignedIn(page, api, "/leads/campaigns");
    await tap(page, page.locator("#campaign-industries"));
    await tap(page, page.getByRole("button", { name: "Done" }));
    await expect(page.locator("[data-slot=phone-fullscreen]")).toHaveCount(0);
    await expect(page.locator("#campaign-industries")).toBeFocused();
  });

  test("a typed niche over 120 characters stays in the box", async ({ page, api }) => {
    await openSignedIn(page, api, "/leads/campaigns");
    await tap(page, page.locator("#campaign-industries"));
    const longName = "N".repeat(121);
    const search = page.getByPlaceholder("Search, or type your own…");
    await search.fill(longName);
    await tap(page, page.getByRole("option", { name: /Add/ }));
    await expect(search).toHaveValue(longName);
    await expect(page.getByRole("alert")).toHaveText("Use 120 characters or fewer.");
    await expect(page.getByRole("button", { name: /^Remove / })).toHaveCount(0);
  });

  test("a tap on a service tag shows the reason", async ({ page, api }) => {
    await openSignedIn(page, api, "/leads/businesses");
    const tag = page.getByRole("button", { name: /Website: The current site cannot take an order/ });
    await expect(tag).toBeVisible();
    await tap(page, tag);
    await expect(page.getByText("The current site cannot take an order.")).toBeVisible();
    await tap(page, tag);
    await expect(page.getByText("The current site cannot take an order.")).toHaveCount(0);
  });

  test("the open list pins the page and restores scroll", async ({ page, api }) => {
    await openSignedIn(page, api, "/leads/campaigns");
    await page.locator("#campaign-industries").scrollIntoViewIfNeeded();
    await page.evaluate(() => {
      const max = Math.max(0, document.documentElement.scrollHeight - window.innerHeight);
      window.scrollTo(0, Math.min(80, max));
    });
    const before = await page.evaluate(() => window.scrollY);
    expect(before).toBeGreaterThan(0);
    await tap(page, page.locator("#campaign-industries"));
    await expect(page.locator("[data-slot=phone-fullscreen]")).toBeVisible();
    expect(await page.evaluate(() => getComputedStyle(document.body).position)).toBe("fixed");
    await tap(page, page.getByRole("button", { name: "Done" }));
    await expect(page.locator("[data-slot=phone-fullscreen]")).toHaveCount(0);
    expect(await page.evaluate(() => window.scrollY)).toBe(before);
  });

  test("a list opened from More filters keeps the chosen industry", async ({ page, api }) => {
    await openSignedIn(page, api, "/leads/businesses");
    await tap(page, page.getByRole("button", { name: /More filters/ }));
    await expect(page.getByRole("heading", { name: "More filters" })).toBeVisible();
    await tap(page, page.getByRole("combobox", { name: "Industry" }));
    await expect(page.locator("[data-slot=phone-fullscreen]")).toBeVisible();
    await tap(page, page.getByRole("option", { name: /Bakery/ }));
    await expect(page).toHaveURL(/industry=Bakery/);
    await expect(page.locator("[data-slot=phone-fullscreen]")).toHaveCount(0);
    await expect(page.getByRole("heading", { name: "More filters" })).toBeVisible();
  });

  test("the open list follows a smaller visual viewport", async ({ page, api }) => {
    await openSignedIn(page, api, "/leads/campaigns");
    await tap(page, page.locator("#campaign-industries"));
    const panel = page.locator("[data-slot=phone-fullscreen]");
    await expect(panel).toBeVisible();
    await page.evaluate(() => {
      const view = window.visualViewport;
      if (!view) throw new Error("missing visualViewport");
      Object.defineProperty(view, "height", { configurable: true, get: () => 360 });
      Object.defineProperty(view, "offsetTop", { configurable: true, get: () => 40 });
      view.dispatchEvent(new Event("resize"));
    });
    const box = await panel.boundingBox();
    expect(box).toBeTruthy();
    if (!box) return;
    expect(Math.abs(box.y - 40)).toBeLessThanOrEqual(1);
    expect(Math.abs(box.height - 360)).toBeLessThanOrEqual(1);
    await expect(page.getByRole("button", { name: "Done" })).toBeVisible();
  });
});

/** Middle of an element, without scrolling it into view first. */
async function middle(locator: ReturnType<Page["locator"]>) {
  const box = await locator.boundingBox();
  if (!box) throw new Error("missing element");
  return { x: box.x + box.width / 2, y: box.y + box.height / 2 };
}

async function tapPoint(page: Page, point: { x: number; y: number }) {
  const session = await cdp(page);
  await touch(session, "touchStart", point.x, point.y);
  await touch(session, "touchEnd", point.x, point.y);
  await page.waitForTimeout(400);
  await session.detach();
}

async function cdp(page: Page): Promise<CDPSession> {
  return page.context().newCDPSession(page);
}

async function touch(
  session: CDPSession,
  type: "touchStart" | "touchMove" | "touchEnd",
  x: number,
  y: number,
) {
  await session.send("Input.dispatchTouchEvent", {
    type,
    touchPoints: type === "touchEnd" ? [] : [{ x, y }],
  });
}

async function tap(page: Page, locator: ReturnType<Page["locator"]>) {
  await locator.scrollIntoViewIfNeeded();
  const box = await locator.boundingBox();
  if (!box) throw new Error("missing tap target");
  const session = await cdp(page);
  const x = box.x + box.width / 2;
  const y = box.y + box.height / 2;
  await touch(session, "touchStart", x, y);
  await touch(session, "touchEnd", x, y);
  await page.waitForTimeout(250);
  await session.detach();
}

async function dragTrigger(page: Page, locator: ReturnType<Page["locator"]>) {
  await locator.scrollIntoViewIfNeeded();
  const box = await locator.boundingBox();
  if (!box) throw new Error("missing drag target");
  const before = await scrollPos(page);
  const session = await cdp(page);
  const x = box.x + box.width / 2;
  const y = box.y + Math.min(box.height / 2, 20);
  await touch(session, "touchStart", x, y);
  for (let i = 1; i <= 12; i++) {
    await touch(session, "touchMove", x, y - (90 * i) / 12);
    await page.waitForTimeout(16);
  }
  await touch(session, "touchEnd", x, y - 90);
  await page.waitForTimeout(350);
  await session.detach();
  const after = await scrollPos(page);
  expect(after, "page should scroll when the finger moves").not.toBe(before);
}

async function dragInside(page: Page, locator: ReturnType<Page["locator"]>, dy: number) {
  const box = await locator.boundingBox();
  if (!box) throw new Error("missing list");
  const session = await cdp(page);
  const x = box.x + box.width / 2;
  const y = box.y + Math.min(box.height / 2, 80);
  await touch(session, "touchStart", x, y);
  for (let i = 1; i <= 10; i++) {
    await touch(session, "touchMove", x, y + (dy * i) / 10);
    await page.waitForTimeout(16);
  }
  await touch(session, "touchEnd", x, y + dy);
  await page.waitForTimeout(300);
  await session.detach();
}

async function scrollPos(page: Page) {
  return page.evaluate(() => {
    const main = document.querySelector("main");
    return `${Math.round(window.scrollY)}:${Math.round(main?.scrollTop ?? 0)}:${Math.round(document.documentElement.scrollTop)}`;
  });
}

async function expectInsideScreen(page: Page, locator: ReturnType<Page["locator"]>) {
  await expect(locator).toBeVisible();
  const box = await locator.boundingBox();
  const view = page.viewportSize();
  expect(box).toBeTruthy();
  expect(view).toBeTruthy();
  if (!box || !view) return;
  expect(box.x).toBeGreaterThanOrEqual(-1);
  expect(box.y).toBeGreaterThanOrEqual(-1);
  expect(box.x + box.width).toBeLessThanOrEqual(view.width + 1);
  expect(box.y + box.height).toBeLessThanOrEqual(view.height + 1);
}

async function expectBottomPanel(page: Page, locator: ReturnType<Page["locator"]>) {
  await expect(locator).toBeVisible();
  await page.waitForTimeout(300);
  const box = await locator.boundingBox();
  const view = page.viewportSize();
  if (!box || !view) throw new Error("missing panel");
  expect(Math.abs(box.x)).toBeLessThanOrEqual(1);
  expect(Math.abs(box.width - view.width)).toBeLessThanOrEqual(1);
  expect(Math.abs(box.y + box.height - view.height)).toBeLessThanOrEqual(1);
}

async function expectInputFonts(page: Page) {
  const sizes = await page.evaluate(() => {
    const nodes = [
      ...document.querySelectorAll("input, textarea, [cmdk-input]"),
    ] as HTMLElement[];
    return nodes
      .filter((el) => {
        const type = (el as HTMLInputElement).type;
        if (type === "hidden" || type === "checkbox" || type === "radio" || type === "file") return false;
        const style = getComputedStyle(el);
        return style.display !== "none" && style.visibility !== "hidden";
      })
      .map((el) => parseFloat(getComputedStyle(el).fontSize));
  });
  for (const size of sizes) {
    expect(size).toBeGreaterThanOrEqual(16);
  }
}
