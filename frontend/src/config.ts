// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

/** Laufzeit-Konfiguration: im Container von nginx aus Umgebungsvariablen erzeugt. */
export interface RuntimeConfig {
  oidcAuthority: string;
  oidcClientId: string;
}

function isRuntimeConfig(value: unknown): value is RuntimeConfig {
  if (typeof value !== "object" || value === null) return false;
  const v = value as Record<string, unknown>;
  return typeof v.oidcAuthority === "string" && typeof v.oidcClientId === "string";
}

export async function loadConfig(): Promise<RuntimeConfig> {
  const response = await fetch("/config.json", { cache: "no-store" });
  if (!response.ok) throw new Error(`/config.json: HTTP ${String(response.status)}`);
  const config: unknown = await response.json();
  if (!isRuntimeConfig(config)) throw new Error("/config.json ist unvollständig");
  return config;
}
