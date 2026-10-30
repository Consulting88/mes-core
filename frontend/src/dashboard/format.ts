// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

export type Bewertung = "gut" | "mittel" | "schlecht";

/** Übliche Schwellen: ab 85 % gut (World Class), unter 60 % kritisch. */
export function bewertung(oee: number): Bewertung {
  if (oee >= 0.85) return "gut";
  if (oee >= 0.6) return "mittel";
  return "schlecht";
}

export const BEWERTUNG_TONE: Record<Bewertung, "ok" | "warn" | "bad"> = {
  gut: "ok",
  mittel: "warn",
  schlecht: "bad",
};

export function formatProzent(wert: number | null | undefined, locale: string): string {
  if (wert === null || wert === undefined) return "—";
  return new Intl.NumberFormat(locale, { style: "percent", maximumFractionDigits: 0 }).format(wert);
}

/** Dauer in Sekunden als „2 h 05 min“ bzw. „12 min“. */
export function formatDauer(sekunden: number): string {
  const minuten = Math.round(sekunden / 60);
  const h = Math.floor(minuten / 60);
  const m = minuten % 60;
  if (h === 0) return `${String(m)} min`;
  return `${String(h)} h ${String(m).padStart(2, "0")} min`;
}

export function formatUhrzeit(zeit: string, locale: string): string {
  return new Intl.DateTimeFormat(locale, { timeStyle: "short" }).format(new Date(zeit));
}

export function formatTag(datum: string, locale: string): string {
  // Produktionstag ohne Zeitzone: als lokales Datum lesen, nicht als UTC-Mitternacht.
  const [y, m, d] = datum.split("-").map(Number);
  return new Intl.DateTimeFormat(locale, {
    weekday: "short",
    day: "2-digit",
    month: "2-digit",
  }).format(new Date(y ?? 1970, (m ?? 1) - 1, d ?? 1));
}
