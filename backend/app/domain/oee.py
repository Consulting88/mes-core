# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""OEE = Verfügbarkeit × Leistung × Qualität je Linie und Zeitfenster (Schicht oder Tag).

Grundlage sind die Buchungen am Terminal:

* Belegt ist eine Linie, solange ein Auftrag läuft oder unterbrochen ist (Start bis Ende).
* Geplante Stillstände (Pause, Rüsten nach Plan …) verkürzen die Belegungszeit, ungeplante
  die Laufzeit. Zeit ohne Auftrag ist kein Verlust, wird aber ausgewiesen.
* Leistung = (Gutmenge + Ausschuss) × Idealtaktzeit ÷ Laufzeit; die Idealleistung steht an
  der Rezeptur des Auftrags. Mengen zählen in dem Fenster, in dem sie gebucht wurden.
* Qualität = Gutmenge ÷ (Gutmenge + Ausschuss).

Offene Intervalle (laufender Auftrag, andauernder Stillstand) zählen bis ``jetzt``.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Literal
from zoneinfo import ZoneInfo

from app.domain.rules import DomainError


class SchichtmodellError(DomainError):
    """Schichtdefinition ist widersprüchlich (doppelte Namen, Überschneidungen)."""


class ZeitraumError(DomainError):
    """Ungültiger Auswertungszeitraum (422)."""


MAX_ZEITRAUM = timedelta(days=31)

Hinweis = Literal["ideal_leistung_fehlt", "leistung_ueber_100"]


# ---------- Schichtmodell ----------


@dataclass(frozen=True, slots=True)
class Schicht:
    name: str
    beginn: time
    ende: time
    """Liegt ``ende`` nicht nach ``beginn``, endet die Schicht am Folgetag (Nachtschicht)."""

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise SchichtmodellError("Schicht braucht einen Namen")
        if self.beginn == self.ende:
            raise SchichtmodellError(f"{self.name}: Beginn und Ende sind gleich")

    @property
    def _minuten(self) -> tuple[int, int]:
        b = self.beginn.hour * 60 + self.beginn.minute
        e = self.ende.hour * 60 + self.ende.minute
        return b, e if e > b else e + 1440


def pruefe_schichtmodell(schichten: Sequence[Schicht]) -> None:
    namen = [s.name for s in schichten]
    if len(namen) != len(set(namen)):
        raise SchichtmodellError("Schichtnamen sind doppelt")
    for i, a in enumerate(schichten):
        ab, ae = a._minuten
        for b in schichten[i + 1 :]:
            bb, be = b._minuten
            # Auf einem 48-h-Band vergleichen, damit Nachtschichten mitgeprüft werden.
            for versatz in (-1440, 0, 1440):
                if ab < be + versatz and bb + versatz < ae:
                    raise SchichtmodellError(f"Schichten {a.name} und {b.name} überschneiden sich")


@dataclass(frozen=True, slots=True)
class Fenster:
    name: str
    """Schichtname, bei Tagesauswertung leer."""
    datum: date
    """Produktionstag (Werkszeit) – bei der Nachtschicht der Tag des Schichtbeginns."""
    beginn: datetime
    ende: datetime


def _lokal(tag: date, uhrzeit: time, zone: ZoneInfo) -> datetime:
    """Werkszeit → UTC. Gerechnet wird nur in UTC: Python vergleicht und subtrahiert Zeiten
    derselben Zone nach Wanduhr, das ginge bei der Zeitumstellung um eine Stunde fehl."""
    return datetime.combine(tag, uhrzeit, tzinfo=zone).astimezone(UTC)


def _tage(von: datetime, bis: datetime, zone: ZoneInfo) -> list[date]:
    erster = von.astimezone(zone).date() - timedelta(days=1)
    letzter = bis.astimezone(zone).date()
    return [erster + timedelta(days=i) for i in range((letzter - erster).days + 1)]


def pruefe_zeitraum(von: datetime, bis: datetime) -> None:
    if von.tzinfo is None or bis.tzinfo is None:
        raise ZeitraumError("von und bis brauchen eine Zeitzone")
    if bis <= von:
        raise ZeitraumError("bis muss nach von liegen")
    if bis - von > MAX_ZEITRAUM:
        raise ZeitraumError(f"Zeitraum höchstens {MAX_ZEITRAUM.days} Tage")


def schichtfenster(
    schichten: Sequence[Schicht], zone: ZoneInfo, von: datetime, bis: datetime
) -> list[Fenster]:
    """Alle Schichten, die ``[von, bis)`` berühren, auf den Zeitraum zugeschnitten."""
    von, bis = von.astimezone(UTC), bis.astimezone(UTC)
    fenster: list[Fenster] = []
    for tag in _tage(von, bis, zone):
        for s in schichten:
            ende_tag = tag if s.ende > s.beginn else tag + timedelta(days=1)
            beginn, ende = _lokal(tag, s.beginn, zone), _lokal(ende_tag, s.ende, zone)
            if beginn < bis and von < ende:
                fenster.append(Fenster(s.name, tag, max(beginn, von), min(ende, bis)))
    return sorted(fenster, key=lambda f: f.beginn)


