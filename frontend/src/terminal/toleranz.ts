// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// Nur Anzeige-Hilfe: maßgeblich prüft das Backend (app/domain/ausfuehrung.py).

import { DECIMAL, normalizeDecimal } from "../api/forms";
import type { Sollparameter } from "../api/types";

export function istZahl(wert: string): boolean {
  return DECIMAL.test(wert.trim()) || /^-\d+([.,]\d+)?$/.test(wert.trim());
}

/** true, wenn der eingegebene Wert außerhalb der Toleranz liegt (leer/ungültig = false). */
export function ausserhalbToleranz(param: Sollparameter, wert: string): boolean {
  if (!istZahl(wert)) return false;
  const zahl = Number(normalizeDecimal(wert));
  const min = param.toleranz_min == null ? null : Number(param.toleranz_min);
  const max = param.toleranz_max == null ? null : Number(param.toleranz_max);
  return (min !== null && zahl < min) || (max !== null && zahl > max);
}

export function formatZahl(wert: string, locale: string): string {
  return new Intl.NumberFormat(locale, { maximumFractionDigits: 6 }).format(Number(wert));
}

export function toleranzText(param: Sollparameter, locale: string): string {
  const f = (w: string) => formatZahl(w, locale);
  if (param.toleranz_min != null && param.toleranz_max != null) {
    return `${f(param.toleranz_min)} – ${f(param.toleranz_max)} ${param.einheit}`;
  }
  if (param.toleranz_max != null) return `≤ ${f(param.toleranz_max)} ${param.einheit}`;
  if (param.toleranz_min != null) return `≥ ${f(param.toleranz_min)} ${param.einheit}`;
  return "";
}
