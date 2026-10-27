# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Wertebereiche der Domäne. Die Datenbank leitet ihre CHECK-Constraints hieraus ab."""

from enum import StrEnum


class LotStatus(StrEnum):
    GESPERRT = "gesperrt"
    FREI = "frei"
    VERBRAUCHT = "verbraucht"


class OperationsDefinitionStatus(StrEnum):
    ENTWURF = "entwurf"
    FREIGEGEBEN = "freigegeben"
    ARCHIVIERT = "archiviert"


class JobOrderStatus(StrEnum):
    ANGELEGT = "angelegt"
    FREIGEGEBEN = "freigegeben"
    LAUFEND = "laufend"
    UNTERBROCHEN = "unterbrochen"
    BEENDET = "beendet"
    ABGEBROCHEN = "abgebrochen"


class EquipmentType(StrEnum):
    WERK = "werk"
    BEREICH = "bereich"
    LINIE = "linie"
    MASCHINE = "maschine"


class MaterialRole(StrEnum):
    """Rolle eines Materials in der Stückliste einer Rezeptur."""

    VERBRAUCH = "verbrauch"
    ERZEUGNIS = "erzeugnis"


class Role(StrEnum):
    ADMIN = "admin"
    PLANER = "planer"
    WERKER = "werker"
    QUALITAET = "qualitaet"


class TagQuality(StrEnum):
    """Signalqualität nach OPC-UA-Vorbild."""

    GOOD = "good"
    UNCERTAIN = "uncertain"
    BAD = "bad"


class ChangeAction(StrEnum):
    INSERT = "INSERT"
    UPDATE = "UPDATE"
    DELETE = "DELETE"
