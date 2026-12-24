import { expect, test } from "./test";
import { openSignedIn } from "./helpers/session";
import { adminUser, operatorUser } from "./fixtures/users";
import { defaultVoiceSettings } from "./fixtures/voice";

test.describe("settings and users", () => {
  test("saves every value in one request after changing two tabs", async ({ page, api }) => {
    await openSignedIn(page, api, "/settings");
    await expect(page.getByRole("heading", { name: "Call settings" })).toBeVisible();
    await expect(page.getByLabel("Persona name")).toHaveValue(defaultVoiceSettings.persona_name);

    await page.getByLabel("Persona name").fill("Riley");
    await page.getByRole("tab", { name: "Booking value" }).click();
    await page.getByLabel("Typical booking value (USD)").fill("180");
    await page.getByRole("button", { name: "Save for next call" }).click();

    await expect(page.getByText("Saved for the next call")).toBeVisible();
    expect(api.settingsSaves).toHaveLength(1);
    expect(api.settingsSaves[0]).toEqual({
      persona_name: "Riley",
      voice: defaultVoiceSettings.voice,
      voice_engine: defaultVoiceSettings.voice_engine,
      voice_model: defaultVoiceSettings.voice_model,
      language: defaultVoiceSettings.language,
      market: defaultVoiceSettings.market,
      timezone: defaultVoiceSettings.timezone,
      time_format: defaultVoiceSettings.time_format,
      vad_silence_ms: defaultVoiceSettings.vad_silence_ms,
      vad_end_sensitivity: defaultVoiceSettings.vad_end_sensitivity,
      vad_prefix_padding_ms: defaultVoiceSettings.vad_prefix_padding_ms,
      slot_value_usd: 180,
    });
  });

  test("adds a user", async ({ page, api }) => {
    await openSignedIn(page, api, "/settings/users", adminUser);
    await expect(page.getByRole("heading", { name: "Users" })).toBeVisible();

    await page.getByLabel("Email").fill("sam.patel@example.test");
    await page.getByLabel("Name").fill("Sam Patel");
    await page.getByLabel("Password").fill("long-enough");
    await page.getByRole("button", { name: "Create user" }).click();

    await expect(page.getByRole("cell", { name: "sam.patel@example.test", exact: true })).toBeVisible();
    await expect(page.getByRole("cell", { name: "Sam Patel" })).toBeVisible();
    expect(api.requestsTo("POST", "/api/auth/users")).toHaveLength(1);
    expect(api.requestsTo("POST", "/api/auth/users")[0]?.body).toEqual({
      email: "sam.patel@example.test",
      name: "Sam Patel",
      password: "long-enough",
      role: "operator",
    });
  });

  test("delete asks first and only then removes the user", async ({ page, api }) => {
    await openSignedIn(page, api, "/settings/users", adminUser);
    await expect(page.getByRole("cell", { name: operatorUser.email, exact: true })).toBeVisible();

    await page.getByRole("button", { name: `Delete ${operatorUser.email}` }).click();
    const dialog = page.getByRole("alertdialog");
    await expect(dialog).toBeVisible();
    await expect(dialog.getByRole("heading", { name: "Delete user?" })).toBeVisible();
    expect(api.requestsTo("DELETE", `/api/auth/users/${operatorUser.id}`)).toHaveLength(0);

    await dialog.getByRole("button", { name: "Cancel" }).click();
    await expect(dialog).toHaveCount(0);
    await expect(page.getByRole("cell", { name: operatorUser.email, exact: true })).toBeVisible();

    await page.getByRole("button", { name: `Delete ${operatorUser.email}` }).click();
    await page.getByRole("alertdialog").getByRole("button", { name: "Delete" }).click();
    await expect(page.getByRole("cell", { name: operatorUser.email, exact: true })).toHaveCount(0);
    expect(api.requestsTo("DELETE", `/api/auth/users/${operatorUser.id}`)).toHaveLength(1);
  });
});
