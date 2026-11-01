// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useQuery } from "@tanstack/react-query";

import { useApi, type Query } from "../api/client";
import type { PluginInfo } from "../api/types";

export const PLUGINS_URL = "/api/v1/plugins";
export const SEITEN_PRAEFIX = "/erweiterung";

/** Was eine Plugin-Seite in ``mount(element, kontext)`` bekommt (ADR 0002). */
export interface PluginKontext {
  seite: string;
  sprache: string;
  basis: string;
  benutzer: { username: string; name: string; roles: string[] } | null;
  api: ReturnType<typeof useApi>;
  /** Datei der API herunterladen (mit Token), z. B. einen CSV-Export. */
  herunterladen: (path: string, dateiname: string, query?: Query) => Promise<void>;
}

export interface PluginModul {
  mount: (element: HTMLElement, kontext: PluginKontext) => (() => void) | undefined;
}

export type ModulLader = (url: string) => Promise<PluginModul>;

export const importieren: ModulLader = (url) =>
  import(/* @vite-ignore */ url) as Promise<PluginModul>;

/** Geladene Plugins mit ihren Seiten (für Menü und Routen). */
export function usePluginSeiten() {
  const api = useApi();
  return useQuery({
    queryKey: ["plugins"],
    queryFn: () => api.get<PluginInfo[]>(PLUGINS_URL),
    staleTime: 5 * 60_000,
  });
}

export function seitenPfad(plugin: string, seite: string) {
  return `${SEITEN_PRAEFIX}/${plugin}/${seite}`;
}
