// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { onlineManager } from "@tanstack/react-query";
import { afterEach, describe, expect, it } from "vitest";

import type {
  Auftrag,
  Ausfuehrung,
  Equipment,
  Pruefplan,
  Pruefstand,
  Stillstandsgrund,
} from "../api/types";
import { server } from "../test/server";
import { renderWith } from "../test/render";
import { TerminalPage } from "./TerminalPage";

const linie: Equipment = {
  id: "44444444-4444-4444-4444-444444444444",
  parent_id: null,
  typ: "linie",
  kennung: "linie1",
  bezeichnung: "Mischlinie 1",
  uns_pfad: "werk1/mischerei/linie1",
  aktiv: true,
  version: 1,
  erstellt_am: "2026-10-01T08:00:00Z",
  geaendert_am: "2026-10-01T08:00:00Z",
};

const auftrag: Auftrag = {
  id: "33333333-3333-3333-3333-333333333333",
  erp_nr: "4500123987",
  status: "laufend",
  sollmenge: "1200",
  einheit: "kg",
  termin: "2026-11-02T05:00:00Z",
  material_id: "11111111-1111-1111-1111-111111111111",
  material_nummer: "100-4711",
  material_bezeichnung: "Gewürzmischung Paprika",
  rezeptur_id: "22222222-2222-2222-2222-222222222222",
  rezeptur_version_nr: 1,
  equipment_id: linie.id,
  linie: linie.uns_pfad,
  version: 7,
  geaendert_am: "2026-10-30T08:00:00Z",
};

function ausfuehrung(teil: Partial<Ausfuehrung> = {}): Ausfuehrung {
  return {
    auftrag,
    start: "2026-10-30T06:00:00Z",
    ende: null,
    istmenge: "400",
    ausschuss: "5",
    schritte: [
      {
        nr: 1,
        bezeichnung: "Mischen",
        anweisung: "Mischer auf Drehzahl bringen",
        quittierpflicht: true,
        sollparameter: [
          {
            name: "Drehzahl",
            sollwert: "40",
            einheit: "U/min",
            toleranz_min: "38",
            toleranz_max: "42",
          },
        ],
        quittung: null,
      },
    ],
    offene_pflichtschritte: [1],
    buchungen: [],
    stillstaende: [],
    chargen: { erzeugnis: null, positionen: [], verbraeuche: [] },
    offene_chargenpositionen: [],
    ...teil,
  };
}

const gruende: Stillstandsgrund[] = [
  { id: "g1", code: "STOERUNG", bezeichnung: "Störung", geplant: false, aktiv: true, version: 1 },
  { id: "g2", code: "PAUSE", bezeichnung: "Pause", geplant: true, aktiv: true, version: 1 },
];

function basis(auftraege: Auftrag[] = [auftrag], a: Ausfuehrung = ausfuehrung()) {
  server.use(
    http.get("*/api/v1/equipment", () => HttpResponse.json([linie])),
    http.get("*/api/v1/terminal/linien/:id/auftraege", () => HttpResponse.json(auftraege)),
    http.get("*/api/v1/auftraege/:id/ausfuehrung", () => HttpResponse.json(a)),
    http.get("*/api/v1/stillstandsgruende", () => HttpResponse.json(gruende)),
  );
}

function linieMerken() {
  window.localStorage.setItem("mes.terminal.linie", linie.id);
}

afterEach(() => window.localStorage.clear());

