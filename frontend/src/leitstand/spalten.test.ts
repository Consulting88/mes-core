// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { describe, expect, it } from "vitest";

import { POOL, SPALTE, containerVon, gleich, verschieben } from "./spalten";

const spalten = { [POOL]: ["p"], l1: ["a", "b", "c"], l2: [] as string[] };

describe("Leitstand-Spalten", () => {
  it("findet den Container einer Karte oder Spalte", () => {
    expect(containerVon("b", spalten)).toBe("l1");
    expect(containerVon(`${SPALTE}l2`, spalten)).toBe("l2");
    expect(containerVon("x", spalten)).toBeUndefined();
  });

  it("sortiert innerhalb einer Spalte um", () => {
    expect(verschieben(spalten, "c", "a").l1).toEqual(["c", "a", "b"]);
    expect(verschieben(spalten, "a", "c").l1).toEqual(["b", "c", "a"]);
    expect(verschieben(spalten, "a", "a")).toBe(spalten);
  });

  it("wechselt die Spalte: vor die Zielkarte oder ans Ende einer (leeren) Spalte", () => {
    expect(verschieben(spalten, "p", "b")).toEqual({
      [POOL]: [],
      l1: ["a", "p", "b", "c"],
      l2: [],
    });
    expect(verschieben(spalten, "b", `${SPALTE}l2`)).toEqual({
      [POOL]: ["p"],
      l1: ["a", "c"],
      l2: ["b"],
    });
    expect(verschieben(spalten, "a", `${SPALTE}${POOL}`)[POOL]).toEqual(["p", "a"]);
  });

  it("ist idempotent, wenn der Wechsel schon in der Vorschau passiert ist", () => {
    const vorschau = verschieben(spalten, "p", `${SPALTE}l2`);
    expect(verschieben(vorschau, "p", `${SPALTE}l2`)).toEqual(vorschau);
    expect(verschieben(vorschau, "p", "p")).toEqual(vorschau);
  });

  it("vergleicht Reihenfolgen", () => {
    expect(gleich(["a", "b"], ["a", "b"])).toBe(true);
    expect(gleich(["a", "b"], ["b", "a"])).toBe(false);
    expect(gleich(undefined, [])).toBe(true);
  });
});
