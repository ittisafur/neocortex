import type { Page } from "@playwright/test";
import { expect } from "../test";

const NAMED_ROLES = ["button", "link", "tab", "textbox", "combobox", "heading"] as const;

/** Names and roles on the current page, without extra packages. */
export async function expectNamedRoles(page: Page) {
  await expect(page.getByRole("heading").first()).toBeVisible();

  for (const role of NAMED_ROLES) {
    const items = page.getByRole(role);
    const count = await items.count();
    for (let i = 0; i < count; i++) {
      const item = items.nth(i);
      if (!(await item.isVisible())) continue;
      await expect(item).toHaveAccessibleName(/\S/);
    }
  }
}
