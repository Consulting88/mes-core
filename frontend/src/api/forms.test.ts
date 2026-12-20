// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { describe, expect, it } from "vitest";

import { istZahl } from "../terminal/toleranz";
import { DECIMAL, eingabeZahl, normalizeDecimal } from "./forms";

describe("Zahleneingabe", () => {
  it.each([
    ["2000", "2000"],
    [2000, "2000"],
    ["1234567.5", "1234567,5"],
    ["1.125", "1,125"],
    ["-12.5", "-12,5"],
    [0.1234567, "0,1234567"],
    [1e21, "1000000000000000000000"],
    ["", ""],
  ])("belegt %s ohne Tausenderpunkt vor", (wert, erwartet) => {
    expect(eingabeZahl(wert)).toBe(erwartet);
  });

  it.each(["2000", "1.125", "0.5", "27027.027", "999.999", "-1500"])(
    "die Vorbelegung von %s kommt unverändert bei der API an",
    (wert) => {
      expect(istZahl(eingabeZahl(wert))).toBe(true);
      expect(normalizeDecimal(eingabeZahl(wert))).toBe(wert);
    },
  );

  it.each(["2.000", "12.500", "-1.500", "1.234.567", "2.027,5"])(
    "lehnt %s als mehrdeutig ab, statt zu raten",
    (wert) => {
      expect(DECIMAL.test(wert)).toBe(false);
      expect(istZahl(wert)).toBe(false);
      expect(() => normalizeDecimal(wert)).toThrow("Tausenderpunkt");
    },
  );

  it("nimmt Komma und eindeutigen Punkt an", () => {
    expect(["12,5", "12.5", "0.125", "1234.567"].map(normalizeDecimal)).toEqual([
      "12.5",
      "12.5",
      "0.125",
      "1234.567",
    ]);
  });
});
