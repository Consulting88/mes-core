# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest

from app.domain.anlagenimport import Anlage, AnlagenPlan, AnlagenZeile, plane_anlagen
from app.domain.enums import EquipmentType


def _plan(text: str, *vorhanden: Anlage) -> AnlagenPlan:
    """Zeilen ``ebene kennung [übergeordnet]``; die Bezeichnung ist die Kennung."""
    zeilen = []
    for nummer, zeile in enumerate(text.strip().splitlines(), start=2):
        ebene, kennung, *parent = zeile.split()
        zeilen.append(AnlagenZeile(nummer, ebene, kennung, kennung, *(parent or [""])))
    return plane_anlagen(zeilen, vorhanden)


def _anlage(pfad: str, *, bezeichnung: str | None = None, aktiv: bool = True) -> Anlage:
    kennung = pfad.rpartition("/")[2]
    typ = list(EquipmentType)[pfad.count("/")]
    return Anlage(pfad, typ, kennung, bezeichnung or kennung, aktiv)


def _ergebnisse(plan: AnlagenPlan) -> list[tuple[int, str]]:
    return [(e.zeile, e.ergebnis.value) for e in plan.ergebnisse]


def _meldung(plan: AnlagenPlan, zeile: int) -> str:
    [ergebnis] = [e for e in plan.ergebnisse if e.zeile == zeile]
    assert (ergebnis.ergebnis, ergebnis.uns_pfad) == ("fehler", None)
    return ergebnis.meldung


def test_parents_may_follow_their_children() -> None:
    plan = _plan("""
        Maschine m1 w/b/l
        LINIE    l  b
        bereich  b  w
        Werk     w
    """)

    assert [n.uns_pfad for n in plan.neu] == ["w", "w/b", "w/b/l", "w/b/l/m1"]
    assert [n.parent_pfad for n in plan.neu] == [None, "w", "w/b", "w/b/l"]
    assert _ergebnisse(plan) == [(n, "angelegt") for n in (2, 3, 4, 5)]


def test_same_identifier_on_different_levels_is_not_ambiguous() -> None:
    plan = _plan("Werk halle\nBereich halle halle\nLinie halle halle\nMaschine halle halle")

    assert plan.neu[-1].uns_pfad == "halle/halle/halle/halle"


def test_existing_rows_are_kept() -> None:
    plan = _plan(
        "Werk w\nBereich b w\nBereich alt w\nLinie neu b",
        _anlage("w"),
        _anlage("w/b", bezeichnung="Anders"),
        _anlage("w/alt", aktiv=False),
    )

    assert _ergebnisse(plan) == [
        (2, "unveraendert"),
        (3, "uebersprungen"),
        (4, "uebersprungen"),
        (5, "angelegt"),
    ]
    assert "„Anders“" in plan.ergebnisse[1].meldung
    assert [n.uns_pfad for n in plan.neu] == ["w/b/neu"]


def test_ambiguous_parent_needs_path() -> None:
    plan = _plan(
        "Werk w2\nBereich b w2\nLinie l1 b\nLinie l2 w1/b\nLinie l3 w2/b",
        _anlage("w1"),
        _anlage("w1/b"),
    )

    assert "mehrdeutig (w1/b, w2/b)" in _meldung(plan, 4)
    assert [n.uns_pfad for n in plan.neu] == ["w2", "w2/b", "w1/b/l2", "w2/b/l3"]


@pytest.mark.parametrize(
    "text",
    [
        "Bereich a b\nBereich b a",
        "Bereich a l\nLinie l a",
        "Linie a m\nMaschine m a",
        "Bereich a a",
    ],
)
def test_cycles_are_reported(text: str) -> None:
    plan = _plan(text)

    assert plan.neu == []
    assert "falsche Ebene" in _meldung(plan, 2)
    assert all(e.ergebnis == "fehler" for e in plan.ergebnisse)


def test_wrong_level_and_unknown_parent() -> None:
    plan = _plan(
        "Werk w\nMaschine m w\nLinie l w\nBereich b fehlt\nBereich c w/fehlt\nLinie l2 w/b/l",
        _anlage("w/b/l"),
    )

    assert _meldung(plan, 3).endswith("falsche Ebene (Werk), Maschine gehört unter Linie")
    assert "falsche Ebene (Werk)" in _meldung(plan, 4)
    assert "fehlt ist unbekannt" in _meldung(plan, 5)
    assert "w/fehlt ist unbekannt" in _meldung(plan, 6)
    assert "falsche Ebene (Linie)" in _meldung(plan, 7)


def test_children_of_faulty_rows_are_not_created() -> None:
    plan = _plan("Werk w\nBereich B_ w\nLinie l B_\nMaschine m l\nBereich ok w")

    assert "Kennung B_ ist ungültig" in _meldung(plan, 3)
    assert "selbst fehlerhaft (Zeile 3)" in _meldung(plan, 4)
    assert "selbst fehlerhaft (Zeile 4)" in _meldung(plan, 5)
    assert [n.uns_pfad for n in plan.neu] == ["w", "w/ok"]


def test_children_do_not_move_to_a_namesake_of_a_faulty_row() -> None:
    """Die gemeinte Linie hat einen Tippfehler; eine gleichnamige gibt es schon in w1."""
    plan = _plan(
        "Linei l w2/b\nMaschine m1 l\nMaschine m2 w2/b/l",
        *(_anlage(p) for p in ("w1", "w1/b", "w1/b/l", "w2", "w2/b")),
    )

    assert plan.neu == []
    assert "Ebene Linei ist unbekannt" in _meldung(plan, 2)
    assert "mehrdeutig" in _meldung(plan, 3)
    assert "selbst fehlerhaft (Zeile 2)" in _meldung(plan, 4)


def test_duplicates_in_file_first_one_wins() -> None:
    plan = _plan("Werk w\nBereich b w\nBereich b w\nLinie l b")

    assert "w/b steht schon in Zeile 3" in _meldung(plan, 4)
    assert [n.zeile for n in plan.neu] == [2, 3, 5]


def test_nothing_below_deactivated() -> None:
    plan = _plan("Bereich neu w\nBereich da w", _anlage("w", aktiv=False), _anlage("w/da"))

    assert "w ist deaktiviert" in _meldung(plan, 2)
    assert _ergebnisse(plan)[1] == (3, "unveraendert")


def test_all_field_errors_of_a_row_at_once() -> None:
    plan = plane_anlagen(
        [
            AnlagenZeile(2, "", "", "", ""),
            AnlagenZeile(3, "Werk", "x" * 65, "y" * 256, "w"),
            AnlagenZeile(4, "Linie", "Linie 1", "L", ""),
        ],
        [],
    )

    assert _meldung(plan, 2) == (
        "Ebene (leer) ist unbekannt, erlaubt: Werk, Bereich, Linie, Maschine; "
        "Kennung fehlt; Bezeichnung fehlt"
    )
    assert "keine übergeordnete Einheit" in _meldung(plan, 3)
    assert "länger als 64" in _meldung(plan, 3)
    assert "länger als 255" in _meldung(plan, 3)
    assert "Übergeordnete Einheit fehlt (Bereich)" in _meldung(plan, 4)
    assert "Kennung Linie 1 ist ungültig" in _meldung(plan, 4)
