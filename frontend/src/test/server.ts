// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";

/**
 * MSW-Server für Komponententests; Handler je Test über ``server.use(...)``.
 * Standard: keine Plugins (das Menü fragt sie auf jeder Seite ab).
 */
export const server = setupServer(http.get("*/api/v1/plugins", () => HttpResponse.json([])));
