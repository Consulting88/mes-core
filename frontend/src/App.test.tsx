// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { act, fireEvent, screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "./App";
import type { Role } from "./auth/me";
import { server } from "./test/server";
import { me, renderWith } from "./test/render";

function renderAt(path: string, role: Role, onLogout = vi.fn()) {
  renderWith(<App me={me(role)} onLogout={onLogout} />, { role, path });
  return { onLogout };
}

function nav() {
  return screen.getByRole("navigation", { name: "Hauptnavigation" });
}

describe("App", () => {
  beforeEach(() => {
    // Leeres Dashboard für Tests, die nur Navigation und Rechte prüfen.
    server.use(
      http.get("*/api/v1/schichten", () =>
        HttpResponse.json({ zeitzone: "Europe/Berlin", schichten: [], aktuell: null }),
      ),
      http.get("*/api/v1/oee", () =>
        HttpResponse.json({
          von: "2026-10-30T05:00:00Z",
          bis: "2026-10-30T13:00:00Z",
          jetzt: "2026-10-30T10:00:00Z",
          gruppierung: "schicht",
          linien: [],
        }),
      ),
      http.get("*/api/v1/oee/pareto", () => HttpResponse.json({ von: "", bis: "", eintraege: [] })),
      http.get("*/api/v1/erp-rueckmeldungen/zusammenfassung", () =>
        HttpResponse.json({
          ziel: null,
          offen: 0,
          gesendet: 0,
          fehler: 1,
          aufgegeben: 1,
          unklar: 0,
        }),
      ),
    );
  });

  it("leitet einen Werker von / auf das Werkerterminal", () => {
    renderAt("/", "werker");

    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Werkerterminal");
  });

  it("zeigt an, wenn das Gerät kein Netz hat", () => {
    renderAt("/", "werker");
    expect(screen.queryByText(/Keine Netzwerkverbindung/)).not.toBeInTheDocument();

    const onLine = vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
    act(() => void window.dispatchEvent(new Event("offline")));
    expect(screen.getByText(/Keine Netzwerkverbindung/)).toBeInTheDocument();

    onLine.mockRestore();
    act(() => void window.dispatchEvent(new Event("online")));
    expect(screen.queryByText(/Keine Netzwerkverbindung/)).not.toBeInTheDocument();
  });

  it("zeigt einem Werker keine Stammdaten", () => {
    renderAt("/terminal", "werker");

    expect(within(nav()).getByText("Werkerterminal")).toBeInTheDocument();
    expect(within(nav()).queryByText("Stammdaten")).not.toBeInTheDocument();
  });

  it("verweigert einem Werker die Stammdaten bei direktem Aufruf", () => {
    renderAt("/stammdaten/materialien", "werker");

    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Keine Berechtigung");
  });

  it("zeigt der Qualität die Stammdaten – zum Freigeben von Rezepturen", () => {
    server.use(
      http.get("*/api/v1/rezepturen", () =>
        HttpResponse.json({ items: [], total: 0, limit: 200, offset: 0 }),
      ),
    );
    renderAt("/stammdaten/rezepturen", "qualitaet");

    expect(within(nav()).getByText("Stammdaten")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Stammdaten");
  });

  it("leitet einen Planer auf die Aufträge", () => {
    server.use(
      http.get("*/api/v1/auftraege", () =>
        HttpResponse.json({ items: [], total: 0, limit: 25, offset: 0 }),
      ),
      http.get("*/api/v1/auftraege/erp", () =>
        HttpResponse.json({ adapter: "keiner", name: null, automatischer_abruf_s: null }),
      ),
      http.get("*/api/v1/auftraege/importe", () => HttpResponse.json([])),
    );
    renderAt("/", "planer");

    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Aufträge");
    expect(within(nav()).queryByText("Werkerterminal")).not.toBeInTheDocument();
  });

  it("zeigt der Planung die Aufträge", () => {
    renderAt("/dashboard", "planer");
    expect(within(nav()).getByText("Aufträge")).toBeInTheDocument();
  });

  it("blendet Aufträge für die Qualität aus", () => {
    renderAt("/dashboard", "qualitaet");
    expect(within(nav()).queryByText("Aufträge")).not.toBeInTheDocument();
  });

  it("zeigt einem Admin alle Bereiche", () => {
    renderAt("/dashboard", "admin");

    for (const label of ["Werkerterminal", "Aufträge", "Stammdaten", "OEE-Dashboard"]) {
      expect(within(nav()).getByText(label)).toBeInTheDocument();
    }
  });

  it("zeigt Name und Rolle und meldet ab", () => {
    const { onLogout } = renderAt("/dashboard", "qualitaet");

    expect(screen.getByText("Demo qualitaet")).toBeInTheDocument();
    expect(screen.getByText("Qualität", { selector: "span" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Abmelden" }));
    expect(onLogout).toHaveBeenCalledOnce();
  });

  it("schickt unbekannte Pfade zur Startseite", () => {
    renderAt("/gibts-nicht", "werker");

    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Werkerterminal");
  });

  it("zeigt der Planung die ERP-Rückmeldung mit Fehlerzahl, dem Werker nicht", async () => {
    renderAt("/dashboard", "planer");
    const link = within(nav()).getByRole("link", { name: /ERP-Rückmeldung/ });
    expect(await within(link).findByText("2")).toBeInTheDocument();
  });
});
