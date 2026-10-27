// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";

import type { Material } from "../api/types";
import { server } from "../test/server";
import { renderWith } from "../test/render";
import { MaterialienTab } from "./MaterialienTab";

const paprika: Material = {
  id: "11111111-1111-1111-1111-111111111111",
  nummer: "200-1001",
  bezeichnung: "Paprika edelsüß",
  einheit: "kg",
  chargenpflichtig: true,
  aktiv: true,
  version: 3,
  erstellt_am: "2026-10-27T08:00:00Z",
  geaendert_am: "2026-10-27T08:00:00Z",
};

function listing(items: Material[]) {
  return http.get("*/api/v1/materialien", () =>
    HttpResponse.json({ items, total: items.length, limit: 25, offset: 0 }),
  );
}

describe("MaterialienTab", () => {
  it("listet Materialien", async () => {
    server.use(listing([paprika]));
    renderWith(<MaterialienTab />);

    expect(await screen.findByText("200-1001")).toBeInTheDocument();
    expect(screen.getByText("Paprika edelsüß")).toBeInTheDocument();
  });

  it("blendet Bearbeiten für Leser ohne Pflegerecht aus", async () => {
    server.use(listing([paprika]));
    renderWith(<MaterialienTab />, { role: "qualitaet" });

    await screen.findByText("200-1001");
    expect(screen.queryByRole("button", { name: "Bearbeiten" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Neues Material" })).not.toBeInTheDocument();
  });

  it("legt ein Material an", async () => {
    let posted: unknown = null;
    server.use(
      listing([]),
      http.post("*/api/v1/materialien", async ({ request }) => {
        posted = await request.json();
        return HttpResponse.json({ ...paprika, version: 1 }, { status: 201 });
      }),
    );
    renderWith(<MaterialienTab />, { role: "planer" });

    fireEvent.click(await screen.findByRole("button", { name: "Neues Material" }));
    const panel = screen.getByRole("dialog");
    fireEvent.change(within(panel).getByLabelText("Materialnummer"), {
      target: { value: "200-1001" },
    });
    fireEvent.change(within(panel).getByLabelText("Bezeichnung"), { target: { value: "Paprika" } });
    fireEvent.click(within(panel).getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(posted).toEqual({
      nummer: "200-1001",
      bezeichnung: "Paprika",
      einheit: "kg",
      chargenpflichtig: false,
    });
  });

  it("zeigt Feldfehler der API am Feld", async () => {
    server.use(
      listing([]),
      http.post("*/api/v1/materialien", () =>
        HttpResponse.json(
          {
            title: "Ungültige Eingabe",
            status: 422,
            errors: [{ feld: "einheit", meldung: "Einheit unbekannt" }],
          },
          { status: 422, headers: { "Content-Type": "application/problem+json" } },
        ),
      ),
    );
    renderWith(<MaterialienTab />, { role: "planer" });

    fireEvent.click(await screen.findByRole("button", { name: "Neues Material" }));
    const panel = screen.getByRole("dialog");
    fireEvent.change(within(panel).getByLabelText("Materialnummer"), { target: { value: "1" } });
    fireEvent.change(within(panel).getByLabelText("Bezeichnung"), { target: { value: "x" } });
    fireEvent.click(within(panel).getByRole("button", { name: "Speichern" }));

    expect(await within(panel).findByText("Einheit unbekannt")).toBeInTheDocument();
  });

  it("sendet beim Ändern die gelesene Version als If-Match und meldet Konflikte", async () => {
    let ifMatch: string | null = null;
    server.use(
      listing([paprika]),
      http.patch("*/api/v1/materialien/:id", ({ request }) => {
        ifMatch = request.headers.get("If-Match");
        return HttpResponse.json(
          { title: "Zwischenzeitlich geändert", status: 412, detail: "Bitte neu laden." },
          { status: 412 },
        );
      }),
    );
    renderWith(<MaterialienTab />, { role: "planer" });

    fireEvent.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    const panel = screen.getByRole("dialog");
    expect(within(panel).getByLabelText("Materialnummer")).toBeDisabled();
    fireEvent.change(within(panel).getByLabelText("Bezeichnung"), { target: { value: "Neu" } });
    fireEvent.click(within(panel).getByRole("button", { name: "Speichern" }));

    expect(await within(panel).findByRole("button", { name: "Neu laden" })).toBeInTheDocument();
    expect(ifMatch).toBe('"3"');
  });
});
