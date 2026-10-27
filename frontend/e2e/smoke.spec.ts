// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { expect, test } from "@playwright/test";

test("Startseite lädt mit deutscher Oberfläche", async ({ page }) => {
  await page.goto("/");

  await expect(page).toHaveTitle("MES");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Werkerterminal");

  await page.getByRole("link", { name: "Stammdaten" }).click();
  await expect(page).toHaveURL(/\/admin$/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Stammdaten");
});

test("PWA-Manifest ist ausgeliefert", async ({ request }) => {
  const response = await request.get("/manifest.webmanifest");

  expect(response.ok()).toBe(true);
  expect(await response.json()).toMatchObject({ name: "MES", lang: "de" });
});
