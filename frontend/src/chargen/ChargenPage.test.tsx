// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";

import type { Charge, ChargenKnoten } from "../api/types";
import { server } from "../test/server";
import { renderWith } from "../test/render";
import { ChargenPage } from "./ChargenPage";

function charge(teil: Partial<Charge>): Charge {
  return {
    id: "11111111-1111-1111-1111-111111111111",
    chargennr: "4500123987",
    material_id: "m1",
    material_nummer: "100-4711",
    material_bezeichnung: "Gewürzmischung Paprika",
    einheit: "kg",
    menge: "480",
    status: "frei",
    verfall: null,
    erp_nr: "4500123987",
    erstellt_am: "2026-10-30T08:00:00Z",
    version: 3,
    ...teil,
  };
}

const mischung = charge({});
const paprika = charge({
  id: "22222222-2222-2222-2222-222222222222",
  chargennr: "CH-2026-10-0417",
  material_nummer: "200-1001",
  material_bezeichnung: "Paprika edelsüß",
  menge: "450",
  erp_nr: null,
  verfall: "2027-08-14",
});

function knoten(
  c: Charge,
  ueber: string | null,
  ebene: number,
  menge: string | null,
): ChargenKnoten {
  return { charge: c, ueber, ebene, menge, erp_nr: ebene ? "4500123987" : null, zeit: null };
}

function basis() {
  server.use(
    http.get("*/api/v1/chargen", () =>
      HttpResponse.json({ items: [mischung, paprika], total: 2, limit: 50, offset: 0 }),
    ),
    http.get(`*/api/v1/chargen/${mischung.id}`, () => HttpResponse.json(mischung)),
    http.get(`*/api/v1/chargen/${mischung.id}/rueckwaerts`, () =>
      HttpResponse.json([knoten(mischung, null, 0, null), knoten(paprika, mischung.id, 1, "50")]),
    ),
  );
}

describe("ChargenPage", () => {
  it("listet Chargen mit Herkunft und Status", async () => {
    basis();
    renderWith(<ChargenPage />, { role: "qualitaet" });

    const tabelle = await screen.findByRole("table");
    expect(await within(tabelle).findByText("CH-2026-10-0417")).toBeInTheDocument();
    expect(within(tabelle).getByText("Auftrag 4500123987")).toBeInTheDocument();
    expect(within(tabelle).getByText("Wareneingang")).toBeInTheDocument();
    // Qualität darf freigeben, aber keinen Wareneingang anlegen
    expect(screen.queryByRole("button", { name: "Wareneingang" })).toBeNull();
  });

  it("zeigt die Rückverfolgung als Baum", async () => {
    basis();
    renderWith(<ChargenPage />, { role: "qualitaet" });

    fireEvent.click(await screen.findByRole("button", { name: "4500123987" }));
    const baum = await screen.findByRole("tree", { name: "Woraus besteht sie?" });

    const paprikaKnoten = within(baum).getByRole("treeitem", { name: "CH-2026-10-0417" });
    expect(paprikaKnoten).toHaveTextContent("50 kg");
    expect(paprikaKnoten).toHaveTextContent("in Auftrag 4500123987");
  });

  it("Rückruf verlangt eine Begründung", async () => {
    let body: unknown = null;
    basis();
    server.use(
      http.post(`*/api/v1/chargen/${mischung.id}/rueckruf`, async ({ request }) => {
        body = await request.json();
        return HttpResponse.json([]);
      }),
    );
    renderWith(<ChargenPage />, { role: "qualitaet" });

    fireEvent.click(await screen.findByRole("button", { name: "4500123987" }));
    fireEvent.click(await screen.findByRole("button", { name: /Rückruf/ }));
    const bestaetigen = screen.getByRole("button", { name: "Bestätigen" });
    expect(bestaetigen).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Begründung"), {
      target: { value: "Lieferantenmeldung" },
    });
    fireEvent.click(bestaetigen);

    await waitFor(() => expect(body).toEqual({ kommentar: "Lieferantenmeldung" }));
  });

  it("Planer legt Wareneingänge an, setzt aber keinen Status", async () => {
    basis();
    renderWith(<ChargenPage />, { role: "planer" });

    fireEvent.click(await screen.findByRole("button", { name: "4500123987" }));
    await screen.findByRole("tree");
    expect(screen.queryByRole("button", { name: "Sperren" })).toBeNull();
    expect(screen.getByRole("button", { name: "Wareneingang" })).toBeInTheDocument();
  });
});
