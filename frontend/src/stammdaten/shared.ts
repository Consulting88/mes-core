// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useQuery } from "@tanstack/react-query";

import { useApi } from "../api/client";
import type { Material, Page, RezepturStatus } from "../api/types";

export const STATUS_TONE: Record<RezepturStatus, "info" | "ok" | "gray"> = {
  entwurf: "info",
  freigegeben: "ok",
  archiviert: "gray",
};

/** Aktive Materialien für Auswahllisten (Rezeptur, Stückliste). */
export function useMaterialOptions() {
  const api = useApi();
  return useQuery({
    queryKey: ["materialien", "optionen"],
    queryFn: () => api.get<Page<Material>>("/api/v1/materialien", { aktiv: true, limit: 200 }),
    select: (page) => page.items,
  });
}
