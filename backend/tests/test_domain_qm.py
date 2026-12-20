# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Qualitätsmanagement: Merkmale, Bewertung, Fälligkeit, Regelkarte."""

from decimal import Decimal as D

import pytest

from app.domain.enums import MerkmalArt, PruefAnlass
from app.domain.qm import (
    Eingabe,
    FreigabeNachPruefungError,
    Merkmal,
    UngueltigerPruefplanError,
    UngueltigesPruefergebnisError,
    bewerten,
    ensure_freigabe,
    ensure_pruefplan,
    faellige_pruefungen,
    pruefung_bewerten,
    regelkarte,
    western_electric,
)

FEUCHTE = Merkmal("Feuchte", MerkmalArt.QUANTITATIV, "%", D(5), D(4), D(6), stichprobe=3)
OPTIK = Merkmal("Optik", MerkmalArt.ATTRIBUTIV, stichprobe=10)


@pytest.mark.parametrize(
    ("felder", "meldung"),
    [
        ({"name": " "}, "Namen"),
        ({"stichprobe": 0}, "Stichprobe"),
        ({"toleranz_min": None, "toleranz_max": None}, "mindestens eine Grenze"),
        ({"toleranz_min": D(7)}, "Untergrenze"),
        ({"sollwert": D(9)}, "Sollwert"),
    ],
)
def test_invalid_quantitative_characteristics(felder: dict[str, object], meldung: str) -> None:
    basis: dict[str, object] = {
        "name": "Feuchte",
        "art": MerkmalArt.QUANTITATIV,
        "einheit": "%",
        "sollwert": D(5),
        "toleranz_min": D(4),
        "toleranz_max": D(6),
    }
    with pytest.raises(UngueltigerPruefplanError, match=meldung):
        Merkmal(**(basis | felder))  # type: ignore[arg-type]


def test_attributive_characteristics_have_no_limits() -> None:
    with pytest.raises(UngueltigerPruefplanError, match="attributive"):
        Merkmal("Optik", MerkmalArt.ATTRIBUTIV, toleranz_max=D(1))
    assert Merkmal("Nur oben", MerkmalArt.QUANTITATIV, toleranz_max=D(1)).toleranz_min is None


def test_plan_rules() -> None:
    ensure_pruefplan(PruefAnlass.FERTIGUNG, D(100), [FEUCHTE, OPTIK])
    with pytest.raises(UngueltigerPruefplanError, match="Intervall gibt es nur"):
        ensure_pruefplan(PruefAnlass.WARENEINGANG, D(100), [FEUCHTE])
    with pytest.raises(UngueltigerPruefplanError, match="größer als 0"):
        ensure_pruefplan(PruefAnlass.FERTIGUNG, D(0), [FEUCHTE])
    with pytest.raises(UngueltigerPruefplanError, match="doppelt"):
        ensure_pruefplan(PruefAnlass.FERTIGUNG, None, [FEUCHTE, FEUCHTE])


def test_assessment() -> None:
    assert bewerten(FEUCHTE, [D(4), D(5), D(6)])
    assert not bewerten(FEUCHTE, [D(4), D(5), D("6.1")])
    assert bewerten(OPTIK, fehlerhaft=0)
    assert not bewerten(OPTIK, fehlerhaft=1)
    with pytest.raises(UngueltigesPruefergebnisError, match="3 Einzelwert"):
        bewerten(FEUCHTE, [D(5)])
    with pytest.raises(UngueltigesPruefergebnisError, match="zwischen 0 und 10"):
        bewerten(OPTIK, fehlerhaft=11)
    with pytest.raises(UngueltigesPruefergebnisError, match="keine Messwerte"):
        bewerten(OPTIK, [D(1)])


@pytest.mark.parametrize(
    ("intervall", "gut", "vorhanden", "am_ende", "erwartet"),
    [
        (None, D(0), 0, False, 0),
        (None, D(500), 0, True, 1),
        (None, D(500), 1, True, 0),
        (D(100), D(0), 0, False, 1),
        (D(100), D(100), 1, False, 0),
        (D(100), D(101), 1, False, 1),
        (D(100), D(350), 1, True, 3),
    ],
)
def test_due_inspections(
    intervall: D | None, gut: D, vorhanden: int, am_ende: bool, erwartet: int
) -> None:
    assert faellige_pruefungen(intervall, gut, vorhanden, am_ende=am_ende) == erwartet


