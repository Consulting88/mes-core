// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// Braucht die Demodaten mit Produktionsverlauf (scripts.demo_daten).

import { expect, test } from "@playwright/test";

import { login } from "./helpers";

test("Dashboard zeigt OEE je Linie und das Stillstands-Pareto der letzten 7 Tage", async ({
  page,
}) => {
  await login(page, "demo-werker", "/dashboard");
  await expect(page.getByRole("heading", { level: 1, name: "OEE-Dashboard" })).toBeVisible();

  await page.getByRole("button", { name: "Letzte 7 Tage" }).click();

  // Die Karte der Linie (nächster Rahmen um die Überschrift).
  const kachel = page
    .getByRole("heading", { level: 2, name: "Montagelinie A" })
    .locator("xpath=ancestor::div[contains(@class, 'rounded-xl')][1]");
  await expect(kachel.getByTestId("oee-wert")).toHaveText(/\d+\s?%/);
  await expect(page.getByRole("heading", { name: /OEE-Verlauf/ })).toBeVisible();
  await expect(
    page
      .getByRole("list", { name: /Stillstands-Pareto/ })
      .getByRole("listitem")
      .first(),
  ).toBeVisible();
});
