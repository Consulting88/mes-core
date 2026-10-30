// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { fireEvent, screen, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it, vi } from "vitest";

import type { Rezeptur } from "../api/types";
import type { Role } from "../auth/me";
import { server } from "../test/server";
import { renderWith } from "../test/render";
import { RezepturEditor } from "./RezepturEditor";

const ID = "22222222-2222-2222-2222-222222222222";

function rezeptur(status: Rezeptur["status"]): Rezeptur {
  return {
    id: ID,
    material_id: "11111111-1111-1111-1111-111111111111",
    material_nummer: "100-4711",
    material_bezeichnung: "Gewürzmischung",
    version_nr: 4,
    bezeichnung: "Standard",
    ideal_leistung_je_h: null,
    status,
    freigegeben_am: null,
    version: 7,
    geaendert_am: "2026-10-27T08:00:00Z",
    inhalt: {
      schritte: [
        {
          bezeichnung: "Mischen",
          anweisung: "",
          quittierpflicht: true,
          sollparameter: [
            {
              name: "Dauer",
              sollwert: "12",
              einheit: "min",
              toleranz_min: "11",
              toleranz_max: "13",
            },
          ],
        },
      ],
      stueckliste: [
        {
          material_id: "11111111-1111-1111-1111-111111111111",
          rolle: "erzeugnis",
          menge: "59.2",
          schritt: null,
        },
      ],
    },
  };
}

function setup(status: Rezeptur["status"], role: Role) {
  server.use(
    http.get(`*/api/v1/rezepturen/${ID}`, () => HttpResponse.json(rezeptur(status))),
    http.get("*/api/v1/materialien", () =>
      HttpResponse.json({ items: [], total: 0, limit: 200, offset: 0 }),
    ),
  );
  renderWith(<RezepturEditor id={ID} onSelect={vi.fn()} />, { role });
}

describe("RezepturEditor", () => {
  it("zeigt Schritte, Sollparameter und Stückliste", async () => {
    setup("entwurf", "planer");

    expect(await screen.findByDisplayValue("Mischen")).toBeInTheDocument();
    expect(screen.getByDisplayValue("Dauer")).toBeInTheDocument();
    expect(screen.getByDisplayValue("59.2")).toBeInTheDocument();
  });

  it("Planer bearbeitet, darf aber nicht freigeben", async () => {
    setup("entwurf", "planer");

    await screen.findByDisplayValue("Mischen");
    expect(screen.getByRole("button", { name: "Speichern" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Freigeben" })).not.toBeInTheDocument();
  });

  it("Qualität gibt frei und sendet die Version als If-Match", async () => {
    let ifMatch: string | null = null;
    server.use(
      http.post(`*/api/v1/rezepturen/${ID}/freigeben`, ({ request }) => {
        ifMatch = request.headers.get("If-Match");
        return HttpResponse.json(rezeptur("freigegeben"));
      }),
    );
    setup("entwurf", "qualitaet");

    fireEvent.click(await screen.findByRole("button", { name: "Freigeben" }));

    await waitFor(() => expect(ifMatch).toBe('"7"'));
  });

  it("speichert die Idealleistung als Kopfdaten", async () => {
    let body: unknown = null;
    server.use(
      http.patch(`*/api/v1/rezepturen/${ID}`, async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({ ...rezeptur("entwurf"), ideal_leistung_je_h: "240.5" });
      }),
    );
    setup("entwurf", "planer");

    const feld = await screen.findByRole("textbox", { name: "Idealleistung je Stunde" });
    fireEvent.change(feld, { target: { value: "0" } });
    expect(screen.getByRole("alert")).toHaveTextContent("Zahl größer 0");
    fireEvent.change(feld, { target: { value: "240,5" } });
    fireEvent.click(screen.getByRole("button", { name: "Idealleistung speichern" }));

    await waitFor(() =>
      expect(body).toEqual({ bezeichnung: "Standard", ideal_leistung_je_h: "240.5" }),
    );
  });

  it("zeigt alle Freigabe-Mängel aus der API", async () => {
    server.use(
      http.post(`*/api/v1/rezepturen/${ID}/freigeben`, () =>
        HttpResponse.json(
          {
            title: "Freigabe nicht möglich",
            status: 409,
            detail: "2 Mängel",
            errors: [
              { feld: "inhalt", meldung: "Mindestens ein Arbeitsschritt ist erforderlich" },
              { feld: "inhalt", meldung: "Erzeugnis fehlt" },
            ],
          },
          { status: 409 },
        ),
      ),
    );
    setup("entwurf", "qualitaet");

    fireEvent.click(await screen.findByRole("button", { name: "Freigeben" }));

    expect(await screen.findByText("Freigabe nicht möglich")).toBeInTheDocument();
    expect(screen.getByText("Erzeugnis fehlt")).toBeInTheDocument();
  });

  it("freigegebene Version ist schreibgeschützt und bietet „Neue Version“", async () => {
    setup("freigegeben", "admin");

    expect(await screen.findByDisplayValue("Mischen")).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Speichern" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Neue Version" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Archivieren" })).toBeInTheDocument();
  });
});
