// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useQuery } from "@tanstack/react-query";

import { useApi } from "../api/client";
import type { Equipment } from "../api/types";

/** Aktive Linien und Maschinen (gleicher Cache wie das Werkerterminal). */
export function useOrte() {
  const api = useApi();
  return useQuery({
    queryKey: ["equipment"],
    queryFn: () => api.get<Equipment[]>("/api/v1/equipment", { aktiv: true }),
    select: (alle) => alle.filter((e) => e.typ === "linie" || e.typ === "maschine"),
  });
}
