# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Auftragsausführung am Terminal: Istwerte, Pflichtschritte, Mengen."""

from collections.abc import Mapping, Sequence
from decimal import Decimal

from app.domain.rezeptur import Sollparameter
from app.domain.rules import DomainError


class UngueltigeIstwerteError(DomainError):
    """Istwerte passen nicht zu den Sollparametern des Schritts (422)."""


class AbweichungOhneKommentarError(DomainError):
    """Istwert außerhalb der Toleranz ohne Begründung (422)."""

    def __init__(self, parameter: list[str]) -> None:
        super().__init__(
            "Außerhalb der Toleranz: " + ", ".join(parameter) + " – bitte im Kommentar begründen"
        )
        self.parameter = parameter


class OffenePflichtschritteError(DomainError):
    """Auftrag kann nicht beendet werden, solange Pflichtschritte offen sind (409)."""

    def __init__(self, schritte: list[int]) -> None:
        super().__init__(
            "Pflichtschritte noch nicht quittiert: " + ", ".join(str(s) for s in schritte)
        )
        self.schritte = schritte


class UebernahmeError(DomainError):
    """Istwert als „von der Waage übernommen“ gemeldet, passt aber nicht zum Messwert (422)."""


MAX_MESSWERT_ALTER_S = 60.0


def pruefe_uebernahme(
    param: Sollparameter,
    istwert: Decimal,
    messwert: Decimal | None,
    qualitaet: str | None,
    alter_s: float | None,
) -> None:
    """Ein übernommener Istwert muss dem aktuellen, stabilen Messwert der Quelle entsprechen.

    So bleibt im Protokoll belegbar, dass der Wert nicht abgetippt wurde.
    """
    if param.quelle is None:
        raise UebernahmeError(f"{param.name}: hat keine Messwert-Quelle")
    if messwert is None or qualitaet is None or alter_s is None:
        raise UebernahmeError(f"{param.name}: kein Messwert von {param.quelle}")
    if qualitaet != "good":
        raise UebernahmeError(f"{param.name}: Messwert nicht stabil ({qualitaet})")
    if alter_s > MAX_MESSWERT_ALTER_S:
        raise UebernahmeError(f"{param.name}: Messwert ist {alter_s:.0f} s alt")
    if abs(messwert - istwert) > Decimal("0.000001"):
        raise UebernahmeError(f"{param.name}: Istwert {istwert} weicht vom Messwert {messwert} ab")


class MengenkorrekturError(DomainError):
    """Korrekturen ohne Begründung oder mit negativer Summe (422)."""


def abweichungen(
    sollparameter: Sequence[Sollparameter], istwerte: Mapping[str, Decimal]
) -> list[str]:
    """Namen der Parameter, deren Istwert außerhalb der Toleranz liegt.

    Für jeden Sollparameter muss genau ein Istwert vorliegen.
    """
    namen = {p.name for p in sollparameter}
    if fehlend := sorted(namen - set(istwerte)):
        raise UngueltigeIstwerteError(f"Istwert fehlt: {', '.join(fehlend)}")
    if unbekannt := sorted(set(istwerte) - namen):
        raise UngueltigeIstwerteError(f"Unbekannter Parameter: {', '.join(unbekannt)}")
    ausserhalb = []
    for p in sollparameter:
        wert = istwerte[p.name]
        if not wert.is_finite():
            raise UngueltigeIstwerteError(f"{p.name}: keine Zahl")
        if (p.toleranz_min is not None and wert < p.toleranz_min) or (
            p.toleranz_max is not None and wert > p.toleranz_max
        ):
            ausserhalb.append(p.name)
    return ausserhalb


def ensure_quittierbar(ausserhalb: list[str], kommentar: str) -> None:
    if ausserhalb and not kommentar.strip():
        raise AbweichungOhneKommentarError(ausserhalb)


def ensure_beendbar(offene_pflichtschritte: Sequence[int]) -> None:
    if offene_pflichtschritte:
        raise OffenePflichtschritteError(sorted(offene_pflichtschritte))


def neue_summen(
    bisher: tuple[Decimal, Decimal], menge: Decimal, ausschuss: Decimal, kommentar: str
) -> tuple[Decimal, Decimal]:
    """Neue Summen (Gutmenge, Ausschuss) nach einer Buchung; Korrekturen brauchen Kommentar."""
    for wert in (menge, ausschuss):
        if not wert.is_finite():
            raise MengenkorrekturError("Menge muss eine Zahl sein")
    if menge == 0 and ausschuss == 0:
        raise MengenkorrekturError("Gutmenge oder Ausschuss angeben")
    if (menge < 0 or ausschuss < 0) and not kommentar.strip():
        raise MengenkorrekturError("Korrekturbuchungen (negative Werte) brauchen einen Kommentar")
    summe = (bisher[0] + menge, bisher[1] + ausschuss)
    if summe[0] < 0 or summe[1] < 0:
        raise MengenkorrekturError("Die Summe darf nicht negativ werden")
    return summe
