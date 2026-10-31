// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";

import type { PluginInfo } from "../api/types";
import { server } from "../test/server";
import { renderWith } from "../test/render";
import { PluginsPage } from "./PluginsPage";

const pflichtkommentar: PluginInfo = {
  name: "pflichtkommentar",
  version: "1.0",
  beschreibung: "Ausschuss muss begründet werden; zeigt die letzten Begründungen.",
  hooks: ["before_write", "after_write", "on_event", "register_routes"],
  event_typen: ["menge.gebucht"],
  routen: "/api/v1/plugins/pflichtkommentar",
  seiten: [],
  cursor: {
    nr: 120,
    rueckstand: 3,
    versuche: 2,
    naechster_versuch: "2026-10-30T08:00:20Z",
    letzter_fehler: "RuntimeError: Ziel nicht erreichbar",
    aktualisiert_am: "2026-10-30T08:00:00Z",
  },
};

describe("PluginsPage", () => {
  it("zeigt Hooks, Routen und den Stand der Event-Verarbeitung", async () => {
    server.use(http.get("*/api/v1/plugins", () => HttpResponse.json([pflichtkommentar])));
    renderWith(<PluginsPage />, { role: "admin" });

    expect(await screen.findByRole("heading", { name: "pflichtkommentar" })).toBeInTheDocument();
    expect(screen.getByText("before_write")).toBeInTheDocument();
    expect(screen.getByText("register_routes")).toBeInTheDocument();
    expect(screen.getByText("/api/v1/plugins/pflichtkommentar")).toBeInTheDocument();
    expect(screen.getByText("Gestört")).toBeInTheDocument();
    expect(screen.getByText(/bis Event 120, 3 offen/)).toBeInTheDocument();
    expect(screen.getByText(/Ziel nicht erreichbar/)).toBeInTheDocument();
  });

  it("meldet, wenn kein Plugin geladen ist", async () => {
    server.use(http.get("*/api/v1/plugins", () => HttpResponse.json([])));
    renderWith(<PluginsPage />, { role: "admin" });

    expect(await screen.findByText(/Keine Plugins geladen/)).toBeInTheDocument();
  });
});
