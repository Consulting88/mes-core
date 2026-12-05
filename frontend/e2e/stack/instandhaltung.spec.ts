// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// Instandhaltung auf den Demodaten (scripts/demo_daten.py): „Mischwerkzeug prüfen und reinigen“
// ist fällig, „Öldosierung undicht“ an Mischlinie 2 offen. Der Werker meldet an Montagelinie A –
// Mischlinie 1 bleibt terminal.spec.ts vorbehalten.

import { expect, test } from "@playwright/test";

import { login, nav } from "./helpers";

test("Instandhaltung quittiert eine Wartung und behebt eine Störung", async ({ page }) => {
  await login(page, "demo-instandhaltung", "/instandhaltung");
  await expect(nav(page).getByRole("link", { name: "Instandhaltung" })).toBeVisible();
  await expect(page.getByRole("heading", { level: 1, name: "Instandhaltung" })).toBeVisible();

  // Wartung: fällig → quittieren → in Ordnung
  const zeile = page.getByRole("row").filter({ hasText: "Mischwerkzeug prüfen und reinigen" });
  await expect(zeile).toContainText("fällig");
  await page
    .getByRole("button", { name: "Durchführen: Mischwerkzeug prüfen und reinigen" })
    .click();
  const panel = page.getByRole("dialog", { name: "Mischwerkzeug prüfen und reinigen" });
  await expect(panel).toContainText("Werkzeug auf Verschleiß");
  await panel.getByLabel("Kommentar").fill("Leichte Anhaftungen entfernt");
  await panel.getByRole("button", { name: "Wartung quittieren" }).click();
  await expect(page.getByRole("status")).toContainText("Wartung quittiert");
  await expect(zeile).toContainText("in Ordnung");

  // Störmeldung: annehmen, Maßnahme, behoben
  await page.getByRole("link", { name: "Störmeldungen" }).click();
  const meldung = page.getByRole("row").filter({ hasText: "Öldosierung undicht" });
  await expect(meldung).toContainText("Stillstand");
  await meldung.getByRole("button").click();
  const detail = page.getByRole("dialog", { name: /^Störmeldung STM-/ });
  await detail.getByRole("button", { name: "Annehmen" }).click();
  await expect(detail).toContainText("Angenommen von demo-instandhaltung");
  await detail.getByLabel("Maßnahme").fill("Verschraubung nachgezogen, Dichtung getauscht");
  await detail.getByRole("button", { name: "Als behoben melden" }).click();
  await expect(detail).toContainText("Behoben von demo-instandhaltung");
});

test("Werker meldet am Terminal eine Störung", async ({ page }) => {
  await login(page, "demo-werker", "/terminal");
  await page.getByRole("button", { name: /Montagelinie A/ }).click();
  await page.getByRole("button", { name: /Störung melden/ }).click();
  const dialog = page.getByRole("dialog", { name: "Störung melden" });
  await expect(dialog.getByLabel("Wo?")).toHaveValue(/.+/);
  await dialog.getByLabel("Was ist gestört?").fill("Förderband ruckelt");
  await dialog.getByRole("button", { name: "Störung melden" }).click();
  await expect(page.getByText(/STM-\d{4}-\d{4} gemeldet/)).toBeVisible();
  await expect(page.getByText(/offene Störmeldung/)).toBeVisible();
});
