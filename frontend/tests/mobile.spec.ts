import { test, expect } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { resolve } from "node:path";

test("a meal choice, confirmation and corrected habit across mobile surfaces", async ({
  page,
  context,
  request,
}) => {
  const output = resolve(process.env.SCREENSHOT_DIR || "../docs/redesign/screenshots");
  mkdirSync(output, { recursive: true });
  const shot = async (name: string) => {
    await page.waitForTimeout(500);
    await page.evaluate(async () => {
      await document.fonts.ready;
      await Promise.all([...document.images].map((img) => img.decode().catch(() => {})));
    });
    await page.screenshot({ path: resolve(output, name + ".png"), animations: "disabled" });
  };
  await page.route("**/auth/v1/signup", (route) =>
    route.fulfill({
      json: {
        access_token: "fixture-token",
        refresh_token: "fixture-refresh",
        expires_in: 3600,
        token_type: "bearer",
        user: {
          id: "22222222-2222-2222-2222-222222222222",
          aud: "authenticated",
          role: "authenticated",
          app_metadata: {},
          user_metadata: {},
          created_at: new Date().toISOString(),
        },
      },
    }),
  );
  await page.goto("/");
  await expect(page.getByRole("button", { name: "Get started" })).toBeVisible();
  await shot("welcome");
  await page.getByRole("button", { name: "Get started" }).click();
  await page.getByLabel("What should I call you?").fill("Mira");
  await page.reload();
  await expect(page.getByLabel("What should I call you?")).toHaveValue("Mira");
  for (let n = 0; n < 7; n++) await page.getByRole("button", { name: "Continue", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Here\x27s what I know so far" })).toBeVisible();
  await page.getByRole("checkbox").check();
  await shot("profile-summary");
  await page.getByRole("button", { name: "Save my profile" }).click();
  await page.getByRole("button", { name: "Maybe later" }).click();
  await expect(page.getByRole("button", { name: "I'll have this" })).toBeVisible();
  await shot("home");
  await page.getByRole("link", { name: "Eat Out", exact: true }).click();
  await expect(page.getByRole("heading", { name: "At the table" })).toBeVisible();
  await shot("eat-out");
  await page.getByRole("button", { name: "Scan menu", exact: true }).click();
  await expect(page.getByRole("button", { name: "Open camera" })).toBeVisible();
  await page.getByRole("button", { name: "Cancel", exact: true }).click();
  const upload = page.locator("input[type=file]:not([capture])");
  await upload.setInputFiles([resolve("public/icons/icon-192.png"), resolve("public/icons/icon-512.png")]);
  await expect(page.getByText("2/5 pages")).toBeVisible();
  await page.reload();
  await expect(page.getByAltText("Menu page 2")).toHaveAttribute("src", /^blob:/);
  const src = await page.getByAltText("Menu page 2").getAttribute("src");
  await page.getByRole("button", { name: "Move page earlier" }).last().click();
  await expect(page.getByAltText("Menu page 1")).toHaveAttribute("src", src!);
  await page.getByRole("button", { name: "Remove page" }).first().click();
  await page.getByRole("button", { name: "Remove page" }).click();
  await page.getByRole("button", { name: "Type menu" }).click();
  const menu =
    "Rajma 120\nChapati 25\nPaneer Tikka 240\nSamosa 20\nDal Tadka 150\nGulab Jamun 50\nMasala Dosa 60\nPoha 50";
  await page.getByLabel("Menu text").fill(menu);
  await context.setOffline(true);
  await page.getByRole("button", { name: "Review menu" }).click();
  await expect(page.getByRole("alert")).toBeVisible();
  await expect(page.getByLabel("Menu text")).toHaveValue(menu);
  await context.setOffline(false);
  await page.getByRole("button", { name: "Review menu" }).click();
  await expect(page.getByRole("heading", { name: "Check the menu" })).toBeVisible();
  await shot("verify");
  await page.getByRole("button", { name: "Find my picks" }).click();
  await expect(page.locator(".reco.best").first()).toBeVisible();
  await expect(page.locator(".reco.better").first()).toBeVisible();
  await expect(page.locator(".reco.good").first()).toBeVisible();
  await shot("recommendations");
  await page.getByRole("button", { name: "Compare dishes" }).click();
  await expect(page.locator(".comparison section")).toHaveCount(2);
  await shot("compare");
  await page.getByRole("button", { name: "Done", exact: true }).click();
  await page.getByRole("button", { name: "Dish details" }).first().click();
  await page.reload();
  await expect(page.getByRole("dialog", { name: "Dish details" })).toBeVisible();
  await page.goBack();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.locator(".reco.best").first()).toBeVisible();
  await page.goForward();
  await expect(page.getByRole("dialog", { name: "Dish details" })).toBeVisible();
  await shot("dish-details");
  await page.getByRole("button", { name: "I'll have this" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Nothing logged yet" })).toBeVisible();
  const api = "http://127.0.0.1:8873/api";
  expect((await (await request.get(api + "/meals")).json()).length).toBe(0);
  await page.getByRole("link", { name: "Home", exact: true }).click();
  await page.getByRole("link", { name: /Pending confirmation/ }).click();
  await page.getByRole("button", { name: "less", exact: true }).click();
  const quantity = page.getByRole("spinbutton", { name: "Number of servings" });
  await quantity.fill("1.35");
  await quantity.press("Enter");
  await page.reload();
  await expect(quantity).toHaveValue("1.35");
  await expect(page.getByText(/1\.35 servings/)).toBeVisible();
  const today = await (await request.get(api + "/intake/today")).json();
  const reminder = await (await request.get(api + "/reminders/" + today.pending_followups[0].id)).json();
  const chosen = reminder.choices.find((item: {id:string}) => item.id === reminder.chosen_id);
  await shot("confirm");
  await page.getByRole("button", { name: /Confirm what I ate/ }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  const logged = (await (await request.get(api + "/meals")).json())[0].items[0];
  expect(logged.servings).toBe(1.35);
  expect(logged.nutrition.kcal).toBeCloseTo(chosen.nutrition.kcal * 1.35, 0);
  if (chosen.serving_g) expect(logged.quantity_g).toBeCloseTo(chosen.serving_g * 1.35, 0);
  await page.goto("/reco/" + reminder.session_id);
  await page.reload();
  await expect(page.locator(".reco.best").first()).toBeVisible();
  await page.goto("/cook");
  await shot("kitchen");
  await page.getByRole("button", { name: "paneer", exact: true }).click();
  await page.getByRole("button", { name: /Make it fit/ }).click();
  await expect(page.locator(".reco").first()).toBeVisible();
  await page.getByRole("button", { name: "Talk to BiteMe" }).click();
  await shot("voice");
  await page.evaluate(() => {
    const get = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
    navigator.mediaDevices.getUserMedia = async () => {
      navigator.mediaDevices.getUserMedia = get;
      throw new DOMException("Denied", "NotAllowedError");
    };
  });
  await page.getByRole("button", { name: "Talk", exact: true }).click();
  await expect(page.getByText("Microphone permission is needed for voice")).toBeVisible();
  await context.grantPermissions(["microphone"]);
  await page.getByRole("button", { name: "Talk", exact: true }).click();
  await expect(page.getByRole("button", { name: "Stop", exact: true })).toBeVisible();
  await page.waitForTimeout(1100);
  await page.getByRole("button", { name: "Stop", exact: true }).click();
  await expect(page.getByRole("button", { name: /Confirm ·/ })).toBeVisible();
  await shot("voice-meal");
  await page.getByRole("button", { name: /Confirm ·/ }).click();
  await expect(page.getByText("Logged to Today", { exact: false })).toBeVisible();
  await page.getByRole("button", { name: "Close", exact: true }).click();
  for (let i = 1; i <= 4; i++) {
    await request.post(api + "/meals", {
      data: {
        slot: "lunch",
        eaten_at: new Date(Date.now() - i * 86400000).toISOString(),
        items: [{ name: "Samosa", nutrition: { kcal: 250 } }],
      },
    });
  }
  await page.goto("/habits");
  await expect(page.getByRole("button", { name: "Not really" }).first()).toBeVisible();
  await shot("habit-garden");
  await page.getByRole("button", { name: "Not really" }).first().click();
  await page.reload();
  await expect(page.getByText("Not used for recommendations").first()).toBeVisible();
  await page.goto("/me");
  await expect(page.getByRole("heading", { name: "My profile" })).toBeVisible();
  await shot("profile");
  await page.goto("/today");
  await expect(page.getByRole("heading", { name: "Today", exact: true })).toBeVisible();
  await shot("daily-nutrition");
});
