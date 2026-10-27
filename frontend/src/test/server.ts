// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { setupServer } from "msw/node";

/** MSW-Server für Komponententests; Handler je Test über ``server.use(...)``. */
export const server = setupServer();
