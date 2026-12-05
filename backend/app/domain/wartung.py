# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Instandhaltung: Wartungspläne nach Zeit, Betriebsstunden oder Stückzahl.

Jeder Plan zählt ab seinem Bezugszeitpunkt (Anlage bzw. letzte Durchführung). Innerhalb der
Vorwarnung vor dem Intervallende ist er bald fällig, ab dem Intervallende fällig und mehr als
die Vorwarnung darüber hinaus überfällig. Eine Durchführung setzt den Bezugszeitpunkt neu.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from app.domain.enums import Faelligkeit, IntervallArt
from app.domain.rules import DomainError

MAX_BEZEICHNUNG = 200

DRINGLICHKEIT = {
    Faelligkeit.UEBERFAELLIG: 0,
    Faelligkeit.FAELLIG: 1,
    Faelligkeit.BALD: 2,
    Faelligkeit.OK: 3,
}
"""Sortierung der Fälligkeitsliste: Dringendes zuerst."""


class UngueltigerWartungsplanError(DomainError):
    """Bezeichnung, Intervall oder Vorwarnung ungültig (422)."""


def ensure_plan(bezeichnung: str, intervall: Decimal, vorwarnung: Decimal) -> None:
    if not bezeichnung.strip():
        raise UngueltigerWartungsplanError("Der Wartungsplan braucht eine Bezeichnung")
    if len(bezeichnung.strip()) > MAX_BEZEICHNUNG:
        raise UngueltigerWartungsplanError(
            f"Die Bezeichnung darf höchstens {MAX_BEZEICHNUNG} Zeichen haben"
        )
    if intervall <= 0:
        raise UngueltigerWartungsplanError("Das Intervall muss größer als 0 sein")
    if vorwarnung < 0 or vorwarnung >= intervall:
        raise UngueltigerWartungsplanError(
            "Die Vorwarnung muss mindestens 0 und kleiner als das Intervall sein"
        )


def ensure_bezug(bezug: datetime, jetzt: datetime) -> None:
    """Die letzte Wartung kann nicht in der Zukunft liegen."""
    if bezug > jetzt:
        raise UngueltigerWartungsplanError("Die letzte Wartung kann nicht in der Zukunft liegen")


def tage(von: datetime, bis: datetime) -> Decimal:
    """Vergangene Tage (mit Bruchteil) – Zählerstand für Intervalle nach Zeit."""
    return Decimal(max((bis - von).total_seconds(), 0) / 86400).quantize(Decimal("0.001"))


def stunden(sekunden: float) -> Decimal:
    return Decimal(max(sekunden, 0) / 3600).quantize(Decimal("0.001"))


def faelligkeit(stand: Decimal, intervall: Decimal, vorwarnung: Decimal) -> Faelligkeit:
    if stand >= intervall + vorwarnung:
        return Faelligkeit.UEBERFAELLIG
    if stand >= intervall:
        return Faelligkeit.FAELLIG
    if stand >= intervall - vorwarnung:
        return Faelligkeit.BALD
    return Faelligkeit.OK


@dataclass(frozen=True, slots=True)
class Stand:
    """Zählerstand eines Plans seit dem Bezugszeitpunkt."""

    art: IntervallArt
    stand: Decimal | None
    """``None`` = nicht bestimmbar."""
    intervall: Decimal
    vorwarnung: Decimal
    bezug: datetime

    @property
    def faelligkeit(self) -> Faelligkeit | None:
        if self.stand is None:
            return None
        return faelligkeit(self.stand, self.intervall, self.vorwarnung)

    @property
    def rest(self) -> Decimal | None:
        """Bis zum Intervallende; negativ = darüber."""
        return None if self.stand is None else self.intervall - self.stand

    @property
    def faellig_am(self) -> datetime | None:
        """Nur bei Intervallen nach Zeit vorhersagbar."""
        if self.art != IntervallArt.TAGE:
            return None
        return self.bezug + timedelta(days=float(self.intervall))
