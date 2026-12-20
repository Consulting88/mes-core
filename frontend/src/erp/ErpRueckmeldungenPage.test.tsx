// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it, vi } from "vitest";

import type { ErpRueckmeldung } from "../api/types";
import { server } from "../test/server";
import { renderWith } from "../test/render";
import { ErpRueckmeldungenPage } from "./ErpRueckmeldungenPage";

function eintrag(teil: Partial<ErpRueckmeldung>): ErpRueckmeldung {
  return {
    id: "11111111-1111-1111-1111-111111111111",
    nr: 1,
    schluessel: "a3c1f0de-0000-4000-8000-000000000001",
    auftrag_id: "a1",
    erp_nr: "1000123",
    art: "menge",
    status: "gesendet",
    versuche: 1,
    naechster_versuch: "2026-10-30T08:00:00Z",
    letzter_fehler: null,
    erp_beleg: "1000000001",
    angelegt_am: "2026-10-30T08:00:00Z",
    gesendet_am: "2026-10-30T08:00:05Z",
    wartet: false,
    buchung_begonnen_am: null,
    nachbuchen_ab: null,
    payload: { erp_nr: "1000123", menge: "250", ausschuss: "2.5", einheit: "kg" },
    ...teil,
  };
}

const aufgegeben = eintrag({
  id: "22222222-2222-2222-2222-222222222222",
  nr: 2,
  art: "verbrauch",
  status: "aufgegeben",
  versuche: 10,
  erp_beleg: null,
  gesendet_am: null,
  letzter_fehler: "ErpNichtErreichbar: SAP-Mock: simulierter Ausfall (HTTP 503)",
  payload: {
    erp_nr: "1000123",
    material_nummer: "200-1001",
    chargennr: "CH-17",
    menge: "60",
    einheit: "kg",
  },
});
const wartend = eintrag({
  id: "33333333-3333-3333-3333-333333333333",
  nr: 3,
  art: "abschluss",
  status: "offen",
  versuche: 0,
  erp_beleg: null,
  gesendet_am: null,
  wartet: true,
  payload: { erp_nr: "1000123", istmenge: "240", ausschuss: "2.5", einheit: "kg" },
});

function basis(verbrauch: ErpRueckmeldung = aufgegeben) {
  server.use(
    http.get("*/api/v1/erp-rueckmeldungen", ({ request }) => {
      const status = new URL(request.url).searchParams.get("status");
      const alle = [wartend, verbrauch, eintrag({})];
      const items = status ? alle.filter((e) => e.status === status) : alle;
      return HttpResponse.json({ items, total: items.length, limit: 50, offset: 0 });
    }),
    http.get("*/api/v1/erp-rueckmeldungen/zusammenfassung", () =>
      HttpResponse.json({
        ziel: "SAP (Mock)",
        offen: 1,
        gesendet: 1,
        fehler: 0,
        aufgegeben: 1,
        unklar: 0,
      }),
    ),
  );
}

async function verbrauchOeffnen() {
  const zeile = (await screen.findByText(/200-1001 \/ CH-17/)).closest("tr");
  if (!zeile) throw new Error("Zeile fehlt");
  fireEvent.click(zeile);
}

