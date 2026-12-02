// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// Nur Anzeige-Hilfen: maßgeblich bewertet das Backend (app/domain/qm.py).

import { normalizeDecimal } from "../api/forms";
import type { MerkmalArt, PruefErgebnis } from "../api/types";
import { istZahl } from "../terminal/toleranz";

export const PLAENE_URL = "/api/v1/pruefplaene";

interface Grenzen {
  toleranz_min?: string | null;
  toleranz_max?: string | null;
}

/** Grenzen eines Merkmals kurz: „4–6 %“, „≤ 6 %“, „i. O./n. i. O.“ */
export function grenzenText(m: Grenzen & { art: MerkmalArt; einheit: string }): string {
  if (m.art === "attributiv") return "i. O. / n. i. O.";
  const e = m.einheit ? ` ${m.einheit}` : "";
  if (m.toleranz_min && m.toleranz_max) return `${m.toleranz_min}–${m.toleranz_max}${e}`;
  if (m.toleranz_min) return `≥ ${m.toleranz_min}${e}`;
  return `≤ ${m.toleranz_max ?? ""}${e}`;
}

/** true, wenn ein gültiger Einzelwert außerhalb der Grenzen liegt (leer/ungültig = false). */
export function ausserhalb(m: Grenzen, wert: string): boolean {
  if (!istZahl(wert)) return false;
  const zahl = Number(normalizeDecimal(wert));
  return (
    (m.toleranz_min != null && zahl < Number(m.toleranz_min)) ||
    (m.toleranz_max != null && zahl > Number(m.toleranz_max))
  );
}

/** Kurzform eines Ergebnisses: „4,9 / 5,1 / 5 %“ bzw. „0 von 5 fehlerhaft“. */
export function ergebnisText(
  e: PruefErgebnis,
  locale: string,
  fehlerhaftText: (n: number, von: number) => string,
): string {
  if (e.art === "attributiv") return fehlerhaftText(e.fehlerhaft, e.stichprobe);
  const f = new Intl.NumberFormat(locale, { maximumFractionDigits: 6 });
  const werte = e.werte.map((w) => f.format(Number(w))).join(" / ");
  return e.einheit ? `${werte} ${e.einheit}` : werte;
}