def tagesfenster(zone: ZoneInfo, von: datetime, bis: datetime) -> list[Fenster]:
    von, bis = von.astimezone(UTC), bis.astimezone(UTC)
    fenster: list[Fenster] = []
    for tag in _tage(von, bis, zone):
        beginn = _lokal(tag, time(0), zone)
        ende = _lokal(tag + timedelta(days=1), time(0), zone)
        if beginn < bis and von < ende:
            fenster.append(Fenster("", tag, max(beginn, von), min(ende, bis)))
    return fenster


def aktuelle_schicht(
    schichten: Sequence[Schicht], zone: ZoneInfo, jetzt: datetime
) -> Fenster | None:
    """Die laufende Schicht in voller Länge oder ``None`` (Lücke im Schichtmodell)."""
    jetzt = jetzt.astimezone(UTC)
    for tag in _tage(jetzt, jetzt, zone):
        for s in schichten:
            ende_tag = tag if s.ende > s.beginn else tag + timedelta(days=1)
            beginn, ende = _lokal(tag, s.beginn, zone), _lokal(ende_tag, s.ende, zone)
            if beginn <= jetzt < ende:
                return Fenster(s.name, tag, beginn, ende)
    return None


def zeitraum_vorgabe(
    vorgabe: str, schichten: Sequence[Schicht], zone: ZoneInfo, jetzt: datetime
) -> tuple[datetime, datetime]:
    """Zeitraum für ``schicht`` (laufende Schicht), ``heute`` oder ``7tage`` (heute und die
    sechs Tage davor) in Werkszeit. In einer Schichtlücke gilt statt der Schicht die letzte
    Stunde."""
    heute = jetzt.astimezone(zone).date()
    morgen = _lokal(heute + timedelta(days=1), time(0), zone)
    match vorgabe:
        case "schicht":
            schicht = aktuelle_schicht(schichten, zone, jetzt)
            if schicht is None:
                return jetzt - timedelta(hours=1), jetzt
            return schicht.beginn, schicht.ende
        case "heute":
            return _lokal(heute, time(0), zone), morgen
        case "7tage":
            return _lokal(heute - timedelta(days=6), time(0), zone), morgen
    raise ZeitraumError(f"Unbekannte Zeitraum-Vorgabe {vorgabe!r}")


# ---------- Eingangsdaten ----------


@dataclass(frozen=True, slots=True)
class Belegung:
    """Laufzeit eines Auftrags an der Linie (Rückmeldung Start bis Ende)."""

    beginn: datetime
    ende: datetime | None


@dataclass(frozen=True, slots=True)
class Stillstand:
    beginn: datetime
    ende: datetime | None
    grund_code: str
    grund_bezeichnung: str
    geplant: bool


@dataclass(frozen=True, slots=True)
class Buchung:
    zeitpunkt: datetime
    gutmenge: Decimal
    ausschuss: Decimal
    ideal_leistung_je_h: Decimal | None
    """Aus der Rezeptur des Auftrags; ``None`` = unbekannt, Leistung nicht berechenbar."""


# ---------- Intervallrechnung ----------

_Intervall = tuple[datetime, datetime]


def _zuschneiden(
    intervalle: Iterable[tuple[datetime, datetime | None]], beginn: datetime, ende: datetime
) -> list[_Intervall]:
    """Auf ``[beginn, ende)`` zuschneiden und zu disjunkten, sortierten Intervallen vereinen."""
    teile = sorted(
        (max(b, beginn), min(e or ende, ende))
        for b, e in intervalle
        if b < ende and (e or ende) > beginn
    )
    vereint: list[_Intervall] = []
    for b, e in teile:
        if b >= e:
            continue
        if vereint and b <= vereint[-1][1]:
            vereint[-1] = (vereint[-1][0], max(vereint[-1][1], e))
        else:
            vereint.append((b, e))
    return vereint


def _dauer(intervalle: Iterable[_Intervall]) -> float:
    return sum((e - b).total_seconds() for b, e in intervalle)


def _schnitt(a: Sequence[_Intervall], b: Sequence[_Intervall]) -> list[_Intervall]:
    return [(max(x[0], y[0]), min(x[1], y[1])) for x in a for y in b if x[0] < y[1] and y[0] < x[1]]


# ---------- Kennzahlen ----------


