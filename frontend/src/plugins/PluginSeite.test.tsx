// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

import { App } from "../App";
import { AccessTokenContext } from "../api/client";
import { createQueryClient } from "../api/queryClient";
import type { PluginInfo } from "../api/types";
import { MeContext } from "../auth/me";
import { me, renderWith } from "../test/render";
import { server } from "../test/server";
import { PluginSeite } from "./PluginSeite";
import type { PluginKontext, PluginModul } from "./pluginSeiten";

const PLUGIN: PluginInfo = {
  name: "pflichtkommentar",
  version: "1.0",
  beschreibung: "",
  hooks: [],
  event_typen: null,
  routen: null,
  cursor: null,
  skript: "/api/v1/plugins/pflichtkommentar/oberflaeche.js",
  seiten: [{ pfad: "ausschuss", titel: { de: "Ausschussbegründungen", en: "Scrap reasons" } }],
};

function mitPlugins(...plugins: PluginInfo[]) {
  server.use(http.get("*/api/v1/plugins", () => HttpResponse.json(plugins)));
}

function renderSeite(laden: (url: string) => Promise<PluginModul>, path: string) {
  return renderWith(
    <Routes>
      <Route path="/erweiterung/:plugin/:seite" element={<PluginSeite laden={laden} />} />
    </Routes>,
    { role: "werker", path },
  );
}

describe("Plugin-Seiten", () => {
  it("erscheinen im Menü", async () => {
    mitPlugins(PLUGIN);
    // Unbekannte Plugin-Seite: kein Umweg über das Terminal (und seine Anfragen).
    renderWith(<App me={me("werker")} onLogout={vi.fn()} />, {
      role: "werker",
      path: "/erweiterung/x/y",
    });
    const link = await screen.findByRole("link", { name: "Ausschussbegründungen" });
    expect(link).toHaveAttribute("href", "/erweiterung/pflichtkommentar/ausschuss");
  });

  it("lädt das Modul, ruft mount mit Kontext und räumt beim Verlassen auf", async () => {
    mitPlugins(PLUGIN);
    const aufraeumen = vi.fn();
    let kontext: PluginKontext | undefined;
    const laden = vi.fn((url: string) =>
      Promise.resolve<PluginModul>({
        mount: (element, k) => {
          element.dataset.url = url;
          kontext = k;
          element.textContent = `Seite ${k.seite} für ${k.benutzer?.username ?? "?"}`;
          return aufraeumen;
        },
      }),
    );
    const { unmount } = renderSeite(laden, "/erweiterung/pflichtkommentar/ausschuss");

    expect(await screen.findByText("Seite ausschuss für demo-werker")).toBeInTheDocument();
    expect(laden).toHaveBeenCalledWith(
      `${window.location.origin}/api/v1/plugins/pflichtkommentar/oberflaeche.js`,
    );
    expect(kontext?.basis).toBe("/api/v1/plugins/pflichtkommentar");
    expect(kontext?.sprache).toBe("de");
    expect(typeof kontext?.api.get).toBe("function");
    expect(typeof kontext?.herunterladen).toBe("function");

    unmount();
    expect(aufraeumen).toHaveBeenCalledOnce();
  });

  it("zeigt einen Fehler, wenn das Modul nicht lädt", async () => {
    mitPlugins(PLUGIN);
    renderSeite(
      () => Promise.reject(new Error("Modul kaputt")),
      "/erweiterung/pflichtkommentar/ausschuss",
    );
    expect(await screen.findByText(/Modul kaputt/)).toBeInTheDocument();
  });

  it("lädt nichts für unbekannte oder nicht freigegebene Seiten", async () => {
    mitPlugins({ ...PLUGIN, seiten: [] });
    const laden = vi.fn();
    renderSeite(laden, "/erweiterung/pflichtkommentar/ausschuss");
    expect(await screen.findByText(/nicht freigegeben/)).toBeInTheDocument();
    await waitFor(() => expect(laden).not.toHaveBeenCalled());
  });

  it("bleibt bei einem erneuerten Token eingehängt und nutzt es", async () => {
    mitPlugins(PLUGIN);
    const tokens: (string | null)[] = [];
    server.use(
      http.get("*/api/v1/x", ({ request }) => {
        tokens.push(request.headers.get("Authorization"));
        return HttpResponse.json({});
      }),
    );
    let kontext: PluginKontext | undefined;
    const mount = vi.fn((_: HTMLElement, k: PluginKontext) => {
      kontext = k;
      return undefined;
    });
    const laden = () => Promise.resolve<PluginModul>({ mount });
    const benutzer = me("werker");
    const queryClient = createQueryClient();
    const seite = (token: string) => (
      <QueryClientProvider client={queryClient}>
        <AccessTokenContext.Provider value={token}>
          <MeContext.Provider value={benutzer}>
            <MemoryRouter initialEntries={["/erweiterung/pflichtkommentar/ausschuss"]}>
              <Routes>
                <Route path="/erweiterung/:plugin/:seite" element={<PluginSeite laden={laden} />} />
              </Routes>
            </MemoryRouter>
          </MeContext.Provider>
        </AccessTokenContext.Provider>
      </QueryClientProvider>
    );
    const { rerender } = render(seite("alt"));
    await waitFor(() => expect(mount).toHaveBeenCalledTimes(1));

    rerender(seite("neu"));
    await kontext?.api.get("/api/v1/x");
    expect(mount).toHaveBeenCalledTimes(1);
    expect(tokens).toEqual(["Bearer neu"]);
  });
});
