import { expect, test } from "./test";
import { expectNamedRoles } from "./helpers/a11y";
import { signOut } from "./helpers/session";
import {
  INVALID_CREDENTIALS,
  OPERATOR_EMAIL,
  OPERATOR_PASSWORD,
  RATE_LIMIT_MESSAGE,
} from "./fixtures/users";

test.describe("sign in and sign out", () => {
  test("signs in with a valid account", async ({ page, api }) => {
    api.loginMode = "ok";
    await page.goto("/login");
    await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
    await expectNamedRoles(page);

    await page.getByLabel("Email").fill(OPERATOR_EMAIL);
    await page.getByLabel("Password").fill(OPERATOR_PASSWORD);
    await page.getByRole("button", { name: "Sign in" }).click();

    await expect(page.getByRole("heading", { name: "Start of the day" })).toBeVisible();
    const menu = page.getByRole("button", { name: "Menu" });
    if (await menu.isVisible()) await menu.click();
    await expect(page.getByText("Alex Rivera").filter({ visible: true })).toBeVisible();
  });

  test("shows a message for a wrong password", async ({ page, api }) => {
    api.loginMode = "invalid";
    await page.goto("/login");
    await page.getByLabel("Email").fill(OPERATOR_EMAIL);
    await page.getByLabel("Password").fill("wrong-password");
    await page.getByRole("button", { name: "Sign in" }).click();

    await expect(page.getByRole("alert")).toHaveText(INVALID_CREDENTIALS);
    await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  });

  test("shows the rate limit message", async ({ page, api }) => {
    api.loginMode = "rate_limited";
    await page.goto("/login");
    await page.getByLabel("Email").fill(OPERATOR_EMAIL);
    await page.getByLabel("Password").fill(OPERATOR_PASSWORD);
    await page.getByRole("button", { name: "Sign in" }).click();

    await expect(page.getByRole("alert")).toHaveText(RATE_LIMIT_MESSAGE);
    await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  });

  test("signs out and returns to the sign-in page", async ({ page, api }) => {
    api.signIn();
    await page.goto("/");
    await expect(page.getByRole("heading", { name: "Start of the day" })).toBeVisible();

    await signOut(page);
    await expect(page).toHaveURL(/\/login/);
  });
});
