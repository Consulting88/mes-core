// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { fireEvent, screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it, vi } from "vitest";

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
  it("leitet einen Werker von / auf das Werkerterminal", () => {
    renderAt("/", "werker");

    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Werkerterminal");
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

  it("leitet einen Planer auf die Stammdaten", () => {
    server.use(
      http.get("*/api/v1/materialien", () =>
        HttpResponse.json({ items: [], total: 0, limit: 25, offset: 0 }),
      ),
    );
    renderAt("/", "planer");

    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Stammdaten");
    expect(within(nav()).queryByText("Werkerterminal")).not.toBeInTheDocument();
  });

  it("zeigt einem Admin alle Bereiche", () => {
    renderAt("/dashboard", "admin");

    for (const label of ["Werkerterminal", "Stammdaten", "OEE-Dashboard"]) {
      expect(within(nav()).getByText(label)).toBeInTheDocument();
    }
  });

  it("zeigt Name und Rolle und meldet ab", () => {
    const { onLogout } = renderAt("/dashboard", "qualitaet");

    expect(screen.getByText("Demo qualitaet")).toBeInTheDocument();
    expect(screen.getByText("Qualität")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Abmelden" }));
    expect(onLogout).toHaveBeenCalledOnce();
  });

  it("schickt unbekannte Pfade zur Startseite", () => {
    renderAt("/gibts-nicht", "werker");

    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Werkerterminal");
  });
});
