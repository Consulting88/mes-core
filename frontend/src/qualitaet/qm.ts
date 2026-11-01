// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import type { MerkmalArt } from "../api/types";

export const PLAENE_URL = "/api/v1/pruefplaene";

/** Grenzen eines Merkmals kurz: „4–6 %“, „≤ 6 %“, „i. O./n. i. O.“ */
export function grenzenText(m: {
  art: MerkmalArt;
  einheit: string;
  toleranz_min?: string | null;
  toleranz_max?: string | null;
}): string {
  if (m.art === "attributiv") return "i. O. / n. i. O.";
  const e = m.einheit ? ` ${m.einheit}` : "";
  if (m.toleranz_min && m.toleranz_max) return `${m.toleranz_min}–${m.toleranz_max}${e}`;
  if (m.toleranz_min) return `≥ ${m.toleranz_min}${e}`;
  return `≤ ${m.toleranz_max ?? ""}${e}`;
}