def test_control_chart_limits_and_capability() -> None:
    karte = regelkarte([10.0, 11.0, 10.0, 11.0, 10.0], usg=7.0, osg=14.0)
    assert karte is not None
    assert karte.mittelwert == pytest.approx(10.4)
    assert karte.sigma == pytest.approx(1 / 1.128)
    assert karte.ogw == pytest.approx(10.4 + 3 / 1.128)
    assert karte.cp == pytest.approx(7 / (6 / 1.128))
    assert karte.cpk == pytest.approx((10.4 - 7) / (3 / 1.128)), "die nähere Grenze zählt"
    assert karte.verletzungen == ()
    assert regelkarte([1.0]) is None


def test_western_electric_rules() -> None:
    assert western_electric([0, 0, 4], 0, 1) == [(2, "1: Punkt außerhalb 3σ")]
    assert western_electric([2.5, 0, 2.5], 0, 1) == [(2, "2: 2 von 3 Punkten außerhalb 2σ")]
    assert western_electric([1.5, 1.5, 0, 1.5, 1.5], 0, 1) == [
        (4, "3: 4 von 5 Punkten außerhalb 1σ")
    ]
    acht = western_electric([0.5] * 8, 0, 1)
    assert acht == [(7, "4: 8 Punkte auf einer Seite")]
    assert western_electric([0.5, -0.5] * 5, 0, 1) == []


GUT = {"Feuchte": Eingabe((D("4.8"), D(5), D("5.2"))), "Optik": Eingabe(fehlerhaft=0)}


def test_inspection_covers_every_characteristic() -> None:
    ergebnisse = pruefung_bewerten([FEUCHTE, OPTIK], GUT, "")
    assert [(e.merkmal.name, e.io) for e in ergebnisse] == [("Feuchte", True), ("Optik", True)]

    with pytest.raises(UngueltigesPruefergebnisError, match="fehlt für: Optik"):
        pruefung_bewerten([FEUCHTE, OPTIK], {"Feuchte": GUT["Feuchte"]}, "")
    with pytest.raises(UngueltigesPruefergebnisError, match="Unbekannte Prüfmerkmale: Farbe"):
        pruefung_bewerten([FEUCHTE, OPTIK], {**GUT, "Farbe": Eingabe()}, "")
    with pytest.raises(UngueltigesPruefergebnisError, match="keine Merkmale"):
        pruefung_bewerten([], {}, "")


def test_failed_inspection_needs_comment() -> None:
    schlecht = {**GUT, "Optik": Eingabe(fehlerhaft=2)}
    with pytest.raises(UngueltigesPruefergebnisError, match="Kommentar"):
        pruefung_bewerten([FEUCHTE, OPTIK], schlecht, "  ")

    ergebnisse = pruefung_bewerten([FEUCHTE, OPTIK], schlecht, "Kratzer, Lieferant informiert")
    assert [e.io for e in ergebnisse] == [True, False]


@pytest.mark.parametrize(
    ("fehlend", "nio", "sonderfreigabe", "meldung"),
    [
        (0, False, False, None),
        (0, True, True, None),
        (1, False, False, "fehlen noch 1"),
        (1, True, True, "fehlen noch 1"),
        (0, True, False, "Sonderfreigabe mit Begründung"),
        (0, False, True, "nur nach einem n. i. O."),
    ],
)
def test_release_rules(fehlend: int, nio: bool, sonderfreigabe: bool, meldung: str | None) -> None:
    if meldung is None:
        ensure_freigabe(fehlend=fehlend, nio=nio, sonderfreigabe=sonderfreigabe)
    else:
        with pytest.raises(FreigabeNachPruefungError, match=meldung):
            ensure_freigabe(fehlend=fehlend, nio=nio, sonderfreigabe=sonderfreigabe)


@pytest.mark.parametrize("sonderfreigabe", [False, True])
def test_release_waits_for_the_producing_order(sonderfreigabe: bool) -> None:
    with pytest.raises(FreigabeNachPruefungError, match="A-1 ist noch nicht beendet"):
        ensure_freigabe(fehlend=0, nio=True, sonderfreigabe=sonderfreigabe, offener_auftrag="A-1")


def test_blocked_input_lots_need_a_concession() -> None:
    with pytest.raises(FreigabeNachPruefungError, match=r"CH-1, CH-2 .*Sonderfreigabe"):
        ensure_freigabe(fehlend=0, nio=False, sonderfreigabe=False, vorstufen=["CH-1", "CH-2"])
    ensure_freigabe(fehlend=0, nio=False, sonderfreigabe=True, vorstufen=["CH-1"])
