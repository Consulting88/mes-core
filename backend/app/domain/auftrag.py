# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Auftragsimport: eine Zeile aus beliebiger Quelle und ihr Ergebnis."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from app.domain.enums import ImportErgebnis


@dataclass(frozen=True, slots=True)
class AuftragsZeile:
    """Normalisierte Auftragsdaten – gleich ob aus CSV, REST oder ERP."""

    zeile: int
    """Position in der Quelle (CSV: Zeilennummer inkl. Kopfzeile, sonst 1-basiert)."""
    erp_nr: str
    material_nummer: str
    sollmenge: Decimal
    einheit: str
    termin: datetime | None = None
    """Immer zeitzonenbehaftet (UTC)."""
    linie: str | None = None
    """UNS-Pfad einer Linie oder Maschine, z. B. ``werk1/mischerei/linie1``."""


@dataclass(frozen=True, slots=True)
class ZeilenErgebnis:
    zeile: int
    erp_nr: str
    ergebnis: ImportErgebnis
    meldung: str = ""


def zaehle(ergebnisse: Iterable[ImportErgebnis]) -> dict[str, int]:
    counts = {e.value: 0 for e in ImportErgebnis}
    for ergebnis in ergebnisse:
        counts[ergebnis.value] += 1
    return counts
