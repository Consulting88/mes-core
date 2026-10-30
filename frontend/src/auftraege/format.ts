// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import type { AuftragStatus, ImportErgebnis } from "../api/types";

export const STATUS_TONE: Record<AuftragStatus, "info" | "ok" | "warn" | "bad" | "gray"> = {
  angelegt: "gray",
  freigegeben: "info",
  laufend: "ok",
  unterbrochen: "warn",
  beendet: "gray",
  abgebrochen: "bad",
};

export function formatMenge(menge: string, locale: string): string {
  return new Intl.NumberFormat(locale, { maximumFractionDigits: 6 }).format(Number(menge));
}

export function formatTermin(termin: string | null, locale: string): string {
  if (!termin) return "–";
  return new Intl.DateTimeFormat(locale, { dateStyle: "short", timeStyle: "short" }).format(
    new Date(termin),
  );
}

export const ERGEBNIS_TONE: Record<ImportErgebnis, "info" | "ok" | "warn" | "bad" | "gray"> = {
  angelegt: "ok",
  aktualisiert: "info",
  unveraendert: "gray",
  uebersprungen: "warn",
  fehler: "bad",
};
