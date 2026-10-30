// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";

import type { Auftrag, ImportBericht } from "../api/types";
import { server } from "../test/server";
import { renderWith } from "../test/render";
import { AuftraegePage } from "./AuftraegePage";

const auftrag: Auftrag = {
  id: "33333333-3333-3333-3333-333333333333",
  erp_nr: "4500123987",
  status: "angelegt",
  sollmenge: "1200.5",
  einheit: "kg",
  termin: "2026-11-02T05:00:00Z",
  material_id: "11111111-1111-1111-1111-111111111111",
  material_nummer: "100-4711",
  material_bezeichnung: "Gewürzmischung Paprika",
  rezeptur_id: "22222222-2222-2222-2222-222222222222",
  rezeptur_version_nr: 3,
  equipment_id: null,
  linie: "werk1/mischerei/linie1",
  version: 4,
  geaendert_am: "2026-10-30T08:00:00Z",
};

function basis(items: Auftrag[] = [auftrag], erp: string | null = null) {
  server.use(
    http.get("*/api/v1/auftraege", () =>
      HttpResponse.json({ items, total: items.length, limit: 25, offset: 0 }),
    ),
    http.get("*/api/v1/auftraege/erp", () =>
      HttpResponse.json({
        adapter: erp ? "mock" : "keiner",
        name: erp,
        automatischer_abruf_s: null,
      }),
    ),
    http.get("*/api/v1/auftraege/importe", () => HttpResponse.json([])),
  );
}

const vorschau: ImportBericht = {
  lauf_id: null,
  probelauf: true,
  zaehler: { angelegt: 1, aktualisiert: 0, unveraendert: 0, uebersprungen: 0, fehler: 1 },
  zeilen: [
    { zeile: 2, erp_nr: "A-1", ergebnis: "angelegt", meldung: "Rezeptur Version 3" },
    { zeile: 3, erp_nr: "A-2", ergebnis: "fehler", meldung: "Material X ist unbekannt" },
  ],
};

describe("AuftraegePage", () => {
  it("zeigt Aufträge mit deutscher Zahl- und Datumsformatierung", async () => {
    basis();
    renderWith(<AuftraegePage />, { role: "planer" });

    expect(await screen.findByText("4500123987")).toBeInTheDocument();
    expect(screen.getByText("1.200,5 kg")).toBeInTheDocument();
    expect(screen.getByText(/02\.11\.26/)).toBeInTheDocument();
    expect(within(screen.getByRole("table")).getByText("Angelegt")).toBeInTheDocument();
  });

  it("gibt einen Auftrag mit seiner Version als If-Match frei", async () => {
    let ifMatch: string | null = null;
    basis();
    server.use(
      http.post("*/api/v1/auftraege/:id/freigeben", ({ request }) => {
        ifMatch = request.headers.get("If-Match");
        return HttpResponse.json({ ...auftrag, status: "freigegeben", version: 5 });
      }),
    );
    renderWith(<AuftraegePage />, { role: "planer" });

    fireEvent.click(await screen.findByRole("button", { name: "Freigeben" }));

    await waitFor(() => expect(ifMatch).toBe('"4"'));
  });

  it("zeigt Werkern keine Aktionen", async () => {
    basis();
    renderWith(<AuftraegePage />, { role: "werker" });

    await screen.findByText("4500123987");
    expect(screen.queryByRole("button", { name: "Freigeben" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "CSV importieren" })).not.toBeInTheDocument();
  });

  it("bietet den ERP-Abruf nur an, wenn ein Adapter konfiguriert ist", async () => {
    basis([auftrag], "SAP (Mock)");
    renderWith(<AuftraegePage />, { role: "planer" });

    expect(
      await screen.findByRole("button", { name: "Aus SAP (Mock) abrufen" }),
    ).toBeInTheDocument();
  });

  it("CSV: erst Vorschau, dann Import der übernehmbaren Zeilen", async () => {
    const aufrufe: string[] = [];
    basis();
    server.use(
      // jsdom kann Multipart nicht zuverlässig serialisieren – den echten Upload prüft der E2E-Test.
      http.post("*/api/v1/auftraege/import/csv", ({ request }) => {
        const probelauf = new URL(request.url).searchParams.get("probelauf");
        aufrufe.push(String(probelauf));
        return HttpResponse.json(
          probelauf === "true"
            ? vorschau
            : { ...vorschau, probelauf: false, lauf_id: "44444444-4444-4444-4444-444444444444" },
        );
      }),
    );
    renderWith(<AuftraegePage />, { role: "planer" });

    fireEvent.click(await screen.findByRole("button", { name: "CSV importieren" }));
    const dialog = screen.getByRole("dialog", { name: "CSV importieren" });
    const datei = new File(["Auftrag;Material;Menge;Einheit\n"], "auftraege.csv", {
      type: "text/csv",
    });
    fireEvent.change(within(dialog).getByLabelText("CSV-Datei"), { target: { files: [datei] } });

    expect(await within(dialog).findByText("Material X ist unbekannt")).toBeInTheDocument();
    expect(within(dialog).getByText("Vorschau:")).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "1 Aufträge übernehmen" }));

    expect(await within(dialog).findByText("Ergebnis:")).toBeInTheDocument();
    expect(aufrufe).toEqual(["true", "false"]);
  });

  it("sperrt den Import, wenn nichts übernommen werden kann", async () => {
    basis([], "SAP (Mock)");
    server.use(
      http.post("*/api/v1/auftraege/abruf", () =>
        HttpResponse.json({
          ...vorschau,
          zaehler: { ...vorschau.zaehler, angelegt: 0 },
          zeilen: [vorschau.zeilen[1]],
        }),
      ),
    );
    renderWith(<AuftraegePage />, { role: "planer" });

    fireEvent.click(await screen.findByRole("button", { name: "Aus SAP (Mock) abrufen" }));
    const dialog = screen.getByRole("dialog");

    expect(await within(dialog).findByText("Material X ist unbekannt")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "0 Aufträge übernehmen" })).toBeDisabled();
  });
});
