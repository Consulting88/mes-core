// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router-dom";

import { AccessTokenContext } from "../api/client";
import { createQueryClient } from "../api/queryClient";
import { MeContext, type Me, type Permission, type Role } from "../auth/me";

export const PERMISSIONS: Record<Role, Permission[]> = {
  admin: [
    "lesen",
    "stammdaten.pflegen",
    "rezeptur.freigeben",
    "auftrag.planen",
    "auftrag.importieren",
    "auftrag.ausfuehren",
    "charge.status_setzen",
    "erp_rueckmeldung.senden",
    "benutzer.verwalten",
    "audit_trail.lesen",
    "pruefplan.pflegen",
    "pruefung.erfassen",
    "abweichung.melden",
    "abweichung.bearbeiten",
    "wartung.planen",
    "wartung.durchfuehren",
    "stoerung.melden",
    "stoerung.bearbeiten",
  ],
  planer: [
    "lesen",
    "stammdaten.pflegen",
    "auftrag.planen",
    "auftrag.importieren",
    "erp_rueckmeldung.senden",
    "abweichung.melden",
    "stoerung.melden",
  ],
  werker: [
    "lesen",
    "auftrag.ausfuehren",
    "pruefung.erfassen",
    "abweichung.melden",
    "stoerung.melden",
  ],
  qualitaet: [
    "lesen",
    "rezeptur.freigeben",
    "charge.status_setzen",
    "audit_trail.lesen",
    "pruefplan.pflegen",
    "pruefung.erfassen",
    "abweichung.melden",
    "abweichung.bearbeiten",
  ],
  instandhaltung: [
    "lesen",
    "wartung.planen",
    "wartung.durchfuehren",
    "stoerung.melden",
    "stoerung.bearbeiten",
  ],
};

export function me(role: Role): Me {
  return {
    username: `demo-${role}`,
    name: `Demo ${role}`,
    roles: [role],
    permissions: PERMISSIONS[role],
    personnel_id: "00000000-0000-0000-0000-000000000001",
  };
}

/** Rendert mit Router, Query-Client, Token und angemeldetem Benutzer. */
export function renderWith(
  ui: ReactNode,
  { role = "admin", path = "/" }: { role?: Role; path?: string } = {},
) {
  const queryClient = createQueryClient();
  queryClient.setDefaultOptions({ ...queryClient.getDefaultOptions(), queries: { retry: false } });
  return render(
    <QueryClientProvider client={queryClient}>
      <AccessTokenContext.Provider value="test-token">
        <MeContext.Provider value={me(role)}>
          <MemoryRouter initialEntries={[path]}>{ui}</MemoryRouter>
        </MeContext.Provider>
      </AccessTokenContext.Provider>
    </QueryClientProvider>,
  );
}
