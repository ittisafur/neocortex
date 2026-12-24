import type { Page } from "@playwright/test";
import { expect } from "../test";
import type { ApiMock } from "../fixtures/api";
import { demoUser, operatorUser } from "../fixtures/users";
import type { User } from "../../src/lib/types";

export async function openSignedIn(page: Page, api: ApiMock, path: string, user: User = operatorUser) {
  api.signIn(user);
  await page.goto(path);
}

export async function signOut(page: Page) {
  const menu = page.getByRole("button", { name: "Menu" });
  if (await menu.isVisible()) {
    await menu.click();
  }
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
}

export async function openDemoLead(page: Page, api: ApiMock, path: string) {
  await openSignedIn(page, api, path, demoUser);
}
