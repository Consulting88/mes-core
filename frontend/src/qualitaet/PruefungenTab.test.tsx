// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";

import type { Pruefplan, Pruefung, Regelkarte } from "../api/types";
import { renderWith } from "../test/render";
import { server } from "../test/server";
import { PruefungenTab } from "./PruefungenTab";
import { RegelkarteTab } from "./RegelkarteTab";

const nio: Pruefung = {
  id: "p1",
  anlass: "fertigung",
  material_id: "m1",
  material_nummer: "100-4711",
  material_bezeichnung: "Gewürzmischung Paprika",
  lot_id: "l1",
  chargennr: "4500123987",
  job_order_id: "a1",
  erp_nr: "4500123987",
  zeitpunkt: "2026-12-02T09:30:00Z",
  benutzer: "demo-werker",
  io: false,
  kommentar: "Mischer zu warm",
  merkmale: [
    {
      name: "Feuchte",
      art: "quantitativ",
      einheit: "%",
      sollwert: "5",
      toleranz_min: "4",
      toleranz_max: "6",
      stichprobe: 2,
      werte: ["6.4", "5.9"],
      fehlerhaft: 0,
      io: false,
    },
    {
      name: "Optik",
      art: "attributiv",
      einheit: "",
      sollwert: null,
      toleranz_min: null,
      toleranz_max: null,
      stichprobe: 5,
      werte: [],
      fehlerhaft: 0,
      io: true,
    },
  ],
};

const plan: Pruefplan = {
  id: "plan1",
  material_id: "m1",
  material_nummer: "100-4711",
  material_bezeichnung: "Gewürzmischung Paprika",
  anlass: "fertigung",
  bezeichnung: "Inprozess Paprika",
  intervall_menge: "500",
  aktiv: true,
  version: 1,
  merkmale: [
    {
      name: "Feuchte",
      art: "quantitativ",
      einheit: "%",
      sollwert: "5",
      toleranz_min: "4",
      toleranz_max: "6",
      stichprobe: 2,
    },
  ],
};

const punkt = (i: number, wert: string, verletzungen: string[] = []) => ({
  pruefung_id: `p${String(i)}`,
  zeitpunkt: `2026-12-0${String(i)}T08:00:00Z`,
  wert,
  io: true,
  chargennr: null,
  erp_nr: `45000${String(i)}`,
  verletzungen,
});

const karte: Regelkarte = {
  material_id: "m1",
  material_nummer: "100-4711",
  anlass: "fertigung",
  merkmal: "Feuchte",
  einheit: "%",
  sollwert: "5",
  usg: "4",
  osg: "6",
  punkte: [
    punkt(1, "5"),
    punkt(2, "5.1"),
    punkt(3, "4.9"),
    punkt(4, "5.8", ["1: Punkt außerhalb 3σ"]),
  ],
  mittelwert: 5.2,
  ogw: 5.7,
  ugw: 4.7,
  sigma: 0.1667,
  cp: 2,
  cpk: 1.6,
};

describe("Qualität: Prüfungen und Regelkarte", () => {
  it("listet Prüfungen und filtert auf n. i. O.", async () => {
    const anfragen: URL[] = [];
    server.use(
      http.get("*/api/v1/pruefungen", ({ request }) => {
        anfragen.push(new URL(request.url));
        return HttpResponse.json({ items: [nio], total: 1, limit: 50, offset: 0 });
      }),
    );
    renderWith(<PruefungenTab />, { role: "qualitaet" });

    const zeile = (await screen.findByText("Mischer zu warm")).closest("tr");
    expect(zeile).not.toBeNull();
    const z = within(zeile as HTMLElement);
    expect(z.getByText("n. i. O.")).toBeInTheDocument();
    expect(z.getByText("Feuchte: 6,4 / 5,9 %")).toBeInTheDocument();
    expect(z.getByText("Optik: 0 von 5 fehlerhaft")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("checkbox", { name: "Nur n. i. O." }));
    await waitFor(() => expect(anfragen.at(-1)?.searchParams.get("nur_nio")).toBe("true"));
  });

  it("zeigt die Regelkarte mit Kennzahlen und auffälligen Punkten", async () => {
    server.use(
      http.get("*/api/v1/pruefplaene", () => HttpResponse.json([plan])),
      http.get("*/api/v1/regelkarte", ({ request }) => {
        const url = new URL(request.url);
        expect(url.searchParams.get("merkmal")).toBe("Feuchte");
        expect(url.searchParams.get("anlass")).toBe("fertigung");
        return HttpResponse.json(karte);
      }),
    );
    renderWith(<RegelkarteTab />, { role: "qualitaet" });

    const auswahl = await screen.findByRole("combobox", { name: "Prüfplan" });
    await screen.findByRole("option", { name: /100-4711/ });
    fireEvent.change(auswahl, { target: { value: plan.id } });

    expect(await screen.findByRole("img", { name: "Regelkarte Feuchte" })).toBeInTheDocument();
    expect(screen.getAllByTestId("punkt")).toHaveLength(3);
    expect(screen.getAllByTestId("punkt-auffaellig")).toHaveLength(1);
    expect(screen.getByText("1,6")).toBeInTheDocument(); // Cpk
    expect(screen.getByText("1: Punkt außerhalb 3σ")).toBeInTheDocument();
  });
});
