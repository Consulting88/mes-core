// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// Leitstand auf den Demodaten (scripts/demo_daten.py): Montagelinie A mit 4500124002 und
// 4500124003 in der Warteschlange, Mischlinie 2 ohne Warteschlange. Mischlinie 1 bleibt
// unberührt – dort importiert terminal.spec.ts parallel einen eigenen Auftrag.

import { expect, test } from "@playwright/test";

import { login } from "./helpers";

// Alle Spalten nebeneinander sichtbar – Drag & Drop braucht Start und Ziel im Bild.
test.use({ viewport: { width: 1600, height: 1000 } });

test("Planer sortiert, plant aus, plant ein und zieht per Drag & Drop", async ({ page }) => {
  await login(page, "demo-planer", "/leitstand");
  await expect(page.getByRole("heading", { level: 1, name: "Leitstand" })).toBeVisible();

  const montage = page.getByRole("list", { name: "Montagelinie A" });
  const reihenfolge = () =>
    montage.getByRole("listitem").evaluateAll((li) => li.map((e) => e.getAttribute("aria-label")));
  await expect.poll(reihenfolge).toEqual(["4500124002", "4500124003"]);
  // Plan-Zeiten aus der Ideal-Leistung der Rezeptur (30 Stk/h)
  await expect(montage.getByRole("listitem", { name: "4500124002" })).toContainText(/ – /);

  // Umsortieren mit den Pfeilen
  await page.getByRole("button", { name: "4500124003 nach vorn" }).click();
  await expect.poll(reihenfolge).toEqual(["4500124003", "4500124002"]);

  // Ausplanen und über die Auswahl wieder einplanen
  const pool = page.getByRole("list", { name: "Nicht eingeplant" });
  await page.getByRole("button", { name: "4500124003 ausplanen" }).click();
  await expect(pool.getByRole("listitem", { name: "4500124003" })).toBeVisible();
  await page.getByLabel("4500124003 einplanen auf").selectOption({ label: "Montagelinie A" });
  await expect.poll(reihenfolge).toEqual(["4500124002", "4500124003"]);

  // Drag & Drop am Griff: 4500124003 von Montagelinie A auf die leere Mischlinie 2. (Nicht aus
  // „Nicht eingeplant“: dort sammelt der ERP-Mock der CI beliebig viele Aufträge.)
  const griff = page.getByRole("button", { name: "Auftrag 4500124003 verschieben" });
  const ziel = page.getByRole("list", { name: "Mischlinie 2" });
  await griff.scrollIntoViewIfNeeded();
  const von = await griff.boundingBox();
  const nach = await ziel.boundingBox();
  if (!von || !nach) throw new Error("Griff oder Ziel nicht sichtbar");
  await page.mouse.move(von.x + von.width / 2, von.y + von.height / 2);
  await page.mouse.down();
  await page.mouse.move(von.x - 20, von.y + 20, { steps: 5 });
  await page.mouse.move(nach.x + nach.width / 2, nach.y + nach.height / 2, { steps: 20 });
  await expect(ziel.getByRole("listitem", { name: "4500124003" })).toBeVisible(); // Vorschau
  await page.mouse.move(nach.x + nach.width / 2 + 5, nach.y + nach.height / 2 + 5, { steps: 2 });
  await page.mouse.up();
  await expect(ziel.getByRole("listitem", { name: "4500124003" })).toBeVisible();
  await expect.poll(reihenfolge).toEqual(["4500124002"]);

  // Nach dem Neuladen gilt der gespeicherte Stand
  await page.reload();
  await expect(
    page.getByRole("list", { name: "Mischlinie 2" }).getByRole("listitem", { name: "4500124003" }),
  ).toBeVisible();
});
