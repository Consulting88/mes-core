# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Berechtigungen je Rolle.

Endpunkte prüfen Berechtigungen, nie Rollen direkt – ändert sich die Zuordnung,
wird nur ``ROLE_PERMISSIONS`` angepasst.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum

from app.domain.enums import Role


class Permission(StrEnum):
    LESEN = "lesen"
    STAMMDATEN_PFLEGEN = "stammdaten.pflegen"
    REZEPTUR_FREIGEBEN = "rezeptur.freigeben"
    AUFTRAG_PLANEN = "auftrag.planen"
    AUFTRAG_IMPORTIEREN = "auftrag.importieren"
    AUFTRAG_AUSFUEHREN = "auftrag.ausfuehren"
    CHARGE_STATUS_SETZEN = "charge.status_setzen"
    ERP_RUECKMELDUNG_SENDEN = "erp_rueckmeldung.senden"
    BENUTZER_VERWALTEN = "benutzer.verwalten"
    AUDIT_TRAIL_LESEN = "audit_trail.lesen"
    """Änderungslog einsehen und exportieren (z. B. Audit Trail des Compliance-Moduls)."""
    PRUEFPLAN_PFLEGEN = "pruefplan.pflegen"
    """Prüfpläne und Prüfmerkmale anlegen und ändern (Qualitätsmanagement)."""
    PRUEFUNG_ERFASSEN = "pruefung.erfassen"
    """Prüfergebnisse erfassen (Fertigung am Terminal, Wareneingang)."""


ROLE_PERMISSIONS: Mapping[Role, frozenset[Permission]] = {
    Role.ADMIN: frozenset(Permission),
    Role.PLANER: frozenset(
        {
            Permission.LESEN,
            Permission.STAMMDATEN_PFLEGEN,
            Permission.AUFTRAG_PLANEN,
            Permission.AUFTRAG_IMPORTIEREN,
            Permission.ERP_RUECKMELDUNG_SENDEN,
        }
    ),
    Role.WERKER: frozenset(
        {Permission.LESEN, Permission.AUFTRAG_AUSFUEHREN, Permission.PRUEFUNG_ERFASSEN}
    ),
    # Vier-Augen-Prinzip: Freigaben liegen bei der Qualität, nicht bei der Planung.
    Role.QUALITAET: frozenset(
        {
            Permission.LESEN,
            Permission.REZEPTUR_FREIGEBEN,
            Permission.CHARGE_STATUS_SETZEN,
            Permission.AUDIT_TRAIL_LESEN,
            Permission.PRUEFPLAN_PFLEGEN,
            Permission.PRUEFUNG_ERFASSEN,
        }
    ),
    # Absichtlich ohne LESEN: ein entwendetes Middleware-Secret öffnet nur den Import.
    Role.ERP_IMPORT: frozenset({Permission.AUFTRAG_IMPORTIEREN}),
}


def permissions_for(roles: Iterable[Role]) -> frozenset[Permission]:
    result: set[Permission] = set()
    for role in roles:
        result |= ROLE_PERMISSIONS[role]
    return frozenset(result)


@dataclass(frozen=True, slots=True)
class Principal:
    """Angemeldeter Benutzer, wie ihn der Identity Provider bestätigt."""

    subject: str
    username: str
    name: str
    roles: frozenset[Role]

    @property
    def permissions(self) -> frozenset[Permission]:
        return permissions_for(self.roles)

    def can(self, permission: Permission) -> bool:
        return permission in self.permissions
