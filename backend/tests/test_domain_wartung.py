# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Wartungspläne: Prüfung, Zählerstand, Fälligkeit."""

from datetime import UTC, datetime
from decimal import Decimal as D

import pytest

from app.domain.enums import Faelligkeit, IntervallArt
from app.domain.wartung import (
    DRINGLICHKEIT,
    MAX_BEZEICHNUNG,
    Stand,
    UngueltigerWartungsplanError,
    ensure_bezug,
    ensure_plan,
    faelligkeit,
    stunden,
    tage,
)

T0 = datetime(2026, 12, 1, 6, tzinfo=UTC)


@pytest.mark.parametrize(
    ("bezeichnung", "intervall", "vorwarnung", "meldung"),
    [
        (" ", "30", "3", "Bezeichnung"),
        ("x" * (MAX_BEZEICHNUNG + 1), "30", "3", "höchstens"),
        ("Ölwechsel", "0", "0", "größer als 0"),
        ("Ölwechsel", "30", "-1", "Vorwarnung"),
        ("Ölwechsel", "30", "30", "Vorwarnung"),
    ],
)
def test_invalid_plans(bezeichnung: str, intervall: str, vorwarnung: str, meldung: str) -> None:
    with pytest.raises(UngueltigerWartungsplanError, match=meldung):
        ensure_plan(bezeichnung, D(intervall), D(vorwarnung))


def test_valid_plan() -> None:
    ensure_plan("Ölwechsel Getriebe", D(500), D(0))


def test_last_maintenance_not_in_future() -> None:
    ensure_bezug(T0, T0)
    with pytest.raises(UngueltigerWartungsplanError, match="Zukunft"):
        ensure_bezug(T0.replace(day=2), T0)


@pytest.mark.parametrize(
    ("stand", "erwartet"),
    [
        ("0", Faelligkeit.OK),
        ("26.999", Faelligkeit.OK),
        ("27", Faelligkeit.BALD),
        ("30", Faelligkeit.FAELLIG),
        ("32.9", Faelligkeit.FAELLIG),
        ("33", Faelligkeit.UEBERFAELLIG),
    ],
)
def test_due_states(stand: str, erwartet: Faelligkeit) -> None:
    assert faelligkeit(D(stand), D(30), D(3)) == erwartet


def test_without_warning_due_and_overdue_coincide() -> None:
    assert faelligkeit(D("99"), D(100), D(0)) == Faelligkeit.OK
    assert faelligkeit(D("100"), D(100), D(0)) == Faelligkeit.UEBERFAELLIG


def test_counters() -> None:
    assert tage(T0, datetime(2026, 12, 4, 18, tzinfo=UTC)) == D("3.500")
    assert tage(T0, T0.replace(day=1, hour=5)) == D(0)
    assert stunden(5400) == D("1.500")


def test_state_by_time_predicts_due_date() -> None:
    s = Stand(IntervallArt.TAGE, D("28"), D(30), D(3), T0)
    assert (s.faelligkeit, s.rest) == (Faelligkeit.BALD, D(2))
    assert s.faellig_am == datetime(2026, 12, 31, 6, tzinfo=UTC)


def test_state_by_counter_has_no_due_date() -> None:
    s = Stand(IntervallArt.STUECKZAHL, D("5200"), D(5000), D(500), T0)
    assert (s.faelligkeit, s.rest, s.faellig_am) == (Faelligkeit.FAELLIG, D(-200), None)
    unbekannt = Stand(IntervallArt.BETRIEBSSTUNDEN, None, D(500), D(50), T0)
    assert (unbekannt.faelligkeit, unbekannt.rest) == (None, None)


def test_urgency_order() -> None:
    reihenfolge = sorted(Faelligkeit, key=DRINGLICHKEIT.__getitem__)
    assert reihenfolge == [
        Faelligkeit.UEBERFAELLIG,
        Faelligkeit.FAELLIG,
        Faelligkeit.BALD,
        Faelligkeit.OK,
    ]
