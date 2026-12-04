# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Abweichungsmanagement: Meldung, Bearbeitung, Abschluss, Freigabesperre."""

from decimal import Decimal as D

import pytest

from app.domain.abweichung import (
    MAX_TITEL,
    AbweichungAbgeschlossenError,
    OffeneAbweichungError,
    UngueltigeAbweichungError,
    beschreibung,
    ensure_abschluss,
    ensure_bearbeitbar,
    ensure_freigabe_ohne_offene,
    ensure_meldung,
    kuerzen,
    nummer,
    status_nach_bewertung,
    titel_pruefung,
    titel_sollwert,
    toleranz,
    zeile_attributiv,
    zeile_messwerte,
)
from app.domain.enums import AbweichungsKlasse, AbweichungsStatus

OFFEN = AbweichungsStatus.OFFEN
IN_BEARBEITUNG = AbweichungsStatus.IN_BEARBEITUNG
ABGESCHLOSSEN = AbweichungsStatus.ABGESCHLOSSEN


def test_number_is_padded_per_year() -> None:
    assert nummer(2026, 7) == "ABW-2026-0007"
    assert nummer(2027, 12345) == "ABW-2027-12345"


@pytest.mark.parametrize(
    ("titel", "beschreibung", "meldung"),
    [
        (" ", "Dichtung undicht", "Titel"),
        ("x" * (MAX_TITEL + 1), "Dichtung undicht", "höchstens"),
        ("Dichtung", "  ", "Beschreiben"),
    ],
)
def test_incomplete_report_is_rejected(titel: str, beschreibung: str, meldung: str) -> None:
    with pytest.raises(UngueltigeAbweichungError, match=meldung):
        ensure_meldung(titel, beschreibung)


def test_complete_report_is_accepted() -> None:
    ensure_meldung("Dichtung undicht", "Am Mischer tropft Öl")


def test_first_assessment_takes_over_open_deviation() -> None:
    assert status_nach_bewertung(OFFEN) == IN_BEARBEITUNG
    assert status_nach_bewertung(IN_BEARBEITUNG) == IN_BEARBEITUNG


def test_closed_deviation_is_immutable() -> None:
    with pytest.raises(AbweichungAbgeschlossenError):
        ensure_bearbeitbar(ABGESCHLOSSEN)
    with pytest.raises(AbweichungAbgeschlossenError):
        status_nach_bewertung(ABGESCHLOSSEN)


def test_closing_needs_class_cause_and_action() -> None:
    with pytest.raises(UngueltigeAbweichungError, match="Klasse, Ursache, Maßnahme"):
        ensure_abschluss(OFFEN, None, " ", "")
    with pytest.raises(UngueltigeAbweichungError, match=r"fehlt: Maßnahme$"):
        ensure_abschluss(IN_BEARBEITUNG, AbweichungsKlasse.GERING, "Bedienfehler", " ")


def test_closing_works_from_open_and_in_progress() -> None:
    for status in (OFFEN, IN_BEARBEITUNG):
        ensure_abschluss(status, AbweichungsKlasse.BEDEUTEND, "Sensor verschmutzt", "Gereinigt")


def test_closed_deviation_cannot_be_closed_again() -> None:
    with pytest.raises(AbweichungAbgeschlossenError):
        ensure_abschluss(ABGESCHLOSSEN, AbweichungsKlasse.GERING, "x", "y")


def test_open_deviations_block_release() -> None:
    ensure_freigabe_ohne_offene([])
    with pytest.raises(OffeneAbweichungError, match="ABW-2026-0001, ABW-2026-0002") as info:
        ensure_freigabe_ohne_offene(["ABW-2026-0001", "ABW-2026-0002"])
    assert info.value.nummern == ["ABW-2026-0001", "ABW-2026-0002"]


def test_automatic_titles() -> None:
    assert titel_pruefung("RM-PAPRIKA", ["Feuchte", "Optik"]) == (
        "Prüfung n. i. O. (RM-PAPRIKA): Feuchte, Optik"
    )
    assert titel_sollwert(3, ["Temperatur"]) == "Schritt 3 außerhalb der Toleranz: Temperatur"


def test_description_lines() -> None:
    assert zeile_messwerte("Feuchte", [D("6.50"), D("6.8")], D(4), D(6), "%") == (
        "Feuchte: 6.5; 6.8 (Toleranz 4 – 6 %)"
    )
    assert zeile_messwerte("Temperatur", [D(85)], None, D(80), "°C") == (
        "Temperatur: 85 (Toleranz ≤ 80 °C)"
    )
    assert toleranz(D("0.5"), None, "") == "≥ 0.5"
    assert toleranz(None, None, "bar") == "ohne Grenzen"
    assert zeile_attributiv("Optik", 3, 10) == "Optik: 3 von 10 fehlerhaft"
    assert beschreibung(" Feucht angeliefert ", ["a", "b"]) == "Feucht angeliefert\n\na\nb"
    assert beschreibung("", ["a"]) == "a"


def test_long_titles_are_shortened() -> None:
    titel = titel_sollwert(1, [f"Parameter {i}" for i in range(40)])
    assert len(titel) == MAX_TITEL
    assert titel.endswith("…")
    assert kuerzen("  a \n b  ") == "a b"
