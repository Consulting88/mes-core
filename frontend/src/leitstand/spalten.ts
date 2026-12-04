// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// Reine Hilfsfunktionen für die Spalten des Leitstands (Drag & Drop ohne React-Zustand).

import { arrayMove } from "@dnd-kit/sortable";

import type { Leitstand } from "../api/types";

export const POOL = "pool";
/** Präfix der Droppable-IDs der Spalten (leere Spalten haben keine Karte zum Ablegen). */
export const SPALTE = "spalte:";

/** Container (Pool oder Linien-ID) → Auftrags-IDs in Anzeigereihenfolge. */
export type Spalten = Record<string, string[]>;

export function spaltenVon(stand: Leitstand): Spalten {
  const spalten: Spalten = { [POOL]: stand.nicht_eingeplant.map((k) => k.auftrag.id) };
  for (const linie of stand.linien) {
    spalten[linie.equipment_id] = linie.warteschlange.map((k) => k.auftrag.id);
  }
  return spalten;
}

/** Container einer Auftrags- oder Spalten-ID. */
export function containerVon(id: string, spalten: Spalten): string | undefined {
  if (id.startsWith(SPALTE)) return id.slice(SPALTE.length);
  return Object.keys(spalten).find((k) => spalten[k]?.includes(id));
}

export function gleich(a: string[] = [], b: string[] = []): boolean {
  return a.length === b.length && a.every((x, i) => x === b[i]);
}

/**
 * Auftrag ``id`` dorthin legen, wo ``ueber`` liegt: vor die Karte ``ueber`` bzw. ans Ende der
 * Spalte ``ueber`` – in derselben Spalte umsortieren, sonst die Spalte wechseln.
 */
export function verschieben(spalten: Spalten, id: string, ueber: string): Spalten {
  const von = containerVon(id, spalten);
  const nach = containerVon(ueber, spalten);
  if (!von || !nach) return spalten;
  const ziel = spalten[nach] ?? [];
  if (von === nach) {
    const a = ziel.indexOf(id);
    const b = ziel.indexOf(ueber);
    return a < 0 || b < 0 || a === b ? spalten : { ...spalten, [nach]: arrayMove(ziel, a, b) };
  }
  const index = ziel.indexOf(ueber);
  const an = index < 0 ? ziel.length : index;
  return {
    ...spalten,
    [von]: (spalten[von] ?? []).filter((x) => x !== id),
    [nach]: [...ziel.slice(0, an), id, ...ziel.slice(an)],
  };
}
