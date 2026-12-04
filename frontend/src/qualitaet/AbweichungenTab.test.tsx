// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";

import type { Abweichung } from "../api/types";
import { renderWith } from "../test/render";
import { server } from "../test/server";
import { AbweichungMelden } from "./AbweichungMelden";
import { AbweichungenTab } from "./AbweichungenTab";

function abweichung(teil: Partial<Abweichung> = {}): Abweichung {
  return {
    id: "a1",
    nummer: "ABW-2026-0007",
    titel: "Schritt 2 außerhalb der Toleranz: Temperatur",
    beschreibung: "Heizung überschwingt\n\nTemperatur: 85 (Toleranz 70 – 80 °C)",
    quelle: "sollwert",
    status: "offen",
    klasse: null,
    job_order_id: "o1",
    erp_nr: "4500123987",
    lot_id: null,
    chargennr: null,
    equipment_id: "e1",
    equipment: "Mischlinie 1",
    pruefung_id: null,
    schritt: 2,
    gemeldet_von: "demo-werker",
    erstellt_am: "2026-12-04T09:15:00Z",
    ursache: "",
    massnahme: "",
    abgeschlossen_von: null,
    abgeschlossen_am: null,
    version: 1,
    ...teil,
  };
}

describe("AbweichungenTab", () => {
  it("listet offene Abweichungen mit Bezug, Klasse und Status", async () => {
    let query = new URLSearchParams();
    server.use(
      http.get("*/api/v1/abweichungen", ({ request }) => {
        query = new URL(request.url).searchParams;
        return HttpResponse.json({ items: [abweichung()], total: 1, limit: 50, offset: 0 });
      }),
    );
    renderWith(<AbweichungenTab />, { role: "qualitaet" });

    const tabelle = await screen.findByRole("table");
    expect(await within(tabelle).findByText("ABW-2026-0007")).toBeInTheDocument();
    expect(within(tabelle).getByText("Auftrag 4500123987 · Schritt 2 · Mischlinie 1"));
    expect(within(tabelle).getByText("nicht bewertet")).toBeInTheDocument();
    expect(within(tabelle).getByText("offen")).toBeInTheDocument();
    expect(within(tabelle).getByText("Sollwert · demo-werker")).toBeInTheDocument();
    expect(query.get("offen")).toBe("true");
  });

  it("Qualität bewertet und schließt ab", async () => {
    let a = abweichung();
    let abschluss: unknown = null;
    let ifMatch: string | null = null;
    server.use(
      http.get("*/api/v1/abweichungen", () =>
        HttpResponse.json({ items: [a], total: 1, limit: 50, offset: 0 }),
      ),
      http.get("*/api/v1/abweichungen/a1", () => HttpResponse.json(a)),
      http.post("*/api/v1/abweichungen/a1/abschluss", async ({ request }) => {
        abschluss = await request.json();
        ifMatch = request.headers.get("If-Match");
        a = abweichung({
          ...(abschluss as Partial<Abweichung>),
          status: "abgeschlossen",
          abgeschlossen_von: "demo-qualitaet",
          abgeschlossen_am: "2026-12-04T10:00:00Z",
          version: 2,
        });
        return HttpResponse.json(a);
      }),
    );
    renderWith(<AbweichungenTab />, { role: "qualitaet" });

    fireEvent.click(await screen.findByRole("button", { name: "ABW-2026-0007" }));
    const panel = await screen.findByRole("dialog", { name: "Abweichung ABW-2026-0007" });
    expect(within(panel).getByText(/Temperatur: 85/)).toBeInTheDocument();
    const schliessen = within(panel).getByRole("button", { name: "Abschließen" });
    expect(schliessen).toBeDisabled();

    fireEvent.change(within(panel).getByLabelText("Klasse"), { target: { value: "bedeutend" } });
    fireEvent.change(within(panel).getByLabelText("Ursache"), {
      target: { value: "Regler falsch parametriert" },
    });
    fireEvent.change(within(panel).getByLabelText("Maßnahme"), {
      target: { value: "Regler neu eingestellt" },
    });
    fireEvent.click(schliessen);

    await waitFor(() =>
      expect(abschluss).toEqual({
        klasse: "bedeutend",
        ursache: "Regler falsch parametriert",
        massnahme: "Regler neu eingestellt",
      }),
    );
    expect(ifMatch).toBe('"1"');
    expect(await within(panel).findByText(/Abgeschlossen von demo-qualitaet/)).toBeInTheDocument();
    expect(within(panel).queryByRole("button", { name: "Abschließen" })).toBeNull();
  });

  it("Planer sieht die Bewertung nur lesend", async () => {
    const a = abweichung({ status: "in_bearbeitung", klasse: "gering", ursache: "Bedienfehler" });
    server.use(
      http.get("*/api/v1/abweichungen", () =>
        HttpResponse.json({ items: [a], total: 1, limit: 50, offset: 0 }),
      ),
      http.get("*/api/v1/abweichungen/a1", () => HttpResponse.json(a)),
    );
    renderWith(<AbweichungenTab />, { role: "planer" });

    fireEvent.click(await screen.findByRole("button", { name: "ABW-2026-0007" }));
    const panel = await screen.findByRole("dialog", { name: "Abweichung ABW-2026-0007" });
    expect(within(panel).getByText("Bedienfehler")).toBeInTheDocument();
    expect(within(panel).queryByRole("button", { name: "Abschließen" })).toBeNull();
  });
});

describe("AbweichungMelden", () => {
  it("meldet mit Bezug und einer festen ID", async () => {
    const bodies: { id: string; titel: string; job_order_id?: string }[] = [];
    server.use(
      http.post("*/api/v1/abweichungen", async ({ request }) => {
        bodies.push((await request.json()) as (typeof bodies)[number]);
        return HttpResponse.json(abweichung({ quelle: "manuell" }), { status: 201 });
      }),
    );
    let gemeldet: Abweichung | null = null;
    renderWith(
      <AbweichungMelden
        bezug={{ job_order_id: "o1" }}
        onGemeldet={(a) => (gemeldet = a)}
        onAbbrechen={() => undefined}
      />,
      { role: "werker" },
    );

    const melden = screen.getByRole("button", { name: "Abweichung melden" });
    expect(melden).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Was weicht ab?"), {
      target: { value: "Mischer verliert Öl" },
    });
    fireEvent.change(screen.getByLabelText("Beschreibung"), {
      target: { value: "Tropfen an der Welle" },
    });
    fireEvent.click(melden);

    await waitFor(() => expect(gemeldet).not.toBeNull());
    const [body] = bodies;
    expect(body).toMatchObject({
      titel: "Mischer verliert Öl",
      beschreibung: "Tropfen an der Welle",
      job_order_id: "o1",
    });
    expect(body?.id).toMatch(/^[0-9a-f-]{36}$/);
  });
});