describe("TerminalPage", () => {
  it("fragt nach der Linie und merkt sie sich", async () => {
    basis([{ ...auftrag, status: "freigegeben" }]);
    renderWith(<TerminalPage />, { role: "werker" });

    fireEvent.click(await screen.findByRole("button", { name: /Mischlinie 1/ }));

    expect(await screen.findByText("4500123987")).toBeInTheDocument();
    expect(window.localStorage.getItem("mes.terminal.linie")).toBe(linie.id);
  });

  it("öffnet den laufenden Auftrag direkt", async () => {
    linieMerken();
    basis();
    renderWith(<TerminalPage />, { role: "werker" });

    expect(await screen.findByText("Gewürzmischung Paprika")).toBeInTheDocument();
    expect(screen.getByText("400 / 1.200 kg")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Zur Auftragsliste/ })).not.toBeInTheDocument();
  });

  it("verlangt einen Kommentar, wenn ein Istwert außerhalb der Toleranz liegt", async () => {
    let body: unknown = null;
    linieMerken();
    basis();
    server.use(
      http.post("*/api/v1/auftraege/:id/schritte/1/quittieren", async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(ausfuehrung({ offene_pflichtschritte: [] }));
      }),
    );
    renderWith(<TerminalPage />, { role: "werker" });

    const eingabe = await screen.findByLabelText("Drehzahl");
    expect(eingabe).toHaveValue("40");
    fireEvent.change(eingabe, { target: { value: "45,5" } });

    expect(eingabe).toHaveAttribute("aria-invalid", "true");
    const quittieren = screen.getByRole("button", { name: /Quittieren/ });
    expect(quittieren).toBeDisabled();

    fireEvent.change(screen.getByLabelText(/Außerhalb der Toleranz/), {
      target: { value: "Lager warm" },
    });
    fireEvent.click(quittieren);

    await waitFor(() =>
      expect(body).toEqual({
        istwerte: { Drehzahl: "45.5" },
        kommentar: "Lager warm",
        uebernommen: [],
      }),
    );
  });

  it("bucht über den Ziffernblock und wiederholt mit derselben ID", async () => {
    const ids: string[] = [];
    const bodies: unknown[] = [];
    linieMerken();
    basis();
    server.use(
      http.post("*/api/v1/auftraege/:id/buchungen", async ({ request }) => {
        const body = (await request.json()) as { id: string };
        ids.push(body.id);
        bodies.push(body);
        // Erster Versuch scheitert (z. B. Netz weg), der zweite klappt.
        if (ids.length === 1) return HttpResponse.json({ title: "Fehler" }, { status: 503 });
        return HttpResponse.json(ausfuehrung({ istmenge: "425.5" }));
      }),
    );
    renderWith(<TerminalPage />, { role: "werker" });

    fireEvent.click(await screen.findByRole("button", { name: /Menge \/ Ausschuss buchen/ }));
    const dialog = screen.getByRole("dialog");
    for (const taste of ["2", "5", ",", "5"]) {
      fireEvent.click(within(dialog).getByRole("button", { name: taste }));
    }
    const buchen = within(dialog).getByRole("button", { name: "Buchen" });
    fireEvent.click(buchen);
    await waitFor(() => expect(ids).toHaveLength(1));
    await waitFor(() => expect(buchen).toBeEnabled());
    fireEvent.click(buchen);

    await waitFor(() => expect(ids).toHaveLength(2));
    expect(ids[0]).toBe(ids[1]);
    expect(bodies[1]).toMatchObject({ menge: "25.5", ausschuss: "0", kommentar: "" });
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("bucht nach einem Netzausfall nur einmal, auch wenn neu eingegeben wird", async () => {
    let netz = false;
    const gebucht: unknown[] = [];
    linieMerken();
    basis();
    server.use(
      http.post("*/api/v1/auftraege/:id/buchungen", async ({ request }) => {
        if (!netz) return HttpResponse.error();
        gebucht.push(await request.json());
        return HttpResponse.json(ausfuehrung({ istmenge: "407" }));
      }),
    );
    renderWith(<TerminalPage />, { role: "werker" });

    const eingeben = async () => {
      fireEvent.click(await screen.findByRole("button", { name: /Menge \/ Ausschuss buchen/ }));
      const dialog = screen.getByRole("dialog");
      fireEvent.click(within(dialog).getByRole("button", { name: "7" }));
      fireEvent.click(within(dialog).getByRole("button", { name: "Buchen" }));
      return dialog;
    };
    await screen.findByRole("button", { name: /Menge \/ Ausschuss buchen/ });
    try {
      onlineManager.setOnline(false);
      const dialog = await eingeben();
      // Die Buchung wartet nicht still im Hintergrund, der Werker sieht den Fehler.
      expect(await within(dialog).findByText(/Keine Verbindung zum Server/)).toBeInTheDocument();
      expect(within(dialog).getByText(/bucht nicht doppelt/)).toBeInTheDocument();
      fireEvent.click(within(dialog).getByRole("button", { name: "Schließen" }));
      netz = true;
      onlineManager.setOnline(true);
      await eingeben();
      await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    } finally {
      onlineManager.setOnline(true);
    }
    expect(gebucht).toHaveLength(1);
  });

  it("belegt Sollwerte ab 1000 so vor, dass sie unverändert quittiert werden", async () => {
    let body: unknown = null;
    const a = ausfuehrung();
    const schritt = a.schritte[0];
    if (!schritt) throw new Error("Testdaten ohne Schritt");
    const schnell = {
      ...a,
      schritte: [
        {
          ...schritt,
          sollparameter: [{ name: "Drehzahl", sollwert: "1500", einheit: "U/min" }],
        },
      ],
    } as Ausfuehrung;
    linieMerken();
    basis([auftrag], schnell);
    server.use(
      http.post("*/api/v1/auftraege/:id/schritte/1/quittieren", async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(schnell);
      }),
    );
    renderWith(<TerminalPage />, { role: "werker" });

    const eingabe = await screen.findByLabelText("Drehzahl");
    expect(eingabe).toHaveValue("1500");
    const quittieren = screen.getByRole("button", { name: /Quittieren/ });
    fireEvent.change(eingabe, { target: { value: "1.500" } });
    expect(quittieren).toBeDisabled(); // mehrdeutig: nicht als 1,5 übernehmen
    fireEvent.change(eingabe, { target: { value: "1500" } });
    fireEvent.click(quittieren);

    await waitFor(() => expect(body).toMatchObject({ istwerte: { Drehzahl: "1500" } }));
  });

  it("unterbricht mit Grund und If-Match", async () => {
    let body: unknown = null;
    let ifMatch: string | null = null;
    linieMerken();
    basis();
    server.use(
      http.post("*/api/v1/auftraege/:id/unterbrechen", async ({ request }) => {
        body = await request.json();
        ifMatch = request.headers.get("If-Match");
        return HttpResponse.json(
          ausfuehrung({
            auftrag: { ...auftrag, status: "unterbrochen", version: 8 },
            stillstaende: [
              {
                id: "s1",
                grund_code: "STOERUNG",
                grund_bezeichnung: "Störung",
                geplant: false,
                beginn: new Date().toISOString(),
                ende: null,
                benutzer: "demo-werker",
                kommentar: "",
              },
            ],
          }),
        );
      }),
    );
    renderWith(<TerminalPage />, { role: "werker" });

    fireEvent.click(await screen.findByRole("button", { name: /Unterbrechen/ }));
    const dialog = screen.getByRole("dialog");
    const absenden = within(dialog).getByRole("button", { name: /Unterbrechen/ });
    expect(absenden).toBeDisabled();
    fireEvent.click(await within(dialog).findByRole("button", { name: "Störung" }));
    fireEvent.click(absenden);

    expect(await screen.findByText(/Stillstand: Störung seit/)).toBeInTheDocument();
    expect(body).toEqual({ grund_id: "g1", kommentar: "" });
    expect(ifMatch).toBe('"7"');
    expect(screen.getByRole("button", { name: /Fortsetzen/ })).toBeInTheDocument();
  });

  it("meldet eine Abweichung zum laufenden Auftrag", async () => {
    let body: Record<string, unknown> = {};
    linieMerken();
    basis();
    server.use(
      http.post("*/api/v1/abweichungen", async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({ nummer: "ABW-2026-0012" }, { status: 201 });
      }),
    );
    renderWith(<TerminalPage />, { role: "werker" });

    fireEvent.click(await screen.findByRole("button", { name: /Abweichung melden/ }));
    const dialog = screen.getByRole("dialog", { name: "Abweichung melden" });
    fireEvent.change(within(dialog).getByLabelText("Was weicht ab?"), {
      target: { value: "Rührwerk läuft unrund" },
    });
    fireEvent.change(within(dialog).getByLabelText("Beschreibung"), {
      target: { value: "Vibration seit Schichtbeginn" },
    });
    fireEvent.click(within(dialog).getByRole("button", { name: "Abweichung melden" }));

    expect(await screen.findByRole("status")).toHaveTextContent("ABW-2026-0012 gemeldet");
    expect(body).toMatchObject({
      titel: "Rührwerk läuft unrund",
      job_order_id: auftrag.id,
      equipment_id: auftrag.equipment_id,
    });
  });

  it("zeigt fällige Wartungen und meldet eine Störung an einer Maschine der Linie", async () => {
    const mischer: Equipment = {
      ...linie,
      id: "55555555-5555-5555-5555-555555555555",
      parent_id: linie.id,
      typ: "maschine",
      kennung: "mischer",
      bezeichnung: "Mischer",
      uns_pfad: "werk1/mischerei/linie1/mischer",
    };
    let body: Record<string, unknown> = {};
    let query = new URLSearchParams();
    linieMerken();
    basis();
    server.use(
      http.get("*/api/v1/equipment", () => HttpResponse.json([linie, mischer])),
      http.get("*/api/v1/wartungsplaene", ({ request }) => {
        query = new URL(request.url).searchParams;
        return HttpResponse.json([
          {
            id: "w1",
            bezeichnung: "Getriebeöl",
            equipment: "Mischer",
            faelligkeit: "ueberfaellig",
          },
          { id: "w2", bezeichnung: "Riemen", equipment: "Mischer", faelligkeit: "bald" },
        ]);
      }),
      http.post("*/api/v1/stoermeldungen", async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({ nummer: "STM-2026-0007" }, { status: 201 });
      }),
    );
    renderWith(<TerminalPage />, { role: "werker" });

    expect(
      await screen.findByText(/Wartung überfällig: Getriebeöl \(Mischer\)/),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Riemen/)).toBeNull();
    expect([query.get("equipment_id"), query.get("faellig")]).toEqual([linie.id, "true"]);

    fireEvent.click(screen.getByRole("button", { name: /Störung melden/ }));
    const dialog = screen.getByRole("dialog", { name: "Störung melden" });
    fireEvent.change(within(dialog).getByLabelText("Wo?"), { target: { value: mischer.id } });
    fireEvent.change(within(dialog).getByLabelText("Was ist gestört?"), {
      target: { value: "Rührwerk blockiert" },
    });
    fireEvent.click(within(dialog).getByRole("button", { name: "Störung melden" }));

    expect(await screen.findByText(/STM-2026-0007 gemeldet/)).toBeInTheDocument();
    expect(body).toMatchObject({ equipment_id: mischer.id, titel: "Rührwerk blockiert" });
  });

  it("sperrt das Beenden, solange Pflichtschritte offen sind", async () => {
    linieMerken();
    basis();
    renderWith(<TerminalPage />, { role: "werker" });

    fireEvent.click(await screen.findByRole("button", { name: "Auftrag beenden" }));
    const dialog = screen.getByRole("dialog");

    expect(within(dialog).getByRole("alert")).toHaveTextContent("Schritt 1");
    expect(within(dialog).getByRole("button", { name: "Auftrag beenden" })).toBeDisabled();
  });
});

