import { expect, test } from "./test";
import { expectNamedRoles } from "./helpers/a11y";
import { expectTabOrder, openLead, openTab, TAB_ORDER, tabName } from "./helpers/lead";
import {
  STRONG_EMAIL_BODY,
  STRONG_EMAIL_SUBJECT,
  STRONG_FIRST_JOB,
  STRONG_FOLLOW_UP,
  STRONG_NEXT_STEP,
  STRONG_OBJECTION,
  STRONG_OBJECTION_ANSWER,
  STRONG_OPENER,
  STRONG_PROOF_LABEL,
  STRONG_PROOF_VALUE,
  STRONG_QUESTION,
  WRITE_PITCH_OPENER,
} from "./fixtures/briefs";
import { agencyProfile } from "./fixtures/profiles";
import { businesses } from "./fixtures/businesses";
import { demoUser } from "./fixtures/users";

test.describe("lead page", () => {
  test("strong lead: tabs, proof, first job, and names", async ({ page, api }) => {
    await openLead(page, api, "strong");
    await expect(page.getByText("Strong")).toBeVisible();
    await expect(page.getByRole("heading", { name: "Is it worth my time?" })).toBeVisible();
    await expectTabOrder(page);
    await expectNamedRoles(page);

    await expect(page).not.toHaveURL(/tab=/);
    for (const label of TAB_ORDER) {
      if (label === "Qualification") continue;
      await openTab(page, label);
      const value = label === "Business analysis" ? "business" : label.toLowerCase();
      await expect(page).toHaveURL(new RegExp(`tab=${value}`));
    }
    await openTab(page, "Angles");
    await openTab(page, "Qualification");
    await expect(page).toHaveURL(/tab=qualification/);

    await openTab(page, "Pitch");
    await page.reload();
    await expect(page.getByRole("tab", { name: tabName("Pitch") })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    await expect(page).toHaveURL(/tab=pitch/);

    await openTab(page, "Qualification");
    const proof = page.getByRole("button", { name: /Proof/ }).first();
    await expect(page.getByText(STRONG_PROOF_VALUE)).toHaveCount(0);
    await proof.click();
    await expect(page.getByText(STRONG_PROOF_LABEL)).toBeVisible();
    await expect(page.getByText(STRONG_PROOF_VALUE)).toBeVisible();

    await openTab(page, "Services");
    await expect(page.getByText("Start small")).toBeVisible();
    await expect(page.getByRole("heading", { name: STRONG_FIRST_JOB })).toBeVisible();
  });

  test("keyboard moves between tabs", async ({ page, api }) => {
    await openLead(page, api, "strong");
    const first = page.getByRole("tab", { name: tabName("Qualification") });
    await first.focus();
    await expect(first).toBeFocused();
    await page.keyboard.press("ArrowRight");
    await expect(page.getByRole("tab", { name: tabName("Angles") })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    await expect(page).toHaveURL(/tab=angles/);
    await page.keyboard.press("ArrowRight");
    await expect(page.getByRole("tab", { name: tabName("Services") })).toHaveAttribute(
      "aria-selected",
      "true",
    );
  });

  test("possible lead shows a maybe verdict and a first job", async ({ page, api }) => {
    await openLead(page, api, "possible");
    await expect(page.getByText("Possible")).toBeVisible();
    await expect(page.getByText("Maybe worth your time")).toBeVisible();
    await openTab(page, "Services");
    await expect(page.getByRole("heading", { name: "A repair booking form" })).toBeVisible();
  });

  test("skipped lead explains why there is nothing to sell", async ({ page, api }) => {
    await openLead(page, api, "skip");
    await expect(page.getByText("Skip this lead")).toBeVisible();

    await openTab(page, "Angles");
    await expect(page.getByText("This lead is a skip, so there is no opening angle.")).toBeVisible();
    await expect(
      page.getByRole("tabpanel").getByText("They already have a full-time marketer and are not looking for help."),
    ).toBeVisible();

    await openTab(page, "Services");
    await expect(page.getByRole("heading", { name: "Nothing to sell yet" })).toBeVisible();
    await expect(
      page.getByText("This lead is a skip, so there is no first job and no suggested services."),
    ).toBeVisible();
  });

  test("never analysed lead says so and offers an update", async ({ page, api }) => {
    await openLead(page, api, "never");
    await expect(page.getByText("This lead has never been analysed.")).toBeVisible();
    await expect(page.getByRole("heading", { name: "Not analysed yet" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Update lead" }).first()).toBeVisible();
  });

  test("out of date lead asks for an update", async ({ page, api }) => {
    await openLead(page, api, "stale");
    await expect(page.getByText("Out of date", { exact: true })).toBeVisible();
    await expect(
      page.getByText("This analysis is out of date. Update the lead to use the latest facts."),
    ).toBeVisible();
  });

  test("failed lead shows that the last run did not finish", async ({ page, api }) => {
    await openLead(page, api, "failed");
    await expect(page.getByText("Last run failed")).toBeVisible();
    await expect(page.getByText("The last analysis did not finish. The website timed out.")).toBeVisible();
  });

  test("not-double-checked lead warns before outreach", async ({ page, api }) => {
    await openLead(page, api, "unchecked");
    await expect(
      page.getByText("These claims were not double-checked. Redo the analysis, or check them yourself first."),
    ).toBeVisible();
  });

  test("copy buttons put the right text on the clipboard", async ({ page, api, context }) => {
    await context.grantPermissions(["clipboard-read", "clipboard-write"]);
    await openLead(page, api, "strong");

    await page.getByRole("button", { name: "Copy questions" }).click();
    await expect
      .poll(async () => page.evaluate(() => navigator.clipboard.readText()))
      .toBe(`${STRONG_QUESTION}\nWho answers the phone on Saturday mornings?`);

    await openTab(page, "Pitch");
    await page.getByRole("button", { name: "Copy opener" }).click();
    await expect.poll(async () => page.evaluate(() => navigator.clipboard.readText())).toBe(STRONG_OPENER);

    await page.getByRole("button", { name: "Copy email" }).click();
    await expect
      .poll(async () => page.evaluate(() => navigator.clipboard.readText()))
      .toBe(`${STRONG_EMAIL_SUBJECT}\n\n${STRONG_EMAIL_BODY}`);

    await page.getByRole("button", { name: "Copy follow-up" }).click();
    await expect
      .poll(async () => page.evaluate(() => navigator.clipboard.readText()))
      .toBe(STRONG_FOLLOW_UP);

    await page.getByRole("button", { name: "Copy objections" }).click();
    await expect
      .poll(async () => page.evaluate(() => navigator.clipboard.readText()))
      .toBe(`${STRONG_OBJECTION}\n${STRONG_OBJECTION_ANSWER}`);

    await page.getByRole("button", { name: "Copy next step" }).click();
    await expect
      .poll(async () => page.evaluate(() => navigator.clipboard.readText()))
      .toBe(STRONG_NEXT_STEP);
  });

  test("Update lead shows progress and then finishes", async ({ page, api }) => {
    await openLead(page, api, "strong");
    await page.getByRole("button", { name: "Update lead" }).click();
    await expect(page.getByRole("status")).toContainText("Reading the website");
    await expect(page.getByRole("button", { name: "Working…" })).toBeVisible();

    api.releaseJobs("completed");
    await expect(page.getByRole("button", { name: "Update lead" })).toBeEnabled();
    await expect(page.getByRole("heading", { level: 1, name: businesses.strong.name })).toBeVisible();
  });

  test("Update lead shows a failure", async ({ page, api }) => {
    api.updateShouldFail = true;
    await openLead(page, api, "strong");
    await page.getByRole("button", { name: "Update lead" }).click();
    await expect(page.getByRole("status")).toContainText("Reading the website");

    api.releaseJobs("failed", "The website timed out.");
    await expect(page.getByRole("alert")).toContainText("The website timed out.");
  });

  test("Write pitch shows progress and lands on Pitch", async ({ page, api }) => {
    await openLead(page, api, "writePitch");
    await openTab(page, "Angles");
    await page.getByRole("button", { name: "Write pitch" }).first().click();
    await expect(page.getByRole("status")).toContainText("Writing the pitch");

    api.releaseJobs("completed");
    await expect(page.getByRole("tab", { name: tabName("Pitch") })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    await expect(page).toHaveURL(/tab=pitch/);
    await expect(page.getByText(WRITE_PITCH_OPENER)).toBeVisible();
  });

  test("Write pitch shows a failure", async ({ page, api }) => {
    api.pitchShouldFail = true;
    await openLead(page, api, "writePitch");
    await openTab(page, "Angles");
    await page.getByRole("button", { name: "Write pitch" }).first().click();
    await expect(page.getByRole("status")).toContainText("Writing the pitch");

    api.releaseJobs("failed", "The pitch writer stopped.");
    await expect(page.getByRole("alert")).toContainText("The pitch writer stopped.");
    await expect(page).not.toHaveURL(/tab=pitch/);
  });

  test("Call with Jake sends the chosen profile once even when clicked twice", async ({
    page,
    api,
  }) => {
    await openLead(page, api, "strong");
    await openTab(page, "Contacts");

    await page.getByRole("combobox", { name: "Profile for the call" }).click();
    await page.getByRole("option", { name: agencyProfile.name }).click();

    const call = page.getByRole("button", { name: "Call with Jake" });
    await Promise.all([call.click(), call.click()]);

    await expect(page.getByText("Queued for a call.")).toBeVisible();
    expect(api.handoffs).toHaveLength(1);
    expect(api.handoffs[0]?.company_profile_id).toBe(agencyProfile.id);
  });

  test("demo user sees the lead and no action buttons", async ({ page, api }) => {
    await openLead(page, api, "strong", demoUser);

    await expect(page.getByText("Demo account")).toBeVisible();
    await expect(page.getByRole("button", { name: "Update lead" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "More" })).toHaveCount(0);

    await openTab(page, "Angles");
    await expect(page.getByRole("button", { name: "Write pitch" })).toHaveCount(0);

    await openTab(page, "Contacts");
    await expect(page.getByRole("button", { name: "Find contacts" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Call with Jake" })).toHaveCount(0);
    await expect(page.getByText("Demo accounts can read results only.").first()).toBeVisible();
  });
});
