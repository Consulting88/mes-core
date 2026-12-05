// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";

import type { Equipment, Wartungsplan } from "../api/types";
import { renderWith } from "../test/render";
import { server } from "../test/server";
import { WartungTab } from "./WartungTab";

function plan(teil: Partial<Wartungsplan> = {}): Wartungsplan {
  return {
    id: "w1",
    equipment_id: "m1",
    equipment: "Mischer 1",
    equipment_typ: "maschine",
    uns_pfad: "werk1/mischerei/linie1/mischer1",
    bezeichnung: "Getriebeöl wechseln",
    anweisung: "Öl ablassen, Filter tauschen",
    intervall_art: "stueckzahl",
    intervall: "5000",
    vorwarnung: "500",
    aktiv: true,
    letzte_wartung: "2026-11-01T06:00:00Z",
    stand: "5200",
    rest: "-200",
    faelligkeit: "faellig",
    faellig_am: null,
    version: 2,
    ...teil,
  };
}

const zeitplan = plan({
  id: "w2",
  bezeichnung: "Sichtprüfung Riemen",
  intervall_art: "tage",
  intervall: "30",
  vorwarnung: "3",
  stand: "28",
  rest: "2",
  faelligkeit: "bald",
  faellig_am: "2026-12-07T06:00:00Z",
});

const orte: Equipment[] = [
  {
    id: "l1",
    parent_id: "b1",
    typ: "linie",
    kennung: "linie1",
    bezeichnung: "Mischlinie 1",
    uns_pfad: "werk1/mischerei/linie1",
    aktiv: true,
    version: 1,
  } as Equipment,
];

describe("WartungTab", () => {
  it("zeigt Fälligkeit, Stand und Rest bzw. Datum", async () => {
    server.use(http.get("*/api/v1/wartungsplaene", () => HttpResponse.json([plan(), zeitplan])));
    renderWith(<WartungTab />, { role: "instandhaltung" });

    const tabelle = await screen.findByRole("table");
    await within(tabelle).findByText("Getriebeöl wechseln");
    const [, oel, riemen] = within(tabelle).getAllByRole("row");
    expect(oel).toHaveTextContent("fällig");
    expect(oel).toHaveTextContent("5.200 Einh. / 5.000 Einh.");
    expect(oel).toHaveTextContent("200 Einh. drüber");
    expect(riemen).toHaveTextContent("bald fällig");
    expect(riemen).toHaveTextContent("28 Tage / 30 Tage");
    expect(riemen).toHaveTextContent(/fällig 07\.12\.26/);
  });

  it("quittiert eine Wartung mit Kommentar und zeigt die Historie", async () => {
    let body: unknown = null;
    server.use(
      http.get("*/api/v1/wartungsplaene", () => HttpResponse.json([plan()])),
      http.get("*/api/v1/wartungsplaene/w1/durchfuehrungen", () =>
        HttpResponse.json({
          items: [
            {
              id: "d0",
              wartungsplan_id: "w1",
              zeitpunkt: "2026-11-01T06:00:00Z",
              benutzer: "anna.instand",
              kommentar: "Öl war hell",
              stand: "4900",
              faelligkeit: "bald",
            },
          ],
          total: 1,
          limit: 10,
          offset: 0,
        }),
      ),
      http.post("*/api/v1/wartungsplaene/w1/durchfuehrungen", async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({}, { status: 201 });
      }),
    );
    renderWith(<WartungTab />, { role: "instandhaltung" });

    fireEvent.click(
      await screen.findByRole("button", { name: "Durchführen: Getriebeöl wechseln" }),
    );
    const panel = await screen.findByRole("dialog", { name: "Getriebeöl wechseln" });
    expect(within(panel).getByText("Öl ablassen, Filter tauschen")).toBeInTheDocument();
    expect(await within(panel).findByText("Öl war hell")).toBeInTheDocument();
    fireEvent.change(within(panel).getByLabelText("Kommentar"), {
      target: { value: "Filter verschmutzt" },
    });
    fireEvent.click(within(panel).getByRole("button", { name: "Wartung quittieren" }));

    expect(await screen.findByRole("status")).toHaveTextContent("Wartung quittiert");
    expect(body).toMatchObject({ kommentar: "Filter verschmutzt" });
    expect((body as { id: string }).id).toMatch(/^[0-9a-f-]{36}$/);
  });

  it("legt einen Wartungsplan an (Dezimalkomma, letzte Wartung)", async () => {
    let body: Record<string, unknown> = {};
    server.use(
      http.get("*/api/v1/wartungsplaene", () => HttpResponse.json([])),
      http.get("*/api/v1/equipment", () => HttpResponse.json(orte)),
      http.post("*/api/v1/wartungsplaene", async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(plan(), { status: 201 });
      }),
    );
    renderWith(<WartungTab />, { role: "instandhaltung" });

    fireEvent.click(await screen.findByRole("button", { name: "Neuer Wartungsplan" }));
    const panel = await screen.findByRole("dialog", { name: "Neuer Wartungsplan" });
    await within(panel).findByRole("option", { name: /Mischlinie 1/ });
    fireEvent.change(within(panel).getByLabelText("Linie/Maschine"), { target: { value: "l1" } });
    fireEvent.change(within(panel).getByLabelText("Bezeichnung"), {
      target: { value: "Schmieren" },
    });
    fireEvent.change(within(panel).getByLabelText("Zählt nach"), {
      target: { value: "betriebsstunden" },
    });
    fireEvent.change(within(panel).getByLabelText("Intervall"), { target: { value: "250,5" } });
    fireEvent.change(within(panel).getByLabelText("Vorwarnung"), { target: { value: "20" } });
    fireEvent.click(within(panel).getByRole("button", { name: "Anlegen" }));

    await waitFor(() =>
      expect(body).toMatchObject({
        equipment_id: "l1",
        bezeichnung: "Schmieren",
        intervall_art: "betriebsstunden",
        intervall: "250.5",
        vorwarnung: "20",
        letzte_wartung: null,
      }),
    );
  });

  it("Werker sieht keine Aktionen", async () => {
    server.use(http.get("*/api/v1/wartungsplaene", () => HttpResponse.json([plan()])));
    renderWith(<WartungTab />, { role: "werker" });
    await screen.findByText("Getriebeöl wechseln");
    expect(screen.queryByRole("button", { name: /Durchführen/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "Neuer Wartungsplan" })).toBeNull();
  });
});
