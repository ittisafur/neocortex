import type { Page } from "@playwright/test";
import { expect } from "../test";
import { expectNamedRoles } from "./a11y";

export function watchConsole(page: Page) {
  const errors: string[] = [];
  page.on("pageerror", (err) => {
    errors.push(err.message);
  });
  page.on("console", (msg) => {
    if (msg.type() !== "error") return;
    const text = msg.text();
    // Unsigned visits check the session with GET /api/auth/me, which answers 401.
    if (text.includes("401") && text.includes("Unauthorized")) return;
    errors.push(text);
  });
  return errors;
}

export async function openNav(page: Page) {
  const menu = page.getByRole("button", { name: "Menu" });
  if (await menu.isVisible()) await menu.click();
}

export async function expectOneMenuHighlight(page: Page) {
  await openNav(page);
  const current = page.locator("[aria-current='page']").filter({ visible: true });
  await expect(current).toHaveCount(1);
  await expect(current).toBeVisible();
}

export async function expectNoHorizontalScroll(page: Page, width = 375) {
  const previous = page.viewportSize();
  await page.setViewportSize({ width, height: previous?.height ?? 812 });
  const overflow = await page.evaluate(() => {
    const root = document.documentElement;
    return root.scrollWidth - root.clientWidth;
  });
  expect(overflow, `horizontal overflow at ${width}px`).toBeLessThanOrEqual(1);
  if (previous) await page.setViewportSize(previous);
}

export async function expectPageChrome(page: Page, errors: string[]) {
  await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
  await expectNamedRoles(page);
  await expectOneMenuHighlight(page);
  await expectNoHorizontalScroll(page);
  expect(errors, errors.join("\n")).toEqual([]);
}

export async function chooseOption(page: Page, name: string, option: string) {
  await page.getByRole("combobox", { name }).click();
  await page.getByRole("option", { name: option }).click();
}

/** Phone layout hides Verdict, Service, and Campaign behind More filters. */
export async function chooseLeadFilter(page: Page, name: string, option: string) {
  const combo = page.getByRole("combobox", { name });
  const openedSheet = !(await combo.isVisible());
  if (openedSheet) {
    await page.getByRole("button", { name: /More filters/ }).click();
    await expect(page.getByRole("heading", { name: "More filters" })).toBeVisible();
  }
  await chooseOption(page, name, option);
  if (openedSheet) await page.keyboard.press("Escape");
}

export async function expectListedText(page: Page, text: string) {
  await expect(page.getByText(text, { exact: true }).filter({ visible: true })).toBeVisible();
}
