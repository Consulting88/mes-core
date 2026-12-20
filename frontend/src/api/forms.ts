// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import type { FieldValues, Path, UseFormSetError } from "react-hook-form";

import i18n from "../i18n";
import { ApiError } from "./client";

/**
 * Überträgt Feldfehler der API (422) ins Formular. Gibt true zurück, wenn mindestens
 * ein Fehler einem Feld zugeordnet werden konnte – sonst zeigt man den Fehler als Banner.
 */
export function applyFieldErrors<T extends FieldValues>(
  error: unknown,
  setError: UseFormSetError<T>,
  fields: readonly string[],
): boolean {
  if (!(error instanceof ApiError) || error.status !== 422) return false;
  let applied = false;
  for (const { feld, meldung } of error.errors) {
    if (fields.includes(feld)) {
      setError(feld as Path<T>, { type: "server", message: meldung });
      applied = true;
    }
  }
  return applied;
}

/** "2.000" ist im Deutschen zweitausend, für die API aber 2 – solche Eingaben nie raten. */
const TAUSENDERPUNKT = /^-?[1-9]\d{0,2}(\.\d{3})+(,\d+)?$/;

/** Deutsches Komma erlauben: "12,5" → "12.5". Mehrdeutiges ("2.000") ist ein Fehler. */
export function normalizeDecimal(value: string): string {
  const wert = value.trim();
  if (TAUSENDERPUNKT.test(wert)) throw new Error(i18n.t("errors.tausenderpunkt", { wert }));
  return wert.replace(",", ".");
}

/**
 * Zahl (der API) als Vorbelegung eines Eingabefelds: Dezimalkomma, nie Tausenderpunkte.
 * Formatierte Anzeigewerte („2.000“) gehören nicht in Eingabefelder.
 */
export function eingabeZahl(wert: string | number): string {
  const text = String(wert).trim();
  if (text === "" || /^-?\d+([.,]\d+)?$/.test(text)) return text.replace(".", ",");
  return new Intl.NumberFormat("de-DE", { useGrouping: false, maximumFractionDigits: 6 }).format(
    Number(text),
  );
}

export const DECIMAL = /^(?![1-9]\d{0,2}\.\d{3}$)\d+([.,]\d+)?$/;
