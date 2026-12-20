# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Qualitätsmanagement: Prüfpläne, Prüfmerkmale, Bewertung, Fälligkeit, Freigabe, SPC.

Ein Prüfplan gehört zu einem Material und einem Anlass: Wareneingang (je angelieferter Charge)
oder Fertigung (je Auftrag, optional alle n Einheiten Gutmenge). Ein Prüfmerkmal ist
quantitativ (Messwert mit Grenzen, Stichprobe aus n Einzelwerten) oder attributiv
(i. O. / n. i. O.). Eine Prüfung hält die Ergebnisse aller Merkmale zu einem Zeitpunkt fest.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from itertools import pairwise

from app.domain.enums import MerkmalArt, PruefAnlass
from app.domain.rules import DomainError

MAX_STICHPROBE = 50


class UngueltigerPruefplanError(DomainError):
    """Prüfplan oder Prüfmerkmal widerspricht sich (422)."""


class UngueltigesPruefergebnisError(DomainError):
    """Ergebnis passt nicht zum Prüfmerkmal (422)."""


@dataclass(frozen=True, slots=True)
class Merkmal:
    name: str
    art: MerkmalArt
    einheit: str = ""
    sollwert: Decimal | None = None
    toleranz_min: Decimal | None = None
    toleranz_max: Decimal | None = None
    stichprobe: int = 1
    """Anzahl Einzelwerte je Prüfung (quantitativ) bzw. geprüfte Teile (attributiv)."""

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise UngueltigerPruefplanError("Prüfmerkmal braucht einen Namen")
        if not 1 <= self.stichprobe <= MAX_STICHPROBE:
            raise UngueltigerPruefplanError(
                f"{self.name}: Stichprobe muss zwischen 1 und {MAX_STICHPROBE} liegen"
            )
        grenzen = (self.sollwert, self.toleranz_min, self.toleranz_max)
        if self.art == MerkmalArt.ATTRIBUTIV:
            if any(g is not None for g in grenzen):
                raise UngueltigerPruefplanError(
                    f"{self.name}: attributive Merkmale haben keinen Sollwert und keine Grenzen"
                )
            return
        if self.toleranz_min is None and self.toleranz_max is None:
            raise UngueltigerPruefplanError(
                f"{self.name}: quantitative Merkmale brauchen mindestens eine Grenze"
            )
        if (
            self.toleranz_min is not None
            and self.toleranz_max is not None
            and self.toleranz_min > self.toleranz_max
        ):
            raise UngueltigerPruefplanError(f"{self.name}: Untergrenze liegt über der Obergrenze")
        if self.sollwert is not None and not (
            (self.toleranz_min is None or self.toleranz_min <= self.sollwert)
            and (self.toleranz_max is None or self.sollwert <= self.toleranz_max)
        ):
            raise UngueltigerPruefplanError(f"{self.name}: Sollwert liegt außerhalb der Grenzen")


def ensure_pruefplan(
    anlass: PruefAnlass, intervall_menge: Decimal | None, merkmale: Sequence[Merkmal]
) -> None:
    if anlass == PruefAnlass.WARENEINGANG and intervall_menge is not None:
        raise UngueltigerPruefplanError("Ein Intervall gibt es nur bei Prüfungen in der Fertigung")
    if intervall_menge is not None and intervall_menge <= 0:
        raise UngueltigerPruefplanError("Das Intervall muss größer als 0 sein")
    namen = [m.name.strip().lower() for m in merkmale]
    if len(namen) != len(set(namen)):
        raise UngueltigerPruefplanError("Prüfmerkmal-Namen sind doppelt")


# ---------- Bewertung ----------


