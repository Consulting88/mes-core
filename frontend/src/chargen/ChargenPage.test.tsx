// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";

import type { Charge, ChargenKnoten, Pruefplan, Pruefstand } from "../api/types";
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
    offene_abweichungen: 0,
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

  it("zeigt offene Abweichungen und sperrt die Freigabe", async () => {
    const gesperrt = charge({ ...paprika, status: "gesperrt", offene_abweichungen: 1 });
    server.use(
      http.get("*/api/v1/chargen", () =>
        HttpResponse.json({ items: [gesperrt], total: 1, limit: 50, offset: 0 }),
      ),
      http.get(`*/api/v1/chargen/${gesperrt.id}`, () => HttpResponse.json(gesperrt)),
      http.get(`*/api/v1/chargen/${gesperrt.id}/rueckwaerts`, () =>
        HttpResponse.json([knoten(gesperrt, null, 0, null)]),
      ),
      http.get("*/api/v1/abweichungen", ({ request }) => {
        const q = new URL(request.url).searchParams;
        expect([q.get("charge_id"), q.get("offen")]).toEqual([gesperrt.id, "true"]);
        return HttpResponse.json({
          items: [{ id: "a1", nummer: "ABW-2026-0003", titel: "Prüfung n. i. O." }],
          total: 1,
          limit: 50,
          offset: 0,
        });
      }),
    );
    renderWith(<ChargenPage />, { role: "qualitaet" });

    const tabelle = await screen.findByRole("table");
    expect(await within(tabelle).findByText("⚠ 1 offen")).toBeInTheDocument();
    fireEvent.click(within(tabelle).getByRole("button", { name: "CH-2026-10-0417" }));
    expect(await screen.findByText("ABW-2026-0003")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Freigeben" }));
    fireEvent.change(screen.getByLabelText("Begründung"), { target: { value: "geprüft" } });
    expect(screen.getByRole("button", { name: "Bestätigen" })).toBeDisabled();
  });

  it("gibt bei gesperrter Vorstufe nur als Sonderfreigabe frei", async () => {
    const erzeugnis = charge({ status: "gesperrt" });
    const rohstoff = charge({ ...paprika, status: "gesperrt" });
    let status: unknown = null;
    server.use(
      http.get("*/api/v1/chargen", () =>
        HttpResponse.json({ items: [erzeugnis], total: 1, limit: 50, offset: 0 }),
      ),
      http.get(`*/api/v1/chargen/${erzeugnis.id}`, () => HttpResponse.json(erzeugnis)),
      http.get(`*/api/v1/chargen/${erzeugnis.id}/rueckwaerts`, () =>
        HttpResponse.json([
          knoten(erzeugnis, null, 0, null),
          knoten(rohstoff, erzeugnis.id, 1, "50"),
        ]),
      ),
      http.post(`*/api/v1/chargen/${erzeugnis.id}/status`, async ({ request }) => {
        status = await request.json();
        return HttpResponse.json({ ...erzeugnis, status: "frei", version: 4 });
      }),
    );
    renderWith(<ChargenPage />, { role: "qualitaet" });

    fireEvent.click(await screen.findByRole("button", { name: erzeugnis.chargennr }));
    fireEvent.click(await screen.findByRole("button", { name: "Freigeben" }));
    expect(await screen.findByText(/Verarbeitete Chargen sind gesperrt/)).toHaveTextContent(
      rohstoff.chargennr,
    );
    fireEvent.change(screen.getByLabelText("Begründung"), { target: { value: "bewertet" } });
    const bestaetigen = screen.getByRole("button", { name: "Bestätigen" });
    expect(bestaetigen).toBeDisabled();
    fireEvent.click(screen.getByRole("checkbox", { name: /Sonderfreigabe/ }));
    fireEvent.click(bestaetigen);
    await waitFor(() =>
      expect(status).toEqual({ status: "frei", kommentar: "bewertet", sonderfreigabe: true }),
    );
  });

  it("Planer legt Wareneingänge an, setzt aber keinen Status", async () => {
    basis();
    renderWith(<ChargenPage />, { role: "planer" });

    fireEvent.click(await screen.findByRole("button", { name: "4500123987" }));
    await screen.findByRole("tree");
    expect(screen.queryByRole("button", { name: "Sperren" })).toBeNull();
    expect(screen.getByRole("button", { name: "Wareneingang" })).toBeInTheDocument();
  });

  it("erfasst die Wareneingangsprüfung und gibt nach n. i. O. nur als Sonderfreigabe frei", async () => {
    const gesperrt = charge({ ...paprika, status: "gesperrt", version: 1 });
    const plan: Pruefplan = {
      id: "33333333-3333-3333-3333-333333333333",
      material_id: "m1",
      material_nummer: "200-1001",
      material_bezeichnung: "Paprika edelsüß",
      anlass: "wareneingang",
      bezeichnung: "Wareneingang Paprika",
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
          stichprobe: 2,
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
    const offen: Pruefstand = {
      anlass: "wareneingang",
      plan,
      pruefungen: [],
      faellig: 1,
      nio: false,
      auftrag_id: null,
      lot_id: gesperrt.id,
    };
    let stand: Pruefstand = offen;
    let pruefung: { id?: string; merkmale?: unknown; kommentar?: string } | null = null;
    let status: unknown = null;
    server.use(
      http.get("*/api/v1/chargen", () =>
        HttpResponse.json({ items: [gesperrt], total: 1, limit: 50, offset: 0 }),
      ),
      http.get(`*/api/v1/chargen/${gesperrt.id}`, () => HttpResponse.json(gesperrt)),
      http.get(`*/api/v1/chargen/${gesperrt.id}/rueckwaerts`, () =>
        HttpResponse.json([knoten(gesperrt, null, 0, null)]),
      ),
      http.get(`*/api/v1/chargen/${gesperrt.id}/pruefungen`, () => HttpResponse.json(stand)),
      http.post(`*/api/v1/chargen/${gesperrt.id}/pruefungen`, async ({ request }) => {
        pruefung = (await request.json()) as typeof pruefung;
        stand = {
          ...offen,
          faellig: 0,
          nio: true,
          pruefungen: [
            {
              id: pruefung?.id ?? "p1",
              anlass: "wareneingang",
              material_id: "m1",
              material_nummer: "200-1001",
              material_bezeichnung: "Paprika edelsüß",
              lot_id: gesperrt.id,
              chargennr: gesperrt.chargennr,
              job_order_id: null,
              erp_nr: null,
              zeitpunkt: "2026-12-02T10:00:00Z",
              benutzer: "demo-qualitaet",
              io: false,
              kommentar: "zu feucht",
              merkmale: [],
            },
          ],
        };
        return HttpResponse.json(stand);
      }),
      http.post(`*/api/v1/chargen/${gesperrt.id}/status`, async ({ request }) => {
        status = await request.json();
        return HttpResponse.json({ ...gesperrt, status: "frei", version: 2 });
      }),
    );
    renderWith(<ChargenPage />, { role: "qualitaet" });

    fireEvent.click(await screen.findByRole("button", { name: gesperrt.chargennr }));
    expect(await screen.findByText("1 Prüfung fällig")).toBeInTheDocument();

    // Freigeben geht erst nach der Prüfung.
    fireEvent.click(screen.getByRole("button", { name: "Freigeben" }));
    expect(screen.getByText(/Es fehlt noch eine Prüfung/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Abbrechen" }));

    fireEvent.click(screen.getByRole("button", { name: "Prüfung erfassen" }));
    fireEvent.change(screen.getByLabelText("Feuchte Wert 1"), { target: { value: "5,1" } });
    fireEvent.change(screen.getByLabelText("Feuchte Wert 2"), { target: { value: "7" } });
    const nio = screen.getByRole("button", { name: "n. i. O. erfassen" });
    expect(nio).toBeDisabled(); // n. i. O. braucht einen Kommentar
    fireEvent.change(screen.getByLabelText(/n. i. O. begründen/), {
      target: { value: "zu feucht" },
    });
    fireEvent.click(nio);
    await waitFor(() =>
      expect(pruefung).toMatchObject({
        merkmale: [
          { name: "Feuchte", werte: ["5.1", "7"] },
          { name: "Optik", fehlerhaft: 0 },
        ],
        kommentar: "zu feucht",
      }),
    );

    fireEvent.click(await screen.findByRole("button", { name: "Freigeben" }));
    fireEvent.change(screen.getByLabelText("Begründung"), { target: { value: "bewertet" } });
    const bestaetigen = screen.getByRole("button", { name: "Bestätigen" });
    expect(bestaetigen).toBeDisabled();
    fireEvent.click(screen.getByRole("checkbox", { name: /Sonderfreigabe/ }));
    fireEvent.click(bestaetigen);
    await waitFor(() =>
      expect(status).toEqual({ status: "frei", kommentar: "bewertet", sonderfreigabe: true }),
    );
  });
});
