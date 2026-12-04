# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Abweichungsmanagement: melden, klassifizieren, untersuchen, abschließen.

Eine Abweichung entsteht manuell (Werkerterminal, Planung, Qualität) oder automatisch nach
einer Prüfung n. i. O. bzw. einer Schrittquittung außerhalb der Toleranz. Die Qualität
klassifiziert sie (gering, bedeutend, kritisch) und schließt sie mit Ursache und Maßnahme ab.
Solange sie offen ist, sperrt sie die Freigabe der betroffenen Charge.
"""

from collections.abc import Mapping, Sequence
from decimal import Decimal

from app.domain.enums import AbweichungsKlasse, AbweichungsStatus
from app.domain.rules import DomainError

MAX_TITEL = 200

TRANSITIONS: Mapping[AbweichungsStatus, frozenset[AbweichungsStatus]] = {
    AbweichungsStatus.OFFEN: frozenset(
        {AbweichungsStatus.IN_BEARBEITUNG, AbweichungsStatus.ABGESCHLOSSEN}
    ),
    AbweichungsStatus.IN_BEARBEITUNG: frozenset({AbweichungsStatus.ABGESCHLOSSEN}),
    AbweichungsStatus.ABGESCHLOSSEN: frozenset(),
}


class UngueltigeAbweichungError(DomainError):
    """Meldung oder Abschluss unvollständig (422)."""


class AbweichungAbgeschlossenError(DomainError):
    """Abgeschlossene Abweichungen sind unveränderlich (409)."""


class OffeneAbweichungError(DomainError):
    """Offene Abweichungen sperren die Freigabe einer Charge (409)."""

    def __init__(self, nummern: Sequence[str]) -> None:
        self.nummern = list(nummern)
        super().__init__(
            f"Offene Abweichung(en) {', '.join(self.nummern)} – Freigabe erst nach Abschluss"
        )


def nummer(jahr: int, lfd: int) -> str:
    """Lesbare Nummer, fortlaufend je Jahr, z. B. ``ABW-2026-0007``."""
    return f"ABW-{jahr}-{lfd:04d}"


def kuerzen(text: str, laenge: int = MAX_TITEL) -> str:
    text = " ".join(text.split())
    return text if len(text) <= laenge else text[: laenge - 1].rstrip() + "…"


def ensure_meldung(titel: str, beschreibung: str) -> None:
    if not titel.strip():
        raise UngueltigeAbweichungError("Die Abweichung braucht einen Titel")
    if len(titel.strip()) > MAX_TITEL:
        raise UngueltigeAbweichungError(f"Der Titel darf höchstens {MAX_TITEL} Zeichen haben")
    if not beschreibung.strip():
        raise UngueltigeAbweichungError("Beschreiben Sie, was abweicht")


def ensure_bearbeitbar(status: AbweichungsStatus) -> None:
    if not TRANSITIONS[status]:
        raise AbweichungAbgeschlossenError("Die Abweichung ist abgeschlossen")


def status_nach_bewertung(status: AbweichungsStatus) -> AbweichungsStatus:
    """Die erste Bearbeitung durch die Qualität nimmt eine offene Abweichung auf."""
    ensure_bearbeitbar(status)
    return AbweichungsStatus.IN_BEARBEITUNG


def ensure_abschluss(
    status: AbweichungsStatus,
    klasse: AbweichungsKlasse | None,
    ursache: str,
    massnahme: str,
) -> None:
    """Abschluss nur mit Klassifizierung, Ursache und Maßnahme."""
    ensure_bearbeitbar(status)
    fehlend = [
        name
        for name, wert in (
            ("Klasse", klasse),
            ("Ursache", ursache.strip()),
            ("Maßnahme", massnahme.strip()),
        )
        if not wert
    ]
    if fehlend:
        raise UngueltigeAbweichungError(f"Zum Abschluss fehlt: {', '.join(fehlend)}")


def ensure_freigabe_ohne_offene(offene_nummern: Sequence[str]) -> None:
    if offene_nummern:
        raise OffeneAbweichungError(offene_nummern)


def _zahl(wert: Decimal) -> str:
    return format(wert.normalize(), "f")


def toleranz(minimum: Decimal | None, maximum: Decimal | None, einheit: str) -> str:
    if minimum is not None and maximum is not None:
        text = f"{_zahl(minimum)} – {_zahl(maximum)}"
    elif minimum is not None:
        text = f"≥ {_zahl(minimum)}"
    elif maximum is not None:
        text = f"≤ {_zahl(maximum)}"
    else:
        return "ohne Grenzen"
    return f"{text} {einheit}".rstrip()


def zeile_messwerte(
    name: str,
    werte: Sequence[Decimal],
    minimum: Decimal | None,
    maximum: Decimal | None,
    einheit: str,
) -> str:
    """Eine Zeile der automatischen Beschreibung, z. B. ``Feuchte: 6.5; 6.8 (Toleranz 4 – 6 %)``."""
    ist = "; ".join(_zahl(w) for w in werte)
    return f"{name}: {ist} (Toleranz {toleranz(minimum, maximum, einheit)})"


def zeile_attributiv(name: str, fehlerhaft: int, stichprobe: int) -> str:
    return f"{name}: {fehlerhaft} von {stichprobe} fehlerhaft"


def beschreibung(kommentar: str, zeilen: Sequence[str]) -> str:
    """Kommentar des Werkers plus die abweichenden Werte."""
    return "\n\n".join(t for t in (kommentar.strip(), "\n".join(zeilen)) if t)


def titel_pruefung(material: str, merkmale: Sequence[str]) -> str:
    return kuerzen(f"Prüfung n. i. O. ({material}): {', '.join(merkmale)}")


def titel_sollwert(schritt: int, parameter: Sequence[str]) -> str:
    return kuerzen(f"Schritt {schritt} außerhalb der Toleranz: {', '.join(parameter)}")
