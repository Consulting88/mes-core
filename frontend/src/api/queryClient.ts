// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { QueryClient } from "@tanstack/react-query";

/**
 * Schreibvorgänge ohne Netz schlagen sofort fehl, statt still zu warten: Eine pausierte Buchung
 * ginge nach der Wiederverbindung noch durch – zusätzlich zu der, die der Werker inzwischen neu
 * eingegeben hat.
 */
export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: { mutations: { networkMode: "always", retry: false } },
  });
}