def bewerten(merkmal: Merkmal, werte: Sequence[Decimal] = (), fehlerhaft: int = 0) -> bool:
    """i. O. (True), wenn alle Einzelwerte in den Grenzen liegen bzw. kein Teil fehlerhaft ist."""
    if merkmal.art == MerkmalArt.ATTRIBUTIV:
        if werte:
            raise UngueltigesPruefergebnisError(f"{merkmal.name}: attributiv – keine Messwerte")
        if not 0 <= fehlerhaft <= merkmal.stichprobe:
            raise UngueltigesPruefergebnisError(
                f"{merkmal.name}: fehlerhafte Teile zwischen 0 und {merkmal.stichprobe}"
            )
        return fehlerhaft == 0
    if len(werte) != merkmal.stichprobe:
        raise UngueltigesPruefergebnisError(
            f"{merkmal.name}: {merkmal.stichprobe} Einzelwert(e) erwartet, {len(werte)} erhalten"
        )
    if any(not w.is_finite() for w in werte):
        raise UngueltigesPruefergebnisError(f"{merkmal.name}: keine Zahl")
    return all(
        (merkmal.toleranz_min is None or w >= merkmal.toleranz_min)
        and (merkmal.toleranz_max is None or w <= merkmal.toleranz_max)
        for w in werte
    )


@dataclass(frozen=True, slots=True)
class Eingabe:
    """Erfasste Werte eines Prüfmerkmals: Einzelwerte (quantitativ) oder fehlerhafte Teile."""

    werte: tuple[Decimal, ...] = ()
    fehlerhaft: int = 0


@dataclass(frozen=True, slots=True)
class MerkmalErgebnis:
    merkmal: Merkmal
    eingabe: Eingabe
    io: bool


def pruefung_bewerten(
    merkmale: Sequence[Merkmal], eingaben: Mapping[str, Eingabe], kommentar: str
) -> list[MerkmalErgebnis]:
    """Bewertet eine Prüfung über alle Merkmale des Plans.

    Jedes Merkmal braucht genau eine Eingabe; ein n. i. O.-Ergebnis braucht einen Kommentar.
    """
    if not merkmale:
        raise UngueltigesPruefergebnisError("Der Prüfplan hat keine Merkmale")
    namen = {m.name for m in merkmale}
    unbekannt = sorted(set(eingaben) - namen)
    if unbekannt:
        raise UngueltigesPruefergebnisError("Unbekannte Prüfmerkmale: " + ", ".join(unbekannt))
    fehlend = [m.name for m in merkmale if m.name not in eingaben]
    if fehlend:
        raise UngueltigesPruefergebnisError("Ergebnis fehlt für: " + ", ".join(fehlend))
    ergebnisse = [
        MerkmalErgebnis(
            m,
            eingaben[m.name],
            bewerten(m, eingaben[m.name].werte, eingaben[m.name].fehlerhaft),
        )
        for m in merkmale
    ]
    if not all(e.io for e in ergebnisse) and not kommentar.strip():
        raise UngueltigesPruefergebnisError("Ein n. i. O.-Ergebnis braucht einen Kommentar")
    return ergebnisse


class FreigabeNachPruefungError(DomainError):
    """Charge kann (noch) nicht oder nur als Sonderfreigabe frei werden (409)."""


def ensure_freigabe(
    *,
    fehlend: int,
    nio: bool,
    sonderfreigabe: bool,
    offener_auftrag: str | None = None,
    vorstufen: Sequence[str] = (),
) -> None:
    """Regeln für die Freigabe einer Charge.

    Solange der erzeugende Auftrag läuft (``offener_auftrag``) oder Prüfungen fehlen, geht sie
    nie. Nach einem n. i. O.-Ergebnis oder mit gesperrten bzw. abweichenden ``vorstufen``
    (verarbeitete Chargen) geht sie nur als ausdrückliche Sonderfreigabe; ohne einen dieser
    Gründe gibt es keine Sonderfreigabe.
    """
    if offener_auftrag:
        raise FreigabeNachPruefungError(
            f"Auftrag {offener_auftrag} ist noch nicht beendet – Freigabe erst nach Auftragsende"
        )
    if fehlend:
        raise FreigabeNachPruefungError(
            f"Es fehlen noch {fehlend} Prüfung(en) – Freigabe erst nach der Prüfung"
        )
    if nio and not sonderfreigabe:
        raise FreigabeNachPruefungError(
            "Die Prüfung ist n. i. O. – Freigabe nur als Sonderfreigabe mit Begründung"
        )
    if vorstufen and not sonderfreigabe:
        raise FreigabeNachPruefungError(
            f"Verarbeitete Charge(n) {', '.join(vorstufen)} gesperrt oder mit offener Abweichung "
            "– Freigabe nur als Sonderfreigabe mit Begründung"
        )
    if sonderfreigabe and not nio and not vorstufen:
        raise FreigabeNachPruefungError(
            "Sonderfreigabe nur nach einem n. i. O.-Ergebnis oder bei gesperrter Vorstufe"
        )


