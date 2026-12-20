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
    INSTANDHALTUNG = "instandhaltung"
    ERP_IMPORT = "erp_import"
    """Technische Rolle für ERP-Middleware (Client-Credentials), darf nur Aufträge importieren."""


class TagQuality(StrEnum):
    """Signalqualität nach OPC-UA-Vorbild."""

    GOOD = "good"
    UNCERTAIN = "uncertain"
    BAD = "bad"


class ImportQuelle(StrEnum):
    CSV = "csv"
    REST = "rest"
    ERP = "erp"


class ImportErgebnis(StrEnum):
    ANGELEGT = "angelegt"
    AKTUALISIERT = "aktualisiert"
    UNVERAENDERT = "unveraendert"
    UEBERSPRUNGEN = "uebersprungen"
    FEHLER = "fehler"


class ChangeAction(StrEnum):
    INSERT = "INSERT"
    UPDATE = "UPDATE"
    DELETE = "DELETE"


class RueckmeldeArt(StrEnum):
    """Art einer ERP-Rückmeldung in der Outbox."""

    MENGE = "menge"
    VERBRAUCH = "verbrauch"
    ABSCHLUSS = "abschluss"


class RueckmeldeStatus(StrEnum):
    OFFEN = "offen"
    GESENDET = "gesendet"
    FEHLER = "fehler"
    """Letzter Versuch gescheitert, nächster Versuch ist geplant."""
    AUFGEGEBEN = "aufgegeben"
    """Maximale Versuchszahl erreicht; nur noch manuell erneut senden."""
    UNKLAR = "unklar"
    """Buchung begonnen, Ausgang unbekannt: nur noch im ERP suchen, sonst entscheidet ein Mensch."""


class PruefAnlass(StrEnum):
    """Wann ein Prüfplan greift."""

    WARENEINGANG = "wareneingang"
    """Je angelieferter Charge des Materials; die Charge bleibt bis zum Entscheid gesperrt."""
    FERTIGUNG = "fertigung"
    """Je Auftrag des Materials (Erzeugnis), optional alle n Einheiten Gutmenge."""


class MerkmalArt(StrEnum):
    QUANTITATIV = "quantitativ"
    ATTRIBUTIV = "attributiv"


class AbweichungsStatus(StrEnum):
    OFFEN = "offen"
    IN_BEARBEITUNG = "in_bearbeitung"
    """Von der Qualität aufgenommen (klassifiziert, Ursache wird untersucht)."""
    ABGESCHLOSSEN = "abgeschlossen"


class AbweichungsKlasse(StrEnum):
    """Bewertung nach Auswirkung auf Produktqualität (GMP: minor, major, critical)."""

    GERING = "gering"
    BEDEUTEND = "bedeutend"
    KRITISCH = "kritisch"


class AbweichungsQuelle(StrEnum):
    MANUELL = "manuell"
    PRUEFUNG = "pruefung"
    """Automatisch nach einer Prüfung n. i. O."""
    SOLLWERT = "sollwert"
    """Automatisch nach einer Schrittquittung mit Istwerten außerhalb der Toleranz."""


class IntervallArt(StrEnum):
    """Worauf das Wartungsintervall zählt."""

    TAGE = "tage"
    BETRIEBSSTUNDEN = "betriebsstunden"
    """Laufzeit: Aufträge an der Linie abzüglich Stillstände (wie in der OEE)."""
    STUECKZAHL = "stueckzahl"
    """Gebuchte Menge (Gutmenge + Ausschuss) in der Einheit der Materialien."""


class Faelligkeit(StrEnum):
    OK = "ok"
    BALD = "bald"
    """Innerhalb der Vorwarnung vor dem Intervallende."""
    FAELLIG = "faellig"
    UEBERFAELLIG = "ueberfaellig"
    """Mehr als die Vorwarnung über das Intervallende hinaus."""


class StoerungStatus(StrEnum):
    OFFEN = "offen"
    IN_ARBEIT = "in_arbeit"
    BEHOBEN = "behoben"
