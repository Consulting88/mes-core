// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";

/** Prüfstand ohne Prüfplan und ohne Prüfungen – die Oberfläche blendet die Prüfung dann aus. */
function ohnePruefung(anlass: "wareneingang" | "fertigung") {
  return () =>
    HttpResponse.json({
      anlass,
      plan: null,
      pruefungen: [],
      faellig: 0,
      nio: false,
      auftrag_id: null,
      lot_id: null,
    });
}

/**
 * MSW-Server für Komponententests; Handler je Test über ``server.use(...)``.
 * Standard: keine Plugins (das Menü fragt sie auf jeder Seite ab), keine Prüfpläne, keine
 * fälligen Wartungen und keine offenen Störungen (fragt das Werkerterminal ab).
 */
export const server = setupServer(
  http.get("*/api/v1/plugins", () => HttpResponse.json([])),
  http.get("*/api/v1/wartungsplaene", () => HttpResponse.json([])),
  http.get("*/api/v1/equipment", () => HttpResponse.json([])),
  http.get("*/api/v1/stoermeldungen", () =>
    HttpResponse.json({ items: [], total: 0, limit: 50, offset: 0 }),
  ),
  http.get("*/api/v1/chargen/:id/pruefungen", ohnePruefung("wareneingang")),
  http.get("*/api/v1/auftraege/:id/pruefungen", ohnePruefung("fertigung")),
);