def faellige_pruefungen(
    intervall_menge: Decimal | None, gutmenge: Decimal, vorhanden: int, *, am_ende: bool
) -> int:
    """Wie viele Fertigungsprüfungen eines Auftrags noch fehlen.

    Mit Intervall: eine je angefangene n Einheiten Gutmenge (die erste schon beim Start).
    Ohne Intervall: eine je Auftrag, fällig zum Auftragsende.
    """
    if intervall_menge is None:
        soll = 1 if am_ende else 0
    else:
        soll = max(1, math.ceil(gutmenge / intervall_menge)) if gutmenge > 0 else 1
    return max(0, soll - vorhanden)


# ---------- SPC ----------

# d2 für gleitende Spannweiten aus zwei Werten (Einzelwert-Regelkarte, I-MR).
D2_N2 = 1.128


@dataclass(frozen=True, slots=True)
class Regelkarte:
    mittelwert: float
    ogw: float
    """Obere Eingriffsgrenze (3 σ)."""
    ugw: float
    sigma: float
    verletzungen: tuple[tuple[int, str], ...]
    """(Index, Regel) nach Western Electric."""
    cp: float | None
    cpk: float | None


def _seiten(werte: Sequence[float], mitte: float) -> list[int]:
    return [1 if w > mitte else -1 if w < mitte else 0 for w in werte]


def western_electric(werte: Sequence[float], mitte: float, sigma: float) -> list[tuple[int, str]]:
    """Regeln 1–4: ein Punkt > 3σ; 2 von 3 > 2σ; 4 von 5 > 1σ (gleiche Seite); 8 auf einer Seite."""
    if sigma <= 0:
        return []
    z = [(w - mitte) / sigma for w in werte]
    funde: list[tuple[int, str]] = []
    seiten = _seiten(werte, mitte)
    for i in range(len(z)):
        if abs(z[i]) > 3:
            funde.append((i, "1: Punkt außerhalb 3σ"))
            continue
        for regel, fenster, anzahl, grenze in (
            ("2: 2 von 3 Punkten außerhalb 2σ", 3, 2, 2.0),
            ("3: 4 von 5 Punkten außerhalb 1σ", 5, 4, 1.0),
        ):
            if i + 1 < fenster:
                continue
            ausschnitt = z[i + 1 - fenster : i + 1]
            for seite in (1, -1):
                if (
                    sum(1 for v in ausschnitt if v * seite > grenze) >= anzahl
                    and z[i] * seite > grenze
                ):
                    funde.append((i, regel))
                    break
            else:
                continue
            break
        else:
            if i >= 7 and seiten[i] != 0 and all(s == seiten[i] for s in seiten[i - 7 : i + 1]):
                funde.append((i, "4: 8 Punkte auf einer Seite"))
    return funde


def regelkarte(
    werte: Sequence[float], usg: float | None = None, osg: float | None = None
) -> Regelkarte | None:
    """Einzelwert-Regelkarte (I-MR) mit Prozessfähigkeit; None bei weniger als 2 Werten."""
    if len(werte) < 2:
        return None
    mitte = sum(werte) / len(werte)
    spannweiten = [abs(b - a) for a, b in pairwise(werte)]
    sigma = (sum(spannweiten) / len(spannweiten)) / D2_N2
    cp = cpk = None
    if sigma > 0:
        if usg is not None and osg is not None:
            cp = (osg - usg) / (6 * sigma)
        kandidaten = [
            k
            for k in (
                (osg - mitte) / (3 * sigma) if osg is not None else None,
                (mitte - usg) / (3 * sigma) if usg is not None else None,
            )
            if k is not None
        ]
        cpk = min(kandidaten) if kandidaten else None
    return Regelkarte(
        mittelwert=mitte,
        ogw=mitte + 3 * sigma,
        ugw=mitte - 3 * sigma,
        sigma=sigma,
        verletzungen=tuple(western_electric(werte, mitte, sigma)),
        cp=cp,
        cpk=cpk,
    )
