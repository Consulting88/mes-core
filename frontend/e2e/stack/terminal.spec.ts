// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// Werkerterminal Ende-zu-Ende auf den Demodaten (scripts/demo_daten.py):
// Planer importiert einen Auftrag für Mischlinie 1, der Werker arbeitet ihn ab.

import { expect, test } from "@playwright/test";

import { login } from "./helpers";

test("Werker arbeitet einen Auftrag an Mischlinie 1 ab", async ({ browser }) => {
  // Die Simulator-Waage steht pro Zyklus (50 s) nur 15 s still auf 50 kg.
  test.setTimeout(300_000);
  // Eigener Auftrag je Lauf: Demodaten bleiben unberührt, Wiederholungen kollidieren nicht.
  const erpNr = `E2E-T${Date.now()}`;

  // --- Planer: Auftrag für die Linie importieren und freigeben
  const planerContext = await browser.newContext();
  const planer = await planerContext.newPage();
  await login(planer, "demo-planer", "/auftraege");
  await planer.getByRole("button", { name: "CSV importieren" }).click();
  const dialog = planer.getByRole("dialog", { name: "CSV importieren" });
  await dialog.getByLabel("CSV-Datei").setInputFiles({
    name: "auftraege.csv",
    mimeType: "text/csv",
    buffer: Buffer.from(
      `Auftrag;Material;Menge;Einheit;Termin;Linie
${erpNr};100-4711;600;kg;02.11.2026 06:00;werk1/mischerei/linie1
`,
      "utf-8",
    ),
  });
  await dialog.getByRole("button", { name: "1 Aufträge übernehmen" }).click();
  await expect(dialog.getByText("Ergebnis:")).toBeVisible();
  await dialog.getByRole("button", { name: "Schließen" }).last().click();
  const zeile = planer.getByRole("row").filter({ hasText: erpNr });
  await zeile.getByRole("button", { name: "Freigeben" }).click();
  await expect(zeile).toContainText("Freigegeben");
  await planerContext.close();

  // --- Werker: Linie wählen, Auftrag starten
  const werkerContext = await browser.newContext();
  const werker = await werkerContext.newPage();
  await login(werker, "demo-werker", "/terminal");
  // Neuer Browser-Kontext: das Terminal kennt seine Linie noch nicht.
  await werker.getByRole("button", { name: /Mischlinie 1/ }).click();
  await werker.getByRole("button", { name: new RegExp(erpNr) }).click();
  await werker.getByRole("button", { name: /Auftrag starten/ }).click();
  await expect(werker.getByText("Läuft")).toBeVisible();

  // Beenden ist gesperrt, solange Pflichtschritte offen sind.
  await werker.getByRole("button", { name: "Auftrag beenden" }).click();
  const beenden = werker.getByRole("dialog");
  await expect(beenden.getByRole("alert").filter({ hasText: "Schritt" })).toContainText(
    "Schritt 4, 5",
  );
  await beenden.getByRole("button", { name: "Schließen" }).click();

  // --- Einwiegen: Istwert von der (simulierten) Waage übernehmen, nicht abtippen
  await werker.getByRole("button", { name: /Paprika einwiegen/ }).click();
  const live = werker.getByTestId("live-Gewicht");
  // Die simulierte Waage hält 50 kg nur 15 s. Wird sie vor dem Quittieren geleert, lehnt der
  // Server ab und der Werker übernimmt beim nächsten Füllen neu.
  await expect(async () => {
    await expect(live).toHaveText("50 kg", { timeout: 70_000 });
    await werker.getByRole("button", { name: "Von Waage übernehmen" }).click({ timeout: 5_000 });
    await expect(werker.getByLabel("Gewicht", { exact: true })).toHaveValue("50");
    await werker.getByRole("button", { name: /Quittieren/ }).click();
    await expect(
      werker.getByText(/Von werk1\/mischerei\/linie1\/waage1\/gewicht übernommen/),
    ).toBeVisible();
  }).toPass({ timeout: 150_000 });

  // --- Pflichtschritte quittieren: Mischen mit Abweichung, Abfüllen ohne Parameter
  await werker.getByRole("button", { name: /Mischen/ }).click();
  await werker.getByLabel("Drehzahl").fill("47");
  await expect(werker.getByRole("button", { name: /Quittieren/ })).toBeDisabled();
  await werker.getByLabel(/Außerhalb der Toleranz/).fill("Mischgut zu fest");
  await werker.getByRole("button", { name: /Quittieren/ }).click();
  await expect(werker.getByText(/mit Abweichung/)).toBeVisible();

  await werker.getByRole("button", { name: /Abfüllen und Probe ziehen/ }).click();
  await werker.getByRole("button", { name: /Quittieren/ }).click();
  await expect(werker.getByText(/Quittiert von/)).toBeVisible();

  // --- Menge über den Ziffernblock buchen
  await werker.getByRole("button", { name: /Menge \/ Ausschuss buchen/ }).click();
  const menge = werker.getByRole("dialog");
  const taste = (name: string) => menge.getByRole("button", { name, exact: true });
  for (const ziffer of ["5", "9", "8"]) await taste(ziffer).click();
  await menge.getByRole("button", { name: /Ausschuss/ }).click();
  await taste("2").click();
  // Das Beispiel-Plugin Pflichtkommentar (im Stack aktiv) verlangt eine Begründung.
  await menge.getByRole("button", { name: "Buchen" }).click();
  await expect(menge.getByText(/im Kommentar begründen/).first()).toBeVisible();
  await menge.getByLabel(/Kommentar/).fill("Folie gerissen");
  await menge.getByRole("button", { name: "Buchen" }).click();
  await expect(werker.getByText("598 / 600 kg")).toBeVisible();

  // --- Unterbrechen und fortsetzen
  await werker.getByRole("button", { name: /Unterbrechen/ }).click();
  const stillstand = werker.getByRole("dialog");
  await stillstand.getByRole("button", { name: "Materialmangel" }).click();
  await stillstand.getByRole("button", { name: /Unterbrechen/ }).click();
  await expect(werker.getByText(/Stillstand:/)).toBeVisible();
  await werker.getByRole("button", { name: /Fortsetzen/ }).click();
  await expect(werker.getByText(/Stillstand:/)).toHaveCount(0);

  // --- Chargen: ohne gebuchten Verbrauch der chargenpflichtigen Rohstoffe kein Beenden
  await werker.getByRole("button", { name: "Auftrag beenden" }).click();
  await expect(
    werker.getByRole("dialog").getByRole("alert").filter({ hasText: "Charge" }),
  ).toContainText("noch keine Charge");
  await werker.getByRole("dialog").getByRole("button", { name: "Schließen" }).click();

  // Demodaten: freigegebene Chargen (scripts/demo_daten.py); je 1 kg, damit der Bestand reicht.
  for (const [material, chargennr] of <[string, string][]>[
    ["Paprika edelsüß gemahlen", "CH-2026-10-0417"],
    ["Speisesalz fein", "CH-2026-09-2231"],
    ["Rapsöl raffiniert", "CH-2026-10-0888"],
  ]) {
    await werker
      .getByRole("listitem", { name: material })
      .getByRole("button", { name: "Charge scannen" })
      .click();
    const scan = werker.getByRole("dialog");
    await scan.getByLabel("Chargennummer").fill(chargennr);
    await scan.getByLabel("Chargennummer").press("Enter");
    await expect(scan.getByText(chargennr, { exact: true })).toBeVisible();
    for (let i = 0; i < 8; i++) await scan.getByRole("button", { name: "Löschen" }).click();
    await scan.getByRole("button", { name: "1", exact: true }).click();
    await scan.getByRole("button", { name: "Verbrauch buchen" }).click();
    await expect(scan).toHaveCount(0);
    await expect(werker.getByRole("listitem", { name: material })).toContainText(chargennr);
  }

  // --- Beenden
  await werker.getByRole("button", { name: "Auftrag beenden" }).click();
  await werker.getByRole("dialog").getByRole("button", { name: "Auftrag beenden" }).click();
  await expect(werker.getByText("Beendet")).toBeVisible();
  await werker.getByRole("button", { name: "Nächster Auftrag" }).click();
  await expect(werker.getByRole("button", { name: new RegExp(erpNr) })).toHaveCount(0);
  await werkerContext.close();

  // --- Qualität: Erzeugnis-Charge (= Auftragsnummer) zurückverfolgen, Abweichung abschließen,
  // freigeben
  const qsContext = await browser.newContext();
  const qs = await qsContext.newPage();
  await login(qs, "demo-qualitaet", "/chargen");
  await qs.getByLabel("Suche").fill(erpNr);
  await qs.getByRole("button", { name: erpNr, exact: true }).click();
  const baum = qs.getByRole("tree", { name: "Woraus besteht sie?" });
  for (const chargennr of ["CH-2026-10-0417", "CH-2026-09-2231", "CH-2026-10-0888"]) {
    await expect(baum.getByRole("treeitem", { name: chargennr })).toBeVisible();
  }
  // Die Quittung „Mischen“ außerhalb der Toleranz hat automatisch eine Abweichung angelegt; sie
  // sperrt die Freigabe, bis die Qualität sie abschließt.
  await expect(qs.getByRole("alert").filter({ hasText: "offene Abweichung" })).toBeVisible();
  await qs.getByRole("button", { name: /außerhalb der Toleranz: Drehzahl/ }).click();
  const abw = qs.getByRole("dialog", { name: /^Abweichung ABW-/ });
  await expect(abw).toContainText("Mischgut zu fest");
  await abw.getByLabel("Klasse").selectOption("gering");
  await abw.getByLabel("Ursache").fill("Rohstoff feuchter als üblich");
  await abw.getByLabel("Maßnahme").fill("Drehzahl geprüft, Probe i. O.");
  await abw.getByRole("button", { name: "Abschließen" }).click();
  await expect(abw.getByText(/Abgeschlossen von demo-qualitaet/)).toBeVisible();
  await abw.getByRole("button", { name: "Schließen" }).click();
  await expect(qs.getByRole("alert").filter({ hasText: "offene Abweichung" })).toHaveCount(0);

  await qs.getByRole("button", { name: "Freigeben" }).click();
  await qs.getByLabel("Begründung").fill("Probe i. O.");
  await qs.getByRole("button", { name: "Bestätigen" }).click();
  await expect(qs.getByRole("button", { name: "Sperren" })).toBeVisible();
  await qsContext.close();
});
