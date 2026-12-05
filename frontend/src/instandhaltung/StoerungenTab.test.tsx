// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";

import type { Stoermeldung } from "../api/types";
import { renderWith } from "../test/render";
import { server } from "../test/server";
import { StoerungenTab } from "./StoerungenTab";

function meldung(teil: Partial<Stoermeldung> = {}): Stoermeldung {
  return {
    id: "s1",
    nummer: "STM-2026-0004",
    equipment_id: "m1",
    equipment: "Mischer 1",
    equipment_typ: "maschine",
    uns_pfad: "werk1/mischerei/linie1/mischer1",
    titel: "Rührwerk blockiert",
    beschreibung: "Motor brummt",
    status: "offen",
    job_order_id: "o1",
    erp_nr: "4500123987",
    stillstand_id: "st1",
    stillstand_grund: "Technische Störung",
    stillstand_beginn: "2026-12-05T07:10:00Z",
    stillstand_ende: null,
    gemeldet_von: "demo-werker",
    erstellt_am: "2026-12-05T07:12:00Z",
    angenommen_von: null,
    angenommen_am: null,
    behoben_von: null,
    behoben_am: null,
    massnahme: "",
    version: 1,
    ...teil,
  };
}

describe("StoerungenTab", () => {
  it("listet offene Störungen mit Stillstand und Auftrag", async () => {
    let query = new URLSearchParams();
    server.use(
      http.get("*/api/v1/stoermeldungen", ({ request }) => {
        query = new URL(request.url).searchParams;
        return HttpResponse.json({ items: [meldung()], total: 1, limit: 50, offset: 0 });
      }),
    );
    renderWith(<StoerungenTab />, { role: "instandhaltung" });

    const tabelle = await screen.findByRole("table");
    expect(await within(tabelle).findByText("STM-2026-0004")).toBeInTheDocument();
    expect(within(tabelle).getByText(/Stillstand „Technische Störung“ seit/)).toBeInTheDocument();
    expect(within(tabelle).getByText("demo-werker · Auftrag 4500123987")).toBeInTheDocument();
    expect(query.get("offen")).toBe("true");
  });

  it("Instandhaltung nimmt an und meldet behoben", async () => {
    let m = meldung();
    const ifMatch: (string | null)[] = [];
    let behebung: unknown = null;
    server.use(
      http.get("*/api/v1/stoermeldungen", () =>
        HttpResponse.json({ items: [m], total: 1, limit: 50, offset: 0 }),
      ),
      http.get("*/api/v1/stoermeldungen/s1", () => HttpResponse.json(m)),
      http.post("*/api/v1/stoermeldungen/s1/annahme", ({ request }) => {
        ifMatch.push(request.headers.get("If-Match"));
        m = meldung({
          status: "in_arbeit",
          angenommen_von: "anna.instand",
          angenommen_am: "2026-12-05T07:20:00Z",
          version: 2,
        });
        return HttpResponse.json(m);
      }),
      http.post("*/api/v1/stoermeldungen/s1/behebung", async ({ request }) => {
        ifMatch.push(request.headers.get("If-Match"));
        behebung = await request.json();
        m = { ...m, status: "behoben", massnahme: "Lager getauscht", version: 3 };
        return HttpResponse.json(m);
      }),
    );
    renderWith(<StoerungenTab />, { role: "instandhaltung" });

    fireEvent.click(await screen.findByRole("button", { name: "STM-2026-0004" }));
    const panel = await screen.findByRole("dialog", { name: "Störmeldung STM-2026-0004" });
    fireEvent.click(within(panel).getByRole("button", { name: "Annehmen" }));
    expect(await within(panel).findByText(/Angenommen von anna.instand/)).toBeInTheDocument();
    expect(within(panel).queryByRole("button", { name: "Annehmen" })).toBeNull();

    const beheben = within(panel).getByRole("button", { name: "Als behoben melden" });
    expect(beheben).toBeDisabled();
    fireEvent.change(within(panel).getByLabelText("Maßnahme"), {
      target: { value: "Lager getauscht" },
    });
    fireEvent.click(beheben);
    await waitFor(() => expect(behebung).toEqual({ massnahme: "Lager getauscht" }));
    expect(ifMatch).toEqual(['"1"', '"2"']);
    expect(await within(panel).findByText("Lager getauscht")).toBeInTheDocument();
  });
});
