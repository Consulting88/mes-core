// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";

import type { OeeAuswertung, OeeFenster, OeeKennzahlen, OeeLinie, OeePareto } from "../api/types";
import { server } from "../test/server";
import { renderWith } from "../test/render";
import { DashboardPage } from "./DashboardPage";

function kennzahlen(teil: Partial<OeeKennzahlen> = {}): OeeKennzahlen {
  return {
    verfuegbarkeit: 0.9,
    leistung: 0.8,
    qualitaet: 0.95,
    oee: 0.684,
    fenster_s: 28800,
    belegt_s: 27000,
    belegungszeit_s: 25200,
    laufzeit_s: 22680,
    geplanter_stillstand_s: 1800,
    ungeplanter_stillstand_s: 2520,
    ohne_auftrag_s: 1800,
    gutmenge: "1140",
    ausschuss: "60",
    hinweise: [],
    ...teil,
  };
}

function fenster(name: string, datum: string, oee: number | null): OeeFenster {
  return {
    ...kennzahlen({ oee }),
    name,
    datum,
    beginn: `${datum}T05:00:00Z`,
    ende: `${datum}T13:00:00Z`,
  };
}

function linie(teil: Partial<OeeLinie>): OeeLinie {
  return {
    equipment_id: "11111111-1111-1111-1111-111111111111",
    uns_pfad: "werk1/mischerei/linie1",
    bezeichnung: "Mischlinie 1",
    status: {
      auftrag_id: "a1",
      erp_nr: "4500123987",
      material: "Gewürzmischung Paprika",
      status: "unterbrochen",
      stillstand_grund: "Materialmangel",
      stillstand_seit: "2026-10-30T09:15:00Z",
    },
    gesamt: kennzahlen(),
    fenster: [fenster("Früh", "2026-10-29", 0.72), fenster("Spät", "2026-10-29", 0.61)],
    ...teil,
  };
}

const montage = linie({
  equipment_id: "22222222-2222-2222-2222-222222222222",
  uns_pfad: "werk1/montage/linie-a",
  bezeichnung: "Montagelinie A",
  status: {
    auftrag_id: null,
    erp_nr: null,
    material: null,
    status: null,
    stillstand_grund: null,
    stillstand_seit: null,
  },
  gesamt: kennzahlen({
    oee: null,
    leistung: null,
    hinweise: ["ideal_leistung_fehlt"],
  }),
  fenster: [],
});

function basis(zeitraeume: string[] = []) {
  server.use(
    http.get("*/api/v1/schichten", () =>
      HttpResponse.json({
        zeitzone: "Europe/Berlin",
        schichten: [],
        aktuell: { name: "Früh", datum: "2026-10-30", beginn: "", ende: "" },
      }),
    ),
    http.get("*/api/v1/oee", ({ request }) => {
      zeitraeume.push(new URL(request.url).searchParams.get("zeitraum") ?? "");
      const body: OeeAuswertung = {
        von: "2026-10-30T05:00:00Z",
        bis: "2026-10-30T13:00:00Z",
        jetzt: "2026-10-30T10:00:00Z",
        gruppierung: "schicht",
        linien: [linie({}), montage],
      };
      return HttpResponse.json(body);
    }),
    http.get("*/api/v1/oee/pareto", () => {
      const body: OeePareto = {
        von: "2026-10-30T05:00:00Z",
        bis: "2026-10-30T13:00:00Z",
        eintraege: [
          {
            grund_code: "STOERUNG",
            grund_bezeichnung: "Technische Störung",
            dauer_s: 3000,
            anzahl: 2,
            anteil: 0.6,
            kumuliert: 0.6,
          },
          {
            grund_code: "MATERIAL",
            grund_bezeichnung: "Materialmangel",
            dauer_s: 2000,
            anzahl: 1,
            anteil: 0.4,
            kumuliert: 1,
          },
        ],
      };
      return HttpResponse.json(body);
    }),
  );
}

describe("DashboardPage", () => {
  it("zeigt je Linie OEE, Faktoren und Status", async () => {
    basis();
    renderWith(<DashboardPage />, { role: "werker" });

    const kachel = (await screen.findByRole("heading", { name: "Mischlinie 1" })).closest("div")
      ?.parentElement?.parentElement as HTMLElement;
    expect(within(kachel).getByTestId("oee-wert")).toHaveTextContent("68");
    expect(within(kachel).getByText("Mittel")).toBeInTheDocument();
    expect(within(kachel).getByText("Unterbrochen")).toBeInTheDocument();
    expect(within(kachel).getByRole("meter", { name: "Verfügbarkeit" })).toHaveAttribute(
      "aria-valuenow",
      "90",
    );
    expect(screen.getByText(/Schicht Früh/)).toBeInTheDocument();
  });

  it("weist auf fehlende Idealleistung hin und zeigt dann keine OEE", async () => {
    basis();
    renderWith(<DashboardPage />, { role: "werker" });

    expect(await screen.findByText(/Idealleistung an der Rezeptur fehlt/)).toBeInTheDocument();
    expect(screen.getByText("Kein Auftrag")).toBeInTheDocument();
    expect(screen.getAllByTestId("oee-wert")[1]).toHaveTextContent("—");
  });

  it("zeigt Verlauf je Schicht und Pareto, auch als Tabelle", async () => {
    basis();
    renderWith(<DashboardPage />, { role: "werker" });

    expect(await screen.findAllByTestId("verlauf-saeule")).toHaveLength(2);
    expect(screen.getByRole("heading", { name: /OEE-Verlauf · Mischlinie 1/ })).toBeInTheDocument();
    const pareto = await screen.findByRole("list", { name: /Stillstands-Pareto/ });
    const zeilen = within(pareto).getAllByRole("listitem");
    expect(zeilen[0]).toHaveTextContent("Technische Störung");
    expect(zeilen[0]).toHaveTextContent("50 min");

    fireEvent.click(screen.getByRole("button", { name: "Als Tabelle" }));
    const tabelle = screen.getByRole("table");
    expect(within(tabelle).getAllByRole("row")).toHaveLength(3);
    expect(within(tabelle).getByText("100 %")).toBeInTheDocument();
  });

  it("wechselt den Zeitraum", async () => {
    const zeitraeume: string[] = [];
    basis(zeitraeume);
    renderWith(<DashboardPage />, { role: "werker" });
    await screen.findByRole("heading", { name: "Mischlinie 1" });

    fireEvent.click(screen.getByRole("button", { name: "Letzte 7 Tage" }));

    await waitFor(() => expect(zeitraeume).toContain("7tage"));
    expect(zeitraeume[0]).toBe("schicht");
    expect(screen.getByRole("button", { name: "Letzte 7 Tage" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
  });

  it("filtert auf eine Linie", async () => {
    basis();
    renderWith(<DashboardPage />, { role: "werker" });
    await screen.findByRole("heading", { name: "Montagelinie A" });

    fireEvent.change(screen.getByRole("combobox", { name: "Linie" }), {
      target: { value: montage.equipment_id },
    });

    expect(screen.queryByRole("heading", { name: "Mischlinie 1" })).toBeNull();
    expect(screen.getByText("Im Zeitraum lief kein Auftrag.")).toBeInTheDocument();
  });
});
