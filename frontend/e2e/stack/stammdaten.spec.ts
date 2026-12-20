// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// Stammdaten Ende-zu-Ende: Planer pflegt, Qualität gibt frei (Vier-Augen-Prinzip über Rollen).

import { expect, test } from "@playwright/test";

import { login, password } from "./helpers";

test("Planer legt Material und Rezeptur an, Qualität gibt sie frei", async ({ browser }) => {
  const nummer = `E2E-${Date.now()}`;
  const material = `${nummer} · E2E Gewürzmischung`;

  // --- Planer: Material anlegen
  const planerContext = await browser.newContext();
  const planer = await planerContext.newPage();
  await login(planer, "demo-planer", "/stammdaten/materialien");

  await planer.getByRole("button", { name: "Neues Material" }).click();
  const panel = planer.getByRole("dialog");
  await panel.getByLabel("Materialnummer").fill(nummer);
  await panel.getByLabel("Bezeichnung").fill("E2E Gewürzmischung");
  await panel.getByRole("button", { name: "Speichern", exact: true }).click();
  await expect(planer.getByRole("cell", { name: nummer })).toBeVisible();

  // --- Planer: Rezeptur mit einem Schritt und dem Erzeugnis anlegen
  await planer.getByRole("link", { name: "Rezepturen" }).click();
  await planer.getByLabel("Material").selectOption({ label: material });
  await planer.getByLabel("Bezeichnung").fill("Standard");
  await planer.getByRole("button", { name: "Als Entwurf anlegen" }).click();

  await planer.getByRole("button", { name: "+ Schritt hinzufügen" }).click();
  await planer.getByLabel("Bezeichnung Schritt 1").fill("Mischen");
  await planer.getByRole("button", { name: "+ Position hinzufügen" }).click();
  const position = planer.getByRole("row").last();
  await position.getByLabel("Material").selectOption({ label: material });
  await position.getByRole("combobox").nth(1).selectOption("erzeugnis");
  await position.getByLabel("Menge").fill("59,2");
  await planer.getByRole("button", { name: "Speichern", exact: true }).click();
  await expect(planer.getByRole("button", { name: "Speichern", exact: true })).toBeDisabled();
  await expect(planer.getByRole("button", { name: "Freigeben" })).toHaveCount(0);
  await planerContext.close();

  // --- Qualität: freigeben
  const qsContext = await browser.newContext();
  const qs = await qsContext.newPage();
  await login(qs, "demo-qualitaet", "/stammdaten/rezepturen");
  await qs
    .getByRole("button", { name: /Version 1/ })
    .filter({ hasText: "Standard" })
    .last()
    .click();
  await expect(qs.getByLabel("Bezeichnung Schritt 1")).toHaveValue("Mischen");
  await qs.getByRole("button", { name: "Freigeben" }).click();

  // Mit dem Beispiel-Plugin signatur_freigabe (in der CI aktiv): elektronisch unterschreiben,
  // die erneute Anmeldung läuft im Keycloak-Popup.
  const signatur = qs.getByRole("dialog", { name: /Elektronische Signatur: Freigabe/ });
  const schreibgeschuetzt = qs.getByText(/schreibgeschützt/);
  await expect(signatur.or(schreibgeschuetzt)).toBeVisible();
  if (await signatur.isVisible()) {
    await signatur.getByRole("textbox").fill("E2E: Rezeptur geprüft");
    // auth_time zählt ganze Sekunden: Eine Anmeldung in derselben Sekunde wie die der Sitzung
    // lehnt der Server ab. So schnell ist nur ein Test.
    await qs.waitForTimeout(1500);
    const popupKommt = qs.waitForEvent("popup");
    await signatur.getByRole("button", { name: "Mit Anmeldung unterschreiben" }).click();
    const popup = await popupKommt;
    // Keycloak fragt bei laufender Sitzung nur das Passwort ab (Benutzer vorgegeben).
    await popup.locator("#password").fill(password);
    await popup.locator("#kc-login").click();
    await expect(signatur).toHaveCount(0);
  }
  await expect(schreibgeschuetzt).toBeVisible();
  await expect(qs.getByText("Freigegeben").first()).toBeVisible();
  await expect(qs.getByLabel("Bezeichnung Schritt 1")).toBeDisabled();
  await qsContext.close();

  // --- Planer: Auftrag per CSV importieren (Vorschau → übernehmen) und freigeben
  const erpNr = `${nummer}-A1`;
  const importContext = await browser.newContext();
  const auftraege = await importContext.newPage();
  await login(auftraege, "demo-planer", "/auftraege");
  await auftraege.getByRole("button", { name: "CSV importieren" }).click();
  const dialog = auftraege.getByRole("dialog", { name: "CSV importieren" });
  await dialog.getByLabel("CSV-Datei").setInputFiles({
    name: "auftraege.csv",
    mimeType: "text/csv",
    buffer: Buffer.from(
      `Auftrag;Material;Menge;Einheit;Termin
${erpNr};${nummer};1.200,5;kg;02.11.2026 06:00
`,
      "utf-8",
    ),
  });
  await expect(dialog.getByText("Vorschau:")).toBeVisible();
  await expect(dialog.getByText("Rezeptur Version 1")).toBeVisible();
  await dialog.getByRole("button", { name: "1 Aufträge übernehmen" }).click();
  await expect(dialog.getByText("Ergebnis:")).toBeVisible();
  await dialog.getByRole("button", { name: "Schließen" }).last().click();

  const zeile = auftraege.getByRole("row").filter({ hasText: erpNr });
  await expect(zeile).toContainText("1.200,5 kg");
  await zeile.getByRole("button", { name: "Freigeben" }).click();
  await expect(zeile).toContainText("Freigegeben");
  await importContext.close();
});
