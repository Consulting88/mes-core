// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { AnlagenImportBericht, Equipment } from "../api/types";
import { server } from "../test/server";
import { renderWith } from "../test/render";
import { AnlagenTab } from "./AnlagenTab";

const werk: Equipment = {
  id: "11111111-1111-1111-1111-111111111111",
  parent_id: null,
  typ: "werk",
  kennung: "werk1",
  bezeichnung: "Werk Süd",
  uns_pfad: "werk1",
  aktiv: true,
  version: 1,
  erstellt_am: "2026-12-20T08:00:00Z",
  geaendert_am: "2026-12-20T08:00:00Z",
};

const vorschau: AnlagenImportBericht = {
  probelauf: true,
  zaehler: { angelegt: 1, aktualisiert: 0, unveraendert: 1, uebersprungen: 0, fehler: 1 },
  zeilen: [
    {
      zeile: 2,
      kennung: "werk1",
      uns_pfad: "werk1",
      ergebnis: "unveraendert",
      meldung: "Schon vorhanden",
    },
    { zeile: 3, kennung: "halle", uns_pfad: "werk1/halle", ergebnis: "angelegt", meldung: "" },
    {
      zeile: 4,
      kennung: "linie1",
      uns_pfad: null,
      ergebnis: "fehler",
      meldung: "Übergeordnete Einheit hale ist unbekannt",
    },
  ],
};

/** Der Bestand wächst erst mit der Übernahme. */
function backend(antwort: AnlagenImportBericht = vorschau) {
  const aufrufe: string[] = [];
  let bestand = [werk];
  server.use(
    http.get("*/api/v1/equipment", () => HttpResponse.json(bestand)),
    http.get("*/api/v1/edge", () => HttpResponse.json([])),
    http.post("*/api/v1/equipment/import/csv", ({ request }) => {
      const probelauf = new URL(request.url).searchParams.get("probelauf");
      aufrufe.push(String(probelauf));
      if (probelauf === "false") {
        bestand = [
          werk,
          {
            ...werk,
            id: "22222222-2222-2222-2222-222222222222",
            parent_id: werk.id,
            typ: "bereich",
            kennung: "halle",
            bezeichnung: "Neue Halle",
            uns_pfad: "werk1/halle",
          },
        ];
      }
      return HttpResponse.json({ ...antwort, probelauf: probelauf === "true" });
    }),
  );
  return aufrufe;
}

async function oeffnen() {
  fireEvent.click(await screen.findByRole("button", { name: "CSV importieren" }));
  return screen.getByRole("dialog", { name: "Anlagen aus CSV importieren" });
}

function waehleDatei(dialog: HTMLElement) {
  const datei = new File(["Ebene;Kennung;Bezeichnung;Übergeordnet\n"], "anlagen.csv");
  fireEvent.change(within(dialog).getByLabelText("CSV-Datei"), { target: { files: [datei] } });
}

describe("Anlagenimport", () => {
  afterEach(() => vi.restoreAllMocks());

  it("zeigt die Vorschau, übernimmt danach und aktualisiert den Baum", async () => {
    const aufrufe = backend();
    renderWith(<AnlagenTab />, { role: "planer" });
    const dialog = await oeffnen();

    waehleDatei(dialog);

    expect(
      await within(dialog).findByText("Übergeordnete Einheit hale ist unbekannt"),
    ).toBeInTheDocument();
    const zeilen = within(dialog).getAllByRole("row").slice(1);
    expect(zeilen.map((z) => z.textContent)).toEqual([
      "2werk1unverändertSchon vorhanden",
      "3werk1/halleneu",
      "4linie1FehlerÜbergeordnete Einheit hale ist unbekannt",
    ]);
    expect(aufrufe).toEqual(["true"]);
    expect(screen.queryByText("Neue Halle")).not.toBeInTheDocument();

    fireEvent.click(within(dialog).getByRole("button", { name: "1 Anlagen übernehmen" }));

    expect(await within(dialog).findByText("Ergebnis:")).toBeInTheDocument();
    expect(await screen.findByText("Neue Halle")).toBeInTheDocument();
    expect(aufrufe).toEqual(["true", "false"]);
  });

  it("sperrt die Übernahme, wenn nichts anzulegen ist", async () => {
    backend({ ...vorschau, zaehler: { ...vorschau.zaehler, angelegt: 0 } });
    renderWith(<AnlagenTab />, { role: "planer" });
    const dialog = await oeffnen();
    waehleDatei(dialog);

    await within(dialog).findByText("Vorschau:");

    expect(within(dialog).getByRole("button", { name: "0 Anlagen übernehmen" })).toBeDisabled();
  });

  it("zeigt eine Ablehnung und verwirft sie mit der nächsten Datei", async () => {
    backend();
    renderWith(<AnlagenTab />, { role: "planer" });
    const dialog = await oeffnen();
    waehleDatei(dialog);
    const uebernehmen = await within(dialog).findByRole("button", { name: "1 Anlagen übernehmen" });
    await within(dialog).findByText("Vorschau:");
    server.use(
      http.post(
        "*/api/v1/equipment/import/csv",
        () =>
          HttpResponse.json(
            { title: "Abgelehnt von Plugin x", status: 422, detail: "Nicht erlaubt" },
            { status: 422 },
          ),
        { once: true },
      ),
    );
    fireEvent.click(uebernehmen);

    expect(await within(dialog).findByRole("alert")).toHaveTextContent("Nicht erlaubt");
    expect(within(dialog).queryByText("Ergebnis:")).not.toBeInTheDocument();

    fireEvent.click(within(dialog).getByLabelText("CSV-Datei"));
    await waitFor(() => expect(within(dialog).queryByRole("alert")).not.toBeInTheDocument());
    expect(within(dialog).queryByText("Vorschau:")).not.toBeInTheDocument();
    waehleDatei(dialog);
    expect(await within(dialog).findByText("Vorschau:")).toBeInTheDocument();
  });

  it("bietet eine Vorlage an", async () => {
    backend();
    server.use(
      http.get("*/api/v1/equipment/import/vorlage", () => new HttpResponse("Ebene;Kennung\r\n")),
    );
    Object.assign(URL, { createObjectURL: () => "blob:x", revokeObjectURL: vi.fn() });
    const klick = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    renderWith(<AnlagenTab />, { role: "planer" });
    const dialog = await oeffnen();

    fireEvent.click(within(dialog).getByRole("button", { name: /Vorlage/ }));

    await waitFor(() => expect(klick).toHaveBeenCalledOnce());
    expect((klick.mock.contexts[0] as HTMLAnchorElement).download).toBe("anlagen-vorlage.csv");
  });

  it("ist nur mit Pflegerecht erreichbar", async () => {
    backend();
    renderWith(<AnlagenTab />, { role: "werker" });

    await screen.findByText("Werk Süd");
    expect(screen.queryByRole("button", { name: "CSV importieren" })).not.toBeInTheDocument();
  });
});
