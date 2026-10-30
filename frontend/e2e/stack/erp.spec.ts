// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// Braucht die Demodaten mit Produktionsverlauf (scripts.demo_daten): je Linie eine
// aufgegebene Endrückmeldung. In der CI läuft der SAP-Mock, der sie dann zustellt.

import { expect, test } from "@playwright/test";

import { login } from "./helpers";

test("Planung sendet eine aufgegebene ERP-Rückmeldung erneut", async ({ page }) => {
  test.setTimeout(60_000);
  await login(page, "demo-planer", "/erp");
  await expect(page.getByRole("heading", { level: 1, name: "ERP-Rückmeldungen" })).toBeVisible();
  const mitZiel = await page.getByText(/^Ziel: /).isVisible();

  await page.getByRole("button", { name: /Aufgegeben/ }).click();
  const zeile = page.getByRole("row").filter({ hasText: "Endrückmeldung" }).first();
  await expect(zeile).toContainText("simulierter Ausfall");
  const erpNr = (await zeile.getByRole("cell").nth(1).innerText()).trim();
  await zeile.click();

  const detail = page.getByRole("dialog");
  await detail.getByRole("button", { name: "Erneut senden" }).click();
  await expect(detail.getByRole("button", { name: "Erneut senden" })).toHaveCount(0);
  // Panel schließen (sein Overlay deckt die Filter ab), Filter lösen und auf den Auftrag
  // einschränken; die Liste lädt den Eintrag live nach, bis der Worker ihn zugestellt hat.
  await detail.getByRole("button", { name: "Schließen" }).click();
  await page.getByRole("button", { name: /Aufgegeben/ }).click();
  await page.getByLabel("Suche").fill(erpNr);
  const neu = page.getByRole("row").filter({ hasText: "Endrückmeldung" }).first();
  await expect(neu).toContainText(mitZiel ? "Gesendet" : "Offen", { timeout: 30_000 });
});
