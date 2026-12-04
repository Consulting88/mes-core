// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";

import type { Auftrag, Leitstand, LeitstandKarte } from "../api/types";
import { renderWith } from "../test/render";
import { server } from "../test/server";
import { LeitstandPage } from "./LeitstandPage";

const LINIE = "11111111-1111-1111-1111-111111111111";
const LINIE2 = "22222222-2222-2222-2222-222222222222";

function auftrag(nr: string, teil: Partial<Auftrag> = {}): Auftrag {
  return {
    id: `id-${nr}`,
    erp_nr: nr,
    status: "freigegeben",
    sollmenge: "600",
    einheit: "kg",
    termin: "2026-12-07T14:00:00Z",
    material_id: "m1",
    material_nummer: "100-4711",
    material_bezeichnung: "Gewürzmischung Paprika",
    rezeptur_id: "r1",
    rezeptur_version_nr: 1,
    equipment_id: LINIE,
    linie: "werk1/mischerei/linie1",
    version: 3,
    geaendert_am: "2026-12-04T08:00:00Z",
    ...teil,
  };
}

function karte(a: Auftrag, teil: Partial<LeitstandKarte> = {}): LeitstandKarte {
  return {
    auftrag: a,
    istmenge: "0",
    plan_start: "2026-12-07T06:00:00Z",
    plan_ende: "2026-12-07T08:00:00Z",
    terminiert: true,
    gefaehrdet: false,
    ...teil,
  };
}

const laeuft = karte(auftrag("4500123987", { status: "laufend" }), { istmenge: "400" });
const a = karte(auftrag("A-1"));
const b = karte(auftrag("B-2"), { gefaehrdet: true });
const c = karte(auftrag("C-3", { linie: null }), {
  terminiert: false,
  plan_start: null,
  plan_ende: null,
});
const offen = karte(auftrag("P-9", { equipment_id: null, linie: null, status: "angelegt" }), {
  plan_start: null,
  plan_ende: null,
  terminiert: false,
});

const stand: Leitstand = {
  jetzt: "2026-12-07T06:00:00Z",
  linien: [
    {
      equipment_id: LINIE,
      typ: "linie",
      bezeichnung: "Mischlinie 1",
      uns_pfad: "werk1/mischerei/linie1",
      aktiv: laeuft,
      warteschlange: [a, b, c],
    },
    {
      equipment_id: LINIE2,
      typ: "linie",
      bezeichnung: "Mischlinie 2",
      uns_pfad: "werk1/mischerei/linie2",
      aktiv: null,
      warteschlange: [],
    },
  ],
  nicht_eingeplant: [offen],
};

function basis() {
  server.use(http.get("*/api/v1/leitstand", () => HttpResponse.json(stand)));
}

describe("LeitstandPage", () => {
  it("zeigt Linien mit laufendem Auftrag, Warteschlange, Ampel und nicht Eingeplantes", async () => {
    basis();
    renderWith(<LeitstandPage />, { role: "planer" });

    const linie = await screen.findByRole("list", { name: "Mischlinie 1" });
    expect(
      within(linie)
        .getAllByRole("listitem")
        .map((li) => li.getAttribute("aria-label")),
    ).toEqual(["A-1", "B-2", "C-3"]);
    expect(screen.getByText("4500123987")).toBeInTheDocument();
    expect(screen.getByText(/400 \/ 600 kg/)).toBeInTheDocument();
    expect(within(linie).getByText(/Termin gefährdet/)).toBeInTheDocument();
    expect(within(linie).getByText(/Ideal-Leistung der Rezeptur fehlt/)).toBeInTheDocument();
    const pool = screen.getByRole("list", { name: "Nicht eingeplant" });
    expect(within(pool).getByText("P-9")).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Mischlinie 2" })).toHaveTextContent(
      "Aufträge hierher ziehen",
    );
  });

  it("sortiert mit den Pfeilen und schickt die komplette Reihenfolge mit Versionen", async () => {
    let body: unknown = null;
    let url = "";
    basis();
    server.use(
      http.post("*/api/v1/leitstand/linien/:id/reihenfolge", async ({ request }) => {
        url = request.url;
        body = await request.json();
        return HttpResponse.json(stand);
      }),
    );
    renderWith(<LeitstandPage />, { role: "planer" });

    expect(await screen.findByRole("button", { name: "A-1 nach vorn" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "C-3 nach hinten" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "B-2 nach vorn" }));

    await waitFor(() =>
      expect(body).toEqual({
        auftraege: [
          { id: "id-B-2", version: 3 },
          { id: "id-A-1", version: 3 },
          { id: "id-C-3", version: 3 },
        ],
      }),
    );
    expect(url).toContain(`/linien/${LINIE}/reihenfolge`);
  });

  it("plant einen Auftrag aus dem Pool auf eine Linie ein", async () => {
    let body: unknown = null;
    let url = "";
    basis();
    server.use(
      http.post("*/api/v1/leitstand/linien/:id/reihenfolge", async ({ request }) => {
        url = request.url;
        body = await request.json();
        return HttpResponse.json(stand);
      }),
    );
    renderWith(<LeitstandPage />, { role: "planer" });

    fireEvent.change(await screen.findByLabelText("P-9 einplanen auf"), {
      target: { value: LINIE2 },
    });
    await waitFor(() => expect(body).toEqual({ auftraege: [{ id: "id-P-9", version: 3 }] }));
    expect(url).toContain(`/linien/${LINIE2}/reihenfolge`);
  });

  it("plant aus und zeigt Konflikte mit „Neu laden“", async () => {
    let ifMatch: string | null = null;
    basis();
    server.use(
      http.post("*/api/v1/leitstand/auftraege/:id/ausplanen", ({ request }) => {
        ifMatch = request.headers.get("If-Match");
        return HttpResponse.json(
          {
            type: "about:blank",
            title: "Zwischenzeitlich geändert",
            status: 412,
            detail: "Der Datensatz wurde zwischenzeitlich geändert.",
          },
          { status: 412, headers: { "Content-Type": "application/problem+json" } },
        );
      }),
    );
    renderWith(<LeitstandPage />, { role: "planer" });

    fireEvent.click(await screen.findByRole("button", { name: "A-1 ausplanen" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("zwischenzeitlich geändert");
    expect(ifMatch).toBe('"3"');
    expect(screen.getByRole("button", { name: "Neu laden" })).toBeInTheDocument();
  });
});