@dataclass(frozen=True, slots=True)
class Kennzahlen:
    fenster_s: float
    """Ausgewertete Zeit (bis ``jetzt``)."""
    belegt_s: float
    geplanter_stillstand_s: float
    ungeplanter_stillstand_s: float
    gutmenge: Decimal
    ausschuss: Decimal
    ideal_zeit_s: float | None

    @property
    def belegungszeit_s(self) -> float:
        """Geplante Produktionszeit: belegt abzüglich geplanter Stillstände."""
        return self.belegt_s - self.geplanter_stillstand_s

    @property
    def laufzeit_s(self) -> float:
        return self.belegungszeit_s - self.ungeplanter_stillstand_s

    @property
    def ohne_auftrag_s(self) -> float:
        return self.fenster_s - self.belegt_s

    @property
    def verfuegbarkeit(self) -> float | None:
        return self.laufzeit_s / self.belegungszeit_s if self.belegungszeit_s > 0 else None

    @property
    def leistung(self) -> float | None:
        """Nicht gekappt: über 1 deutet auf eine zu niedrig angesetzte Idealleistung."""
        if self.ideal_zeit_s is None or self.laufzeit_s <= 0:
            return None
        return self.ideal_zeit_s / self.laufzeit_s

    @property
    def qualitaet(self) -> float | None:
        gesamt = self.gutmenge + self.ausschuss
        if gesamt <= 0:
            return None
        return min(1.0, max(0.0, float(self.gutmenge / gesamt)))

    @property
    def hinweise(self) -> list[Hinweis]:
        """Auffälligkeiten als Codes (Übersetzung im Frontend)."""
        hinweise: list[Hinweis] = []
        if self.ideal_zeit_s is None:
            hinweise.append("ideal_leistung_fehlt")
        elif (self.leistung or 0) > 1:
            hinweise.append("leistung_ueber_100")
        return hinweise

    @property
    def oee(self) -> float | None:
        v, lst, q = self.verfuegbarkeit, self.leistung, self.qualitaet
        if 0 in (v, lst, q):
            return 0.0
        if v is None or lst is None or q is None:
            return None
        return v * lst * q


def kennzahlen(
    beginn: datetime,
    ende: datetime,
    jetzt: datetime,
    belegungen: Iterable[Belegung],
    stillstaende: Iterable[Stillstand],
    buchungen: Iterable[Buchung],
) -> Kennzahlen:
    """Kennzahlen einer Linie im Fenster ``[beginn, ende)``; Zeit nach ``jetzt`` zählt nicht."""
    ende = max(beginn, min(ende, jetzt))
    stillstaende = list(stillstaende)
    belegt = _zuschneiden(((b.beginn, b.ende) for b in belegungen), beginn, ende)
    geplant = _zuschneiden(((s.beginn, s.ende) for s in stillstaende if s.geplant), beginn, ende)
    ungeplant = _zuschneiden(
        ((s.beginn, s.ende) for s in stillstaende if not s.geplant), beginn, ende
    )
    geplant_belegt = _schnitt(geplant, belegt)
    ungeplant_belegt = _schnitt(ungeplant, belegt)
    # Überlappen geplante und ungeplante Stillstände, zählt die Zeit als geplant.
    ungeplant_s = _dauer(ungeplant_belegt) - _dauer(_schnitt(ungeplant_belegt, geplant))

    gut = aus = Decimal(0)
    ideal: Decimal | None = Decimal(0)
    for b in buchungen:
        if not beginn <= b.zeitpunkt < ende:
            continue
        gut += b.gutmenge
        aus += b.ausschuss
        menge = b.gutmenge + b.ausschuss
        if ideal is not None and menge != 0:
            if b.ideal_leistung_je_h is None or b.ideal_leistung_je_h <= 0:
                ideal = None
            else:
                ideal += menge / b.ideal_leistung_je_h * 3600
    return Kennzahlen(
        fenster_s=(ende - beginn).total_seconds(),
        belegt_s=_dauer(belegt),
        geplanter_stillstand_s=_dauer(geplant_belegt),
        ungeplanter_stillstand_s=ungeplant_s,
        gutmenge=gut,
        ausschuss=aus,
        ideal_zeit_s=None if ideal is None else max(0.0, float(ideal)),
    )


# ---------- Stillstands-Pareto ----------


@dataclass(frozen=True, slots=True)
class ParetoEintrag:
    grund_code: str
    grund_bezeichnung: str
    dauer_s: float
    anzahl: int
    anteil: float
    kumuliert: float


def pareto(
    stillstaende: Iterable[Stillstand], beginn: datetime, ende: datetime, jetzt: datetime
) -> list[ParetoEintrag]:
    """Ungeplante Stillstände je Grund, längste zuerst, mit kumuliertem Anteil."""
    ende = max(beginn, min(ende, jetzt))
    summen: dict[str, tuple[str, float, int]] = {}
    for s in stillstaende:
        if s.geplant:
            continue
        teil = _zuschneiden([(s.beginn, s.ende)], beginn, ende)
        if not teil:
            continue
        bez, dauer, anzahl = summen.get(s.grund_code, (s.grund_bezeichnung, 0.0, 0))
        summen[s.grund_code] = (bez, dauer + _dauer(teil), anzahl + 1)
    gesamt = sum(d for _, d, _ in summen.values())
    eintraege: list[ParetoEintrag] = []
    kumuliert = 0.0
    for code, (bez, dauer, anzahl) in sorted(summen.items(), key=lambda kv: (-kv[1][1], kv[0])):
        anteil = dauer / gesamt if gesamt > 0 else 0.0
        kumuliert += anteil
        eintraege.append(ParetoEintrag(code, bez, dauer, anzahl, anteil, min(1.0, kumuliert)))
    return eintraege