describe("ErpRueckmeldungenPage", () => {
  it("zeigt Zähler, Inhalte und wartende Einträge", async () => {
    basis();
    renderWith(<ErpRueckmeldungenPage />, { role: "planer" });

    expect(await screen.findByText("Ziel: SAP (Mock)")).toBeInTheDocument();
    const tabelle = await screen.findByRole("table");
    expect(await within(tabelle).findByText("Endrückmeldung")).toBeInTheDocument();
    expect(within(tabelle).getByText("wartet")).toBeInTheDocument();
    expect(within(tabelle).getByText(/200-1001 \/ CH-17/)).toBeInTheDocument();
    expect(within(tabelle).getByText(/simulierter Ausfall/)).toBeInTheDocument();
    expect(within(tabelle).getByText("1000000001")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Aufgegeben/ }));
    await waitFor(() => expect(within(tabelle).queryByText("Endrückmeldung")).toBeNull());
  });

  it("sendet eine aufgegebene Rückmeldung erneut", async () => {
    let gesendet = false;
    basis();
    server.use(
      http.post(`*/api/v1/erp-rueckmeldungen/${aufgegeben.id}/erneut-senden`, () => {
        gesendet = true;
        const neu: ErpRueckmeldung = { ...aufgegeben, status: "offen", versuche: 0 };
        basis(neu);
        return HttpResponse.json(neu);
      }),
    );
    renderWith(<ErpRueckmeldungenPage />, { role: "planer" });

    await verbrauchOeffnen();
    fireEvent.click(await screen.findByRole("button", { name: "Erneut senden" }));

    await waitFor(() => expect(gesendet).toBe(true));
    // Wieder offen → der Knopf verschwindet, der Worker übernimmt.
    await waitFor(() => expect(screen.queryByRole("button", { name: "Erneut senden" })).toBeNull());
  });

  const unklar: ErpRueckmeldung = {
    ...aufgegeben,
    status: "unklar",
    versuche: 1,
    letzter_fehler: "Im ERP bisher kein Beleg mit diesem Schlüssel gefunden",
    buchung_begonnen_am: "2026-10-30T08:00:00Z",
    nachbuchen_ab: "2026-10-30T08:10:00Z",
  };

  it("unklarer Ausgang: hält den Beleg aus SAP fest", async () => {
    let gemeldet: unknown;
    basis(unklar);
    server.use(
      http.post(`*/api/v1/erp-rueckmeldungen/${unklar.id}/gebucht`, async ({ request }) => {
        gemeldet = await request.json();
        const neu: ErpRueckmeldung = { ...unklar, status: "gesendet", erp_beleg: "4900001234" };
        basis(neu);
        return HttpResponse.json(neu);
      }),
    );
    renderWith(<ErpRueckmeldungenPage />, { role: "planer" });

    await verbrauchOeffnen();
    expect(screen.getAllByText("Ausgang unklar, bitte in SAP prüfen")).toHaveLength(2);
    // So kurz steht der Schlüssel im Kopftext des Materialbelegs.
    expect(screen.getByText(unklar.schluessel.slice(0, 25))).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Erneut senden" })).toBeNull();
    const knopf = screen.getByRole("button", { name: "Ist in SAP gebucht" });
    expect(knopf).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Belegnummer in SAP"), {
      target: { value: " 4900001234 " },
    });
    fireEvent.click(knopf);

    await waitFor(() => expect(gemeldet).toEqual({ beleg: "4900001234" }));
    await waitFor(() =>
      expect(screen.queryByRole("button", { name: "Ist in SAP gebucht" })).toBeNull(),
    );
  });

  it("unklarer Ausgang: sendet erst nach Rückfrage erneut", async () => {
    let gemeldet = 0;
    basis(unklar);
    server.use(
      http.post(`*/api/v1/erp-rueckmeldungen/${unklar.id}/nicht-gebucht`, () => {
        gemeldet += 1;
        const neu: ErpRueckmeldung = { ...unklar, status: "offen" };
        basis(neu);
        return HttpResponse.json(neu);
      }),
    );
    const frage = vi.spyOn(window, "confirm").mockReturnValueOnce(false).mockReturnValueOnce(true);
    renderWith(<ErpRueckmeldungenPage />, { role: "planer" });

    await verbrauchOeffnen();
    const knopf = screen.getByRole("button", { name: "Nicht gebucht, erneut senden" });
    fireEvent.click(knopf);
    expect(gemeldet).toBe(0);
    fireEvent.click(knopf);
    await waitFor(() => expect(gemeldet).toBe(1));
    frage.mockRestore();
  });

  it("unklarer Ausgang: Lesende können nicht entscheiden", async () => {
    basis(unklar);
    renderWith(<ErpRueckmeldungenPage />, { role: "qualitaet" });

    await verbrauchOeffnen();
    expect(screen.getAllByText("Ausgang unklar, bitte in SAP prüfen")).toHaveLength(2);
    expect(screen.queryByRole("button", { name: /gebucht/ })).toBeNull();
  });

  it("Lesende sehen keinen Knopf zum erneuten Senden", async () => {
    basis();
    renderWith(<ErpRueckmeldungenPage />, { role: "qualitaet" });

    await verbrauchOeffnen();
    expect(await screen.findByText("Letzter Fehler")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Erneut senden" })).toBeNull();
  });
});
