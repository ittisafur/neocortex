import { expect, test } from "./test";
import { openSignedIn } from "./helpers/session";
import { chooseOption, expectListedText } from "./helpers/page";
import { agencyProfile } from "./fixtures/profiles";
import { finishedCall, laterBooking, queuedCall } from "./fixtures/voice";

test.describe("voice", () => {
  test("Dial sends the chosen profile once even when double-clicked", async ({ page, api }) => {
    await openSignedIn(page, api, "/voice/dial");
    await expect(page.getByRole("heading", { name: "Dial" })).toBeVisible();

    await page.getByLabel("Phone").fill("+15035550111");
    await chooseOption(page, "Company profile", agencyProfile.name);

    const call = page.getByRole("button", { name: "Call now" });
    await Promise.all([call.click(), call.click()]);

    await expect.poll(() => api.dials.length).toBe(1);
    expect(api.dials[0]?.company_profile_id).toBe(agencyProfile.id);
    expect(api.dials[0]?.phone).toBe("+15035550111");
  });

  test("Dial refuses without a phone", async ({ page, api }) => {
    await openSignedIn(page, api, "/voice/dial");
    await expect(page.getByRole("heading", { name: "Dial" })).toBeVisible();
    await chooseOption(page, "Company profile", agencyProfile.name);
    await page.getByRole("button", { name: "Call now" }).click();
    await expect(page.getByLabel("Phone")).toBeFocused();
    expect(api.dials).toHaveLength(0);
  });

  test("Queue dials, edits, and cancels with confirmation", async ({ page, api }) => {
    await openSignedIn(page, api, "/voice/queue");
    await expect(page.getByRole("heading", { name: "Call queue" })).toBeVisible();
    await expect(page.getByText(queuedCall.lead_name)).toBeVisible();

    await page.getByRole("button", { name: "Dial now" }).first().click();
    await expect.poll(() => api.requestsTo("POST", `/api/call-tasks/${queuedCall.id}/dial`).length).toBe(1);
    await expect(page.getByText("Calling")).toBeVisible();

    api.callTasks = api.callTasks.map((task) =>
      task.id === queuedCall.id ? { ...task, status: "queued", room: "" } : task,
    );
    await page.reload();
    await expect(page.getByText(queuedCall.lead_name)).toBeVisible();

    await page.getByRole("button", { name: "More actions" }).first().click();
    await page.getByRole("menuitem", { name: "Edit" }).click();
    await page.getByLabel("Lead name").fill("Jordan Hale-Ortiz");
    await page.getByRole("button", { name: "Save" }).click();
    await expect(page.getByText("Jordan Hale-Ortiz")).toBeVisible();
    expect(api.requestsTo("PATCH", `/api/call-tasks/${queuedCall.id}`)[0]?.body).toMatchObject({
      lead_name: "Jordan Hale-Ortiz",
    });

    await page.getByRole("button", { name: "More actions" }).first().click();
    await page.getByRole("menuitem", { name: "Cancel task" }).click();
    const dialog = page.getByRole("alertdialog");
    await expect(dialog.getByRole("heading", { name: "Cancel queued call?" })).toBeVisible();
    expect(api.requestsTo("POST", `/api/call-tasks/${queuedCall.id}/cancel`)).toHaveLength(0);
    await dialog.getByRole("button", { name: "Cancel", exact: true }).click();
    await expect(page.getByText("Jordan Hale-Ortiz")).toBeVisible();

    await page.getByRole("button", { name: "More actions" }).first().click();
    await page.getByRole("menuitem", { name: "Cancel task" }).click();
    await page.getByRole("alertdialog").getByRole("button", { name: "Cancel task" }).click();
    await expect(page.getByText("Cancelled")).toBeVisible();
    expect(api.requestsTo("POST", `/api/call-tasks/${queuedCall.id}/cancel`)).toHaveLength(1);
  });

  test("Calls shows rows and the empty state", async ({ page, api }) => {
    await openSignedIn(page, api, "/voice/calls");
    await expect(page.getByRole("heading", { name: "Call log" })).toBeVisible();
    await expectListedText(page, finishedCall.lead_name);
    await expectListedText(page, "Booked");

    api.calls = [];
    await page.reload();
    await expect(
      page.getByText("No calls yet. Place a call from Dial.").filter({ visible: true }),
    ).toBeVisible();
  });

  test("Bookings shows rows and the empty state", async ({ page, api }) => {
    await openSignedIn(page, api, "/voice/bookings");
    await expect(page.getByRole("heading", { name: "Bookings" })).toBeVisible();
    await expectListedText(page, laterBooking.name);
    await expectListedText(page, "Cake tasting");

    api.appointments = [];
    await page.reload();
    await expect(
      page.getByText("No bookings yet. When a call books a time, it shows up here.").filter({
        visible: true,
      }),
    ).toBeVisible();
  });
});