describe("Waagenübernahme", () => {
  const quelle = "werk1/mischerei/linie1/waage1/gewicht";
  const mitWaage = ausfuehrung({
    schritte: [
      {
        nr: 1,
        bezeichnung: "Paprika einwiegen",
        anweisung: "",
        quittierpflicht: true,
        sollparameter: [
          {
            name: "Gewicht",
            sollwert: "50",
            einheit: "kg",
            toleranz_min: "49.75",
            toleranz_max: "50.25",
            quelle,
          },
        ],
        quittung: null,
      },
    ],
  });

  /** alterMs: Alter des Messwerts beim ersten Abruf; spätere Abrufe liefern denselben Wert. */
  function waage(qualitaet: string, alterMs?: number) {
    let zeit: Date | null = null;
    server.use(
      http.get("*/api/v1/tags/aktuell", () => {
        zeit ??= new Date(Date.now() - (alterMs ?? 0));
        return HttpResponse.json({
          equipment_id: "55555555-5555-5555-5555-555555555555",
          uns_pfad: "werk1/mischerei/linie1/waage1",
          equipment_bezeichnung: "Waage 1",
          tag: "gewicht",
          einheit: "kg",
          zeit: alterMs === undefined ? new Date().toISOString() : zeit.toISOString(),
          wert: 50.02,
          wert_text: null,
          qualitaet,
        });
      }),
    );
  }

  it("übernimmt den stabilen Waagenwert und meldet ihn als übernommen", async () => {
    let body: unknown = null;
    linieMerken();
    basis([auftrag], mitWaage);
    waage("good");
    server.use(
      http.post("*/api/v1/auftraege/:id/schritte/1/quittieren", async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(mitWaage);
      }),
    );
    renderWith(<TerminalPage />, { role: "werker" });

    const live = await screen.findByTestId("live-Gewicht");
    await waitFor(() => expect(live).toHaveTextContent("50,02 kg"));
    fireEvent.click(await screen.findByRole("button", { name: "Von Waage übernehmen" }));
    expect(screen.getByLabelText("Gewicht")).toHaveValue("50,02");
    expect(screen.getByText(/übernommen/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Quittieren/ }));

    await waitFor(() =>
      expect(body).toEqual({
        istwerte: { Gewicht: "50.02" },
        kommentar: "",
        uebernommen: ["Gewicht"],
      }),
    );
  });

  it("bietet die Übernahme erneut an, wenn der Server den Messwert ablehnt", async () => {
    linieMerken();
    basis([auftrag], mitWaage);
    waage("good");
    server.use(
      http.post("*/api/v1/auftraege/:id/schritte/1/quittieren", () =>
        HttpResponse.json(
          {
            title: "Messwert passt nicht",
            status: 422,
            detail: "Gewicht: Istwert 50.02 weicht vom Messwert 0.0 ab",
            errors: [{ feld: "uebernommen", meldung: "weicht ab" }],
          },
          { status: 422 },
        ),
      ),
    );
    renderWith(<TerminalPage />, { role: "werker" });

    const live = await screen.findByTestId("live-Gewicht");
    await waitFor(() => expect(live).toHaveTextContent("50,02 kg"));
    fireEvent.click(await screen.findByRole("button", { name: "Von Waage übernehmen" }));
    fireEvent.click(screen.getByRole("button", { name: /Quittieren/ }));

    expect(await screen.findByText(/weicht vom Messwert/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Von Waage übernehmen" })).toBeEnabled();
  });

  it("zeigt einen veralteten Messwert nie als frisch", async () => {
    linieMerken();
    basis([auftrag], mitWaage);
    waage("good", 61_000);
    renderWith(<TerminalPage />, { role: "werker" });

    const live = await screen.findByTestId("live-Gewicht");
    await waitFor(() => expect(live).toHaveTextContent("50,02 kg"));
    expect(screen.getByText("veraltet")).toBeInTheDocument();
    expect(screen.queryByText("stabil")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Von Waage übernehmen" })).toBeDisabled();
  });

  it("kippt auf veraltet, sobald der Messwert zu alt wird, auch ohne neue Daten", async () => {
    linieMerken();
    basis([auftrag], mitWaage);
    // Läuft 1 s nach dem ersten Abruf ab, vor dem nächsten Abruf (2 s).
    waage("good", 59_000);
    renderWith(<TerminalPage />, { role: "werker" });

    expect(await screen.findByText("stabil")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Von Waage übernehmen" })).toBeEnabled();
    expect(await screen.findByText("veraltet", {}, { timeout: 1_500 })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Von Waage übernehmen" })).toBeDisabled();
  });

  it("sperrt die Übernahme, solange die Waage in Bewegung ist", async () => {
    linieMerken();
    basis([auftrag], mitWaage);
    waage("uncertain");
    renderWith(<TerminalPage />, { role: "werker" });

    expect(await screen.findByText("in Bewegung")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Von Waage übernehmen" })).toBeDisabled();
  });

  it("vergisst die Übernahme, wenn der Werker den Wert von Hand ändert", async () => {
    let body: unknown = null;
    linieMerken();
    basis([auftrag], mitWaage);
    waage("good");
    server.use(
      http.post("*/api/v1/auftraege/:id/schritte/1/quittieren", async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(mitWaage);
      }),
    );
    renderWith(<TerminalPage />, { role: "werker" });

    fireEvent.click(await screen.findByRole("button", { name: "Von Waage übernehmen" }));
    fireEvent.change(screen.getByLabelText("Gewicht"), { target: { value: "50,1" } });
    fireEvent.click(screen.getByRole("button", { name: /Quittieren/ }));

    await waitFor(() => expect(body).toMatchObject({ uebernommen: [] }));
  });
});

describe("Chargen am Terminal", () => {
  const paprika = {
    material_id: "66666666-6666-6666-6666-666666666666",
    nummer: "200-1001",
    bezeichnung: "Paprika edelsüß",
    einheit: "kg",
    chargenpflichtig: true,
    soll: "100",
    verbraucht: "0",
  };
  const mitCharge = ausfuehrung({
    chargen: {
      erzeugnis: { id: "e1", chargennr: "4500123987", menge: "0", status: "gesperrt" },
      positionen: [paprika],
      verbraeuche: [],
    },
    offene_chargenpositionen: ["200-1001"],
  });

  function charge(status: string, menge = "250") {
    server.use(
      http.get("*/api/v1/chargen", () =>
        HttpResponse.json({
          items: [
            {
              id: "77777777-7777-7777-7777-777777777777",
              chargennr: "CH-1",
              material_id: paprika.material_id,
              material_nummer: paprika.nummer,
              material_bezeichnung: paprika.bezeichnung,
              einheit: "kg",
              menge,
              status,
              verfall: "2099-01-01",
              erp_nr: null,
              erstellt_am: "2026-10-30T08:00:00Z",
              version: 2,
            },
          ],
          total: 1,
          limit: 50,
          offset: 0,
        }),
      ),
    );
  }

  async function scannen() {
    fireEvent.click(await screen.findByRole("button", { name: "Charge scannen" }));
    const dialog = screen.getByRole("dialog");
    fireEvent.change(within(dialog).getByLabelText("Chargennummer"), {
      target: { value: "CH-1" },
    });
    fireEvent.click(within(dialog).getByRole("button", { name: "Suchen" }));
    return dialog;
  }

  it("warnt bei gesperrter Charge und bietet keine Buchung an", async () => {
    linieMerken();
    basis([auftrag], mitCharge);
    charge("gesperrt");
    renderWith(<TerminalPage />, { role: "werker" });

    const dialog = await scannen();

    expect(await within(dialog).findByText(/nicht verwenden/)).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: "Verbrauch buchen" })).toBeNull();
  });

  it("schlägt die Restmenge vor und bucht mit Charge und ID", async () => {
    let body: unknown = null;
    linieMerken();
    basis([auftrag], mitCharge);
    charge("frei");
    server.use(
      http.post("*/api/v1/auftraege/:id/verbrauch", async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(mitCharge);
      }),
    );
    renderWith(<TerminalPage />, { role: "werker" });

    const dialog = await scannen();
    fireEvent.click(await within(dialog).findByRole("button", { name: "Verbrauch buchen" }));

    await waitFor(() =>
      expect(body).toMatchObject({
        lot_id: "77777777-7777-7777-7777-777777777777",
        menge: "100",
      }),
    );
    expect(body).toHaveProperty("id");
  });

  it.each([
    ["2000", "2000"],
    ["2027.027", "2027.027"],
  ])("bucht den Vorschlag %s in voller Höhe", async (soll, gebucht) => {
    let body: unknown = null;
    const gross = {
      ...mitCharge,
      chargen: { ...mitCharge.chargen, positionen: [{ ...paprika, soll }] },
    };
    linieMerken();
    basis([auftrag], gross);
    charge("frei", "5000");
    server.use(
      http.post("*/api/v1/auftraege/:id/verbrauch", async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(gross);
      }),
    );
    renderWith(<TerminalPage />, { role: "werker" });

    const dialog = await scannen();
    fireEvent.click(await within(dialog).findByRole("button", { name: "Verbrauch buchen" }));

    await waitFor(() => expect(body).toMatchObject({ menge: gebucht }));
  });

  it("sperrt das Beenden, solange Chargen fehlen", async () => {
    linieMerken();
    basis([auftrag], { ...mitCharge, offene_pflichtschritte: [] });
    renderWith(<TerminalPage />, { role: "werker" });

    fireEvent.click(await screen.findByRole("button", { name: "Auftrag beenden" }));
    const dialog = screen.getByRole("dialog");

    expect(within(dialog).getByRole("alert")).toHaveTextContent("200-1001");
    expect(within(dialog).getByRole("button", { name: "Auftrag beenden" })).toBeDisabled();
  });

  it("zeigt fällige Prüfungen und erfasst eine Fertigungsprüfung", async () => {
    const plan: Pruefplan = {
      id: "55555555-5555-5555-5555-555555555555",
      material_id: auftrag.material_id,
      material_nummer: auftrag.material_nummer,
      material_bezeichnung: auftrag.material_bezeichnung,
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
          stichprobe: 1,
        },
      ],
    };
    const stand: Pruefstand = {
      anlass: "fertigung",
      plan,
      pruefungen: [],
      faellig: 1,
      nio: false,
      auftrag_id: auftrag.id,
      lot_id: null,
    };
    let body: unknown = null;
    linieMerken();
    basis();
    server.use(
      http.get("*/api/v1/auftraege/:id/pruefungen", () => HttpResponse.json(stand)),
      http.post("*/api/v1/auftraege/:id/pruefungen", async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({ ...stand, faellig: 0 });
      }),
    );
    renderWith(<TerminalPage />, { role: "werker" });

    expect(await screen.findByText("🔍 Prüfung fällig")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Prüfung erfassen" }));
    const dialog = screen.getByRole("dialog", { name: "Prüfung erfassen" });
    fireEvent.change(within(dialog).getByLabelText("Feuchte Wert 1"), {
      target: { value: "5,2" },
    });
    fireEvent.click(within(dialog).getByRole("button", { name: /i. O. erfassen/ }));

    await waitFor(() =>
      expect(body).toMatchObject({
        merkmale: [{ name: "Feuchte", werte: ["5.2"] }],
        kommentar: "",
      }),
    );
    await waitFor(() => expect(screen.queryAllByText(/Prüfung fällig/)).toHaveLength(0));
  });
});
