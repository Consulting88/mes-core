// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";

import type { Material, Pruefplan } from "../api/types";
import { renderWith } from "../test/render";
import { server } from "../test/server";
import { PruefplaeneTab } from "./PruefplaeneTab";

const zucker: Material = {
  id: "11111111-1111-1111-1111-111111111111",
  nummer: "100-2001",
  bezeichnung: "Zucker",
  einheit: "kg",
  chargenpflichtig: true,
  aktiv: true,
  version: 1,
  erstellt_am: "2026-11-01T08:00:00Z",
  geaendert_am: "2026-11-01T08:00:00Z",
};

const plan: Pruefplan = {
  id: "22222222-2222-2222-2222-222222222222",
  material_id: zucker.id,
  material_nummer: zucker.nummer,
  material_bezeichnung: zucker.bezeichnung,
  anlass: "wareneingang",
  bezeichnung: "Wareneingang Zucker",
  intervall_menge: null,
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
      stichprobe: 3,
    },
    {
      name: "Optik",
      art: "attributiv",
      einheit: "",
      sollwert: null,
      toleranz_min: null,
      toleranz_max: null,
      stichprobe: 5,
    },
  ],
};

function handlers(plaene: Pruefplan[]) {
  return [
    http.get("*/api/v1/pruefplaene", () => HttpResponse.json(plaene)),
    http.get("*/api/v1/materialien", () =>
      HttpResponse.json({ items: [zucker], total: 1, limit: 200, offset: 0 }),
    ),
  ];
}

describe("PruefplaeneTab", () => {
  it("listet Prüfpläne mit Merkmalen und Grenzen", async () => {
    server.use(...handlers([plan]));
    renderWith(<PruefplaeneTab />, { role: "qualitaet" });

    expect(await screen.findByText("Wareneingang Zucker")).toBeInTheDocument();
    expect(screen.getByText(/Feuchte: 4–6 %/)).toBeInTheDocument();
    expect(screen.getByText(/Optik: i\. O\. \/ n\. i\. O\./)).toBeInTheDocument();
  });

  it("blendet die Pflege ohne Recht aus", async () => {
    server.use(...handlers([plan]));
    renderWith(<PruefplaeneTab />, { role: "planer" });

    await screen.findByText("Wareneingang Zucker");
    expect(screen.queryByRole("button", { name: "Neuer Prüfplan" })).not.toBeInTheDocument();
  });

  it("legt einen Prüfplan an", async () => {
    let posted: unknown = null;
    server.use(
      ...handlers([]),
      http.post("*/api/v1/pruefplaene", async ({ request }) => {
        posted = await request.json();
        return HttpResponse.json(plan, { status: 201 });
      }),
    );
    renderWith(<PruefplaeneTab />, { role: "qualitaet" });

    fireEvent.click(await screen.findByRole("button", { name: "Neuer Prüfplan" }));
    const panel = screen.getByRole("dialog");
    await within(panel).findByRole("option", { name: "100-2001 Zucker" });
    fireEvent.change(within(panel).getByLabelText("Material"), { target: { value: zucker.id } });
    fireEvent.change(within(panel).getByLabelText("Bezeichnung"), {
      target: { value: "Wareneingang Zucker" },
    });
    const merkmal = within(panel).getByRole("group", { name: "Merkmal 1" });
    fireEvent.change(within(merkmal).getByLabelText("Merkmal"), { target: { value: "Feuchte" } });
    fireEvent.change(within(merkmal).getByLabelText("Min"), { target: { value: "4" } });
    fireEvent.change(within(merkmal).getByLabelText("Max"), { target: { value: "6,5" } });
    fireEvent.click(within(panel).getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(posted).toEqual({
      bezeichnung: "Wareneingang Zucker",
      intervall_menge: null,
      material_id: zucker.id,
      anlass: "wareneingang",
      merkmale: [
        {
          name: "Feuchte",
          art: "quantitativ",
          einheit: "",
          sollwert: null,
          toleranz_min: "4",
          toleranz_max: "6.5",
          stichprobe: 1,
        },
      ],
    });
  });
});
