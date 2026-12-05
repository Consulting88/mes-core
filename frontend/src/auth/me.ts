// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useQuery } from "@tanstack/react-query";
import { createContext, useContext } from "react";
import { useAuth } from "react-oidc-context";

import { request } from "../api/client";

/** Spiegelt app/domain/permissions.py – das Backend bleibt maßgeblich. */
export type Permission =
  | "lesen"
  | "stammdaten.pflegen"
  | "rezeptur.freigeben"
  | "auftrag.planen"
  | "auftrag.importieren"
  | "auftrag.ausfuehren"
  | "charge.status_setzen"
  | "erp_rueckmeldung.senden"
  | "benutzer.verwalten"
  | "audit_trail.lesen"
  | "pruefplan.pflegen"
  | "pruefung.erfassen"
  | "abweichung.melden"
  | "abweichung.bearbeiten"
  | "wartung.planen"
  | "wartung.durchfuehren"
  | "stoerung.melden"
  | "stoerung.bearbeiten";

export type Role = "admin" | "planer" | "werker" | "qualitaet" | "instandhaltung";

export interface Me {
  username: string;
  name: string;
  roles: Role[];
  permissions: Permission[];
  personnel_id: string;
}

export const MeContext = createContext<Me | null>(null);

/** Darf der angemeldete Benutzer das? Steuert nur die Anzeige – das Backend prüft selbst. */
export function useCan(...permissions: Permission[]): boolean {
  const me = useContext(MeContext);
  return Boolean(me && permissions.some((p) => me.permissions.includes(p)));
}

export function useMe() {
  const auth = useAuth();
  const token = auth.user?.access_token;
  return useQuery({
    queryKey: ["me", auth.user?.profile.sub],
    queryFn: () => {
      if (!token) throw new Error("Kein Access-Token");
      return request<Me>("GET", "/api/v1/me", token);
    },
    enabled: Boolean(token),
    staleTime: 60_000,
  });
}
