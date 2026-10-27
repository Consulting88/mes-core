// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useQuery } from "@tanstack/react-query";
import { useAuth } from "react-oidc-context";

import { apiGet } from "../api/client";

/** Spiegelt app/domain/permissions.py – das Backend bleibt maßgeblich. */
export type Permission =
  | "lesen"
  | "stammdaten.pflegen"
  | "rezeptur.freigeben"
  | "auftrag.planen"
  | "auftrag.ausfuehren"
  | "charge.status_setzen"
  | "benutzer.verwalten";

export type Role = "admin" | "planer" | "werker" | "qualitaet";

export interface Me {
  username: string;
  name: string;
  roles: Role[];
  permissions: Permission[];
  personnel_id: string;
}

export function useMe() {
  const auth = useAuth();
  const token = auth.user?.access_token;
  return useQuery({
    queryKey: ["me", auth.user?.profile.sub],
    queryFn: () => {
      if (!token) throw new Error("Kein Access-Token");
      return apiGet<Me>("/api/v1/me", token);
    },
    enabled: Boolean(token),
    staleTime: 60_000,
  });
}
