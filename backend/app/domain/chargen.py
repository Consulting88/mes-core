# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Chargen: Status, Verbrauch am Auftrag, Sollmengen der Stückliste."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from uuid import UUID

from app.domain.enums import LotStatus
from app.domain.rules import DomainError


class ChargeNichtVerwendbarError(DomainError):
    """Charge gesperrt, abgelaufen oder ohne ausreichenden Bestand (409)."""


class VerbrauchError(DomainError):
    """Verbrauchsbuchung ungültig, z. B. Korrektur ohne Kommentar (422)."""


class StatuswechselError(DomainError):
    """Statuswechsel nicht erlaubt oder ohne Begründung (422)."""


class OffeneChargenpositionenError(DomainError):
    """Auftrag kann nicht beendet werden, solange chargenpflichtige Rohstoffe fehlen (409)."""

    def __init__(self, materialien: list[str]) -> None:
        super().__init__("Kein Chargenverbrauch gebucht für: " + ", ".join(materialien))
        self.materialien = materialien


ERLAUBTE_STATUS = {LotStatus.GESPERRT, LotStatus.FREI}


def ensure_statuswechsel(alt: str, neu: str, kommentar: str) -> None:
    if neu not in ERLAUBTE_STATUS:
        raise StatuswechselError(f"Status {neu!r} kann nicht von Hand gesetzt werden")
    if alt == neu:
        raise StatuswechselError(f"Charge ist bereits {neu}")
    if not kommentar.strip():
        raise StatuswechselError("Sperren und Freigeben brauchen eine Begründung")


def ensure_verbrauchbar(
    *, status: str, verfall: date | None, heute: date, bestand: Decimal, menge: Decimal
) -> None:
    """Prüft eine Entnahme (``menge`` > 0) aus einer Charge."""
    if status != LotStatus.FREI:
        raise ChargeNichtVerwendbarError(f"Charge ist {status} und darf nicht verbraucht werden")
    if verfall is not None and verfall < heute:
        raise ChargeNichtVerwendbarError(f"Charge ist seit {verfall.isoformat()} abgelaufen")
    if menge > bestand:
        raise ChargeNichtVerwendbarError(
            f"Bestand reicht nicht: {bestand} verfügbar, {menge} gebucht"
        )


def ensure_verbrauch(menge: Decimal, kommentar: str, bisher_aus_charge: Decimal) -> None:
    """Regeln für eine Verbrauchsbuchung; negative Mengen sind Korrekturen (Rückgabe)."""
    if not menge.is_finite() or menge == 0:
        raise VerbrauchError("Menge muss eine Zahl ungleich 0 sein")
    if menge < 0:
        if not kommentar.strip():
            raise VerbrauchError("Korrekturen (negative Mengen) brauchen einen Kommentar")
        if bisher_aus_charge + menge < 0:
            raise VerbrauchError(
                f"Aus dieser Charge wurden nur {bisher_aus_charge} verbraucht – "
                "mehr kann nicht zurückgebucht werden"
            )


@dataclass(frozen=True, slots=True)
class Position:
    """Rohstoff laut Stückliste, auf die Auftragsmenge umgerechnet."""

    material_id: UUID
    nummer: str
    bezeichnung: str
    einheit: str
    chargenpflichtig: bool
    soll: Decimal


def sollmengen(
    positionen: Sequence[tuple[UUID, str, str, str, bool, Decimal]],
    erzeugnis_menge: Decimal | None,
    auftragsmenge: Decimal,
) -> list[Position]:
    """Stücklistenmenge × Auftragsmenge / Bezugsmenge des Erzeugnisses (ohne Erzeugnis: 1)."""
    faktor = auftragsmenge / erzeugnis_menge if erzeugnis_menge else Decimal(1)
    return [
        Position(
            material_id,
            nummer,
            bez,
            einheit,
            pflicht,
            (menge * faktor).quantize(Decimal("0.000001")),
        )
        for material_id, nummer, bez, einheit, pflicht, menge in positionen
    ]


def offene_chargenpositionen(
    positionen: Sequence[Position], verbraucht: Mapping[UUID, Decimal]
) -> list[str]:
    """Chargenpflichtige Rohstoffe ohne gebuchten Verbrauch (Materialnummern)."""
    return [
        p.nummer
        for p in positionen
        if p.chargenpflichtig and verbraucht.get(p.material_id, Decimal(0)) <= 0
    ]


def ensure_chargen_vollstaendig(offene: Sequence[str]) -> None:
    if offene:
        raise OffeneChargenpositionenError(list(offene))
