# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Feinplanung: Reihenfolge der Aufträge je Linie und Vorwärtsterminierung in Schichtzeiten.

Die Planung legt die Aufträge einer Linie in ihrer Reihenfolge lückenlos hintereinander in die
Produktionsfenster (Schichten), beginnend jetzt bzw. nach dem laufenden Auftrag. Die Dauer
ergibt sich aus Restmenge und Ideal-Leistung der Rezeptur; fehlt diese, ist ab dort nichts mehr
terminierbar. Endet ein Auftrag nach seinem Termin, ist der Termin gefährdet.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from app.domain.enums import JobOrderStatus
from app.domain.rules import DomainError

PLANBAR = frozenset({JobOrderStatus.ANGELEGT, JobOrderStatus.FREIGEGEBEN})
"""Nur Aufträge, die noch nicht begonnen haben, lassen sich einplanen und umsortieren."""

HORIZONT = timedelta(days=60)
"""Weiter in die Zukunft wird nicht terminiert."""


class ReihenfolgeError(DomainError):
    """Die Reihenfolge ist ungültig, z. B. ein Auftrag doppelt oder schon begonnen (422)."""


def ensure_reihenfolge(ids: Sequence[uuid.UUID]) -> None:
    if len(ids) != len(set(ids)):
        raise ReihenfolgeError("Ein Auftrag steht mehrfach in der Reihenfolge")


def ensure_planbar(erp_nr: str, status: JobOrderStatus) -> None:
    if status not in PLANBAR:
        raise ReihenfolgeError(
            f"Auftrag {erp_nr} ist {status.value} – eingeplant werden nur angelegte "
            "und freigegebene Aufträge"
        )


@dataclass(frozen=True, slots=True)
class Arbeit:
    """Ein Auftrag aus Sicht der Terminierung."""

    id: uuid.UUID
    restmenge: Decimal
    leistung_je_h: Decimal | None
    """Ideal-Leistung der Rezeptur (Einheiten je Stunde); ``None`` = unbekannt."""
    termin: datetime | None


@dataclass(frozen=True, slots=True)
class Plan:
    id: uuid.UUID
    start: datetime | None
    ende: datetime | None
    """``None``, wenn nicht terminierbar (Ideal-Leistung fehlt, jenseits des Horizonts)."""
    gefaehrdet: bool
    """Geplantes Ende nach dem Termin."""


def dauer(restmenge: Decimal, leistung_je_h: Decimal | None) -> timedelta | None:
    if leistung_je_h is None or leistung_je_h <= 0:
        return None
    if restmenge <= 0:
        return timedelta(0)
    return timedelta(seconds=float(restmenge / leistung_je_h * 3600))


def _belegen(
    fenster: Sequence[tuple[datetime, datetime]], ab: datetime, d: timedelta
) -> tuple[datetime, datetime] | None:
    """Erste Belegung der Dauer ``d`` ab ``ab`` in den Fenstern; ``None`` jenseits der Fenster."""
    start: datetime | None = None
    rest = d
    for beginn, ende in fenster:
        if ende <= ab:
            continue
        von = max(beginn, ab)
        if start is None:
            start = von
        if rest <= ende - von:
            return start, von + rest
        rest -= ende - von
    return None


def terminieren(
    arbeiten: Sequence[Arbeit],
    fenster: Sequence[tuple[datetime, datetime]],
    ab: datetime,
) -> list[Plan]:
    """Arbeiten der Reihe nach in die Produktionsfenster legen, beginnend bei ``ab``.

    ``fenster`` sind die Produktionszeiten (z. B. Schichten), aufsteigend und überlappungsfrei.
    Ist eine Arbeit nicht terminierbar, sind es die folgenden auch nicht.
    """
    plaene: list[Plan] = []
    position: datetime | None = ab
    for a in arbeiten:
        d = dauer(a.restmenge, a.leistung_je_h)
        belegung = None if position is None or d is None else _belegen(fenster, position, d)
        if belegung is None:
            plaene.append(Plan(a.id, None, None, False))
            position = None
            continue
        start, ende = belegung
        plaene.append(Plan(a.id, start, ende, a.termin is not None and ende > a.termin))
        position = ende
    return plaene
