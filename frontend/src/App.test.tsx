// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

import { App } from "./App";
import type { Me, Permission, Role } from "./auth/me";

const PERMISSIONS: Record<Role, Permission[]> = {
  admin: [
    "lesen",
    "stammdaten.pflegen",
    "rezeptur.freigeben",
    "auftrag.planen",
    "auftrag.ausfuehren",
    "charge.status_setzen",
    "benutzer.verwalten",
  ],
  planer: ["lesen", "stammdaten.pflegen", "auftrag.planen"],
  werker: ["lesen", "auftrag.ausfuehren"],
  qualitaet: ["lesen", "rezeptur.freigeben", "charge.status_setzen"],
};

function me(role: Role): Me {
  return {
    username: `demo-${role}`,
    name: `Demo ${role}`,
    roles: [role],
    permissions: PERMISSIONS[role],
    personnel_id: "00000000-0000-0000-0000-000000000001",
  };
}

function renderAt(path: string, role: Role, onLogout = vi.fn()) {
  render(
    <MemoryRouter initialEntries={[path]}>
      <App me={me(role)} onLogout={onLogout} />
    </MemoryRouter>,
  );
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

  it("zeigt einem Werker nur Terminal und Dashboard", () => {
    renderAt("/terminal", "werker");

    expect(within(nav()).getByText("Werkerterminal")).toBeInTheDocument();
    expect(within(nav()).getByText("OEE-Dashboard")).toBeInTheDocument();
    expect(within(nav()).queryByText("Stammdaten")).not.toBeInTheDocument();
  });

  it("verweigert einem Werker die Stammdaten bei direktem Aufruf", () => {
    renderAt("/admin", "werker");

    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Keine Berechtigung");
  });

  it("leitet einen Planer auf die Stammdaten", () => {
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
    const { onLogout } = renderAt("/terminal", "qualitaet");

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
