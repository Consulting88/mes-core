# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Anlagenimport: Zeilen einer Liste gegen die vorhandene Hierarchie prüfen und einordnen.

Die übergeordnete Einheit steht in der Zeile als Kennung oder als vollständiger Pfad und darf
in derselben Liste an beliebiger Stelle angelegt werden. Geprüft wird Ebene für Ebene (Werk,
Bereich, Linie, Maschine): Das übergeordnete Element ist dann schon eingeordnet, und ein Kreis
fällt als falsche Ebene auf, weil jede Einheit genau eine Ebene unter ihrer übergeordneten liegt.
"""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from app.domain.enums import EquipmentType, ImportErgebnis
from app.domain.rules import PARENT_TYPE, UNS_SEGMENT

KENNUNG_MAX = 64
BEZEICHNUNG_MAX = 255

EBENE: dict[str, EquipmentType] = {typ.value: typ for typ in EquipmentType}


@dataclass(frozen=True, slots=True)
class AnlagenZeile:
    """Eine Zeile der Liste, so wie sie dasteht."""

    zeile: int
    ebene: str
    kennung: str
    bezeichnung: str
    uebergeordnet: str
    """Kennung oder Pfad der übergeordneten Einheit, leer bei einem Werk."""
    formfehler: str = ""
    """Beim Einlesen erkannt; die Zeile wird nicht übernommen."""

    @property
    def typ(self) -> EquipmentType | None:
        return EBENE.get(self.ebene.lower())


@dataclass(frozen=True, slots=True)
class Anlage:
    """Vorhandenes Equipment."""

    uns_pfad: str
    typ: EquipmentType
    kennung: str
    bezeichnung: str
    aktiv: bool


@dataclass(frozen=True, slots=True)
class AnlagenErgebnis:
    zeile: int
    kennung: str
    uns_pfad: str | None
    """``None``, wenn die Zeile fehlerhaft ist."""
    ergebnis: ImportErgebnis
    meldung: str = ""


@dataclass(frozen=True, slots=True)
class NeueAnlage:
    zeile: int
    uns_pfad: str
    parent_pfad: str | None
    typ: EquipmentType
    kennung: str
    bezeichnung: str


@dataclass(slots=True)
class AnlagenPlan:
    ergebnisse: list[AnlagenErgebnis] = field(default_factory=list)
    """Je Zeile eines, nach Zeilennummer."""
    neu: list[NeueAnlage] = field(default_factory=list)
    """In der Reihenfolge des Anlegens: übergeordnete zuerst."""


@dataclass(frozen=True, slots=True)
class _Einheit:
    """Mögliche übergeordnete Einheit: vorhanden oder aus der Liste."""

    pfad: str
    typ: EquipmentType | None
    aktiv: bool = True
    zeile: int | None = None
    fehlerhaft: bool = False


class _ZeilenFehler(ValueError):
    pass


class _Pruefung:
    def __init__(self, zeilen: Sequence[AnlagenZeile], vorhanden: Iterable[Anlage]) -> None:
        self.zeilen = zeilen
        self.vorhanden = {a.uns_pfad: a for a in vorhanden}
        self.einheiten: defaultdict[str, dict[str, _Einheit]] = defaultdict(dict)
        """Kennung → Pfad → Einheit; die Liste hat Vorrang vor dem Bestand."""
        for a in self.vorhanden.values():
            self.einheiten[a.kennung][a.uns_pfad] = _Einheit(a.uns_pfad, a.typ, a.aktiv)
        self.ebenen: defaultdict[str, set[EquipmentType]] = defaultdict(set)
        """Alle Ebenen, auf denen eine Kennung vorkommt – nur für verständliche Meldungen."""
        for kennung, typ in (
            *((a.kennung, a.typ) for a in self.vorhanden.values()),
            *((z.kennung, z.typ) for z in zeilen),
        ):
            if typ is not None:
                self.ebenen[kennung].add(typ)
        self.plan = AnlagenPlan()

    def ausfuehren(self) -> AnlagenPlan:
        # Zeilen ohne gültige Ebene zuerst, damit ihre Kinder den Fehler erben.
        for typ in (None, *EquipmentType):
            for z in self.zeilen:
                if z.typ is typ:
                    self._zeile(z)
        self.plan.ergebnisse.sort(key=lambda e: e.zeile)
        return self.plan

    def _zeile(self, z: AnlagenZeile) -> None:
        fehler = _feldfehler(z)
        parent: _Einheit | None = None
        if z.typ is not None and PARENT_TYPE[z.typ] is not None and z.uebergeordnet:
            try:
                parent = self._uebergeordnet(z, PARENT_TYPE[z.typ])
            except _ZeilenFehler as exc:
                fehler.append(str(exc))
        # Auch fehlerhafte Zeilen bekommen einen Pfad: Ihre Kinder sollen sie finden, statt
        # unter einer gleichnamigen anderen Einheit zu landen.
        wurzel = parent.pfad if parent else z.uebergeordnet
        pfad = f"{wurzel}/{z.kennung}" if wurzel else z.kennung

        doppelt = self.einheiten[z.kennung].get(pfad)
        if doppelt and doppelt.zeile is not None and z.kennung:
            fehler.append(f"{pfad} steht schon in Zeile {doppelt.zeile}")
        vorhanden = self.vorhanden.get(pfad)
        if not fehler and vorhanden is None and parent and not parent.aktiv:
            fehler.append(f"{parent.pfad} ist deaktiviert – darunter kann nichts angelegt werden")

        if doppelt is None or doppelt.zeile is None:
            self.einheiten[z.kennung][pfad] = _Einheit(
                pfad,
                z.typ,
                aktiv=vorhanden is None or vorhanden.aktiv,
                zeile=z.zeile,
                fehlerhaft=bool(fehler),
            )
        if fehler or z.typ is None:
            self._ergebnis(z, None, ImportErgebnis.FEHLER, "; ".join(fehler))
        elif vorhanden is None:
            self.plan.neu.append(
                NeueAnlage(
                    z.zeile,
                    pfad,
                    parent.pfad if parent else None,
                    z.typ,
                    z.kennung,
                    z.bezeichnung,
                )
            )
            self._ergebnis(z, pfad, ImportErgebnis.ANGELEGT)
        elif not vorhanden.aktiv:
            self._ergebnis(
                z,
                pfad,
                ImportErgebnis.UEBERSPRUNGEN,
                "Schon vorhanden, aber deaktiviert – bleibt deaktiviert",
            )
        elif vorhanden.bezeichnung != z.bezeichnung:
            self._ergebnis(
                z,
                pfad,
                ImportErgebnis.UEBERSPRUNGEN,
                f"Schon vorhanden als „{vorhanden.bezeichnung}“ – wird nicht geändert",
            )
        else:
            self._ergebnis(z, pfad, ImportErgebnis.UNVERAENDERT, "Schon vorhanden")

    def _ergebnis(
        self, z: AnlagenZeile, pfad: str | None, art: ImportErgebnis, meldung: str = ""
    ) -> None:
        self.plan.ergebnisse.append(AnlagenErgebnis(z.zeile, z.kennung, pfad, art, meldung))

    def _uebergeordnet(self, z: AnlagenZeile, erwartet: EquipmentType | None) -> _Einheit:
        name = z.uebergeordnet
        gleichnamige = self.einheiten.get(name.rpartition("/")[2], {})
        if "/" in name:
            treffer = [gleichnamige[name]] if name in gleichnamige else []
        else:
            treffer = [e for e in gleichnamige.values() if e.typ in (erwartet, None)]
        if len(treffer) > 1:
            pfade = ", ".join([e.pfad for e in treffer][:3]) + (" …" if len(treffer) > 3 else "")
            raise _ZeilenFehler(
                f"Übergeordnete Einheit {name} ist mehrdeutig ({pfade}) – den ganzen Pfad angeben"
            )
        if not treffer:
            ebenen = self.ebenen.get(name, set()) if "/" not in name else set()
            if ebenen:
                raise _ZeilenFehler(
                    f"Übergeordnete Einheit {name} hat die falsche Ebene "
                    f"({'/'.join(_titel(t) for t in EquipmentType if t in ebenen)}), "
                    f"{_titel(z.typ)} gehört unter {_titel(erwartet)}"
                )
            raise _ZeilenFehler(f"Übergeordnete Einheit {name} ist unbekannt")
        [einheit] = treffer
        if einheit.fehlerhaft:
            raise _ZeilenFehler(
                f"Übergeordnete Einheit {name} ist selbst fehlerhaft (Zeile {einheit.zeile})"
            )
        if einheit.typ is not erwartet:
            raise _ZeilenFehler(
                f"Übergeordnete Einheit {name} hat die falsche Ebene ({_titel(einheit.typ)}), "
                f"{_titel(z.typ)} gehört unter {_titel(erwartet)}"
            )
        return einheit


def _titel(typ: EquipmentType | None) -> str:
    return typ.value.capitalize() if typ else "unbekannt"


def _feldfehler(z: AnlagenZeile) -> list[str]:
    """Regeln der Einzelanlage, die ohne Bestand prüfbar sind."""
    fehler = [z.formfehler] if z.formfehler else []
    if z.typ is None:
        erlaubt = ", ".join(_titel(t) for t in EquipmentType)
        fehler.append(f"Ebene {z.ebene or '(leer)'} ist unbekannt, erlaubt: {erlaubt}")
    elif PARENT_TYPE[z.typ] is None and z.uebergeordnet:
        fehler.append(f"{_titel(z.typ)} darf keine übergeordnete Einheit haben")
    elif PARENT_TYPE[z.typ] is not None and not z.uebergeordnet:
        fehler.append(f"Übergeordnete Einheit fehlt ({_titel(PARENT_TYPE[z.typ])})")
    if not z.kennung:
        fehler.append("Kennung fehlt")
    elif not UNS_SEGMENT.fullmatch(z.kennung):
        fehler.append(
            f"Kennung {z.kennung} ist ungültig: nur Kleinbuchstaben a–z, Ziffern, - und _, "
            "am Anfang Buchstabe oder Ziffer"
        )
    elif len(z.kennung) > KENNUNG_MAX:
        fehler.append(f"Kennung ist länger als {KENNUNG_MAX} Zeichen")
    if not z.bezeichnung:
        fehler.append("Bezeichnung fehlt")
    elif len(z.bezeichnung) > BEZEICHNUNG_MAX:
        fehler.append(f"Bezeichnung ist länger als {BEZEICHNUNG_MAX} Zeichen")
    return fehler


def plane_anlagen(zeilen: Sequence[AnlagenZeile], vorhanden: Iterable[Anlage]) -> AnlagenPlan:
    """Ordnet jede Zeile ein, ohne etwas zu ändern."""
    return _Pruefung(zeilen, vorhanden).ausfuehren()
