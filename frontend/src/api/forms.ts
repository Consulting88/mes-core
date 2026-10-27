// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import type { FieldValues, Path, UseFormSetError } from "react-hook-form";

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

/** Deutsches Komma erlauben: "12,5" → "12.5". */
export function normalizeDecimal(value: string): string {
  return value.trim().replace(",", ".");
}

export const DECIMAL = /^\d+([.,]\d+)?$/;
