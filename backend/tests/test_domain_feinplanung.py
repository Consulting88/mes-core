# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Feinplanung: Reihenfolge und Vorwärtsterminierung in Schichtzeiten."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest

from app.domain.enums import JobOrderStatus
from app.domain.feinplanung import (
    Arbeit,
    ReihenfolgeError,
    dauer,
    ensure_planbar,
    ensure_reihenfolge,
    terminieren,
)


def t(tag: int, stunde: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, tag, stunde, minute, tzinfo=UTC)


# Zwei Schichten am Tag: 6–14 und 14–22, nachts keine Produktion.
FENSTER = [(t(tag, 6), t(tag, 22)) for tag in range(7, 12)]


def arbeit(menge: str, leistung: str | None = "100", termin: datetime | None = None) -> Arbeit:
    return Arbeit(uuid.uuid4(), D(menge), D(leistung) if leistung else None, termin)


def test_duplicates_are_rejected() -> None:
    a, b = uuid.uuid4(), uuid.uuid4()
    ensure_reihenfolge([a, b])
    with pytest.raises(ReihenfolgeError, match="mehrfach"):
        ensure_reihenfolge([a, b, a])


@pytest.mark.parametrize("status", [JobOrderStatus.ANGELEGT, JobOrderStatus.FREIGEGEBEN])
def test_not_started_orders_are_plannable(status: JobOrderStatus) -> None:
    ensure_planbar("4711", status)


@pytest.mark.parametrize(
    "status", [JobOrderStatus.LAUFEND, JobOrderStatus.BEENDET, JobOrderStatus.ABGEBROCHEN]
)
def test_started_orders_are_not_plannable(status: JobOrderStatus) -> None:
    with pytest.raises(ReihenfolgeError, match=f"4711 ist {status.value}"):
        ensure_planbar("4711", status)


def test_duration_from_ideal_rate() -> None:
    assert dauer(D(150), D(100)) == timedelta(hours=1, minutes=30)
    assert dauer(D(-5), D(100)) == timedelta(0)
    assert dauer(D(10), None) is None
    assert dauer(D(10), D(0)) is None


def test_orders_follow_each_other_within_shifts() -> None:
    a, b = arbeit("400"), arbeit("800")
    plaene = terminieren([a, b], FENSTER, t(7, 10))

    assert [(p.start, p.ende) for p in plaene] == [
        (t(7, 10), t(7, 14)),
        (t(7, 14), t(7, 22)),
    ]


def test_night_is_skipped() -> None:
    # 10 h Arbeit ab 18 Uhr: 4 h heute, 6 h morgen ab Schichtbeginn.
    (plan,) = terminieren([arbeit("1000")], FENSTER, t(7, 18))
    assert (plan.start, plan.ende) == (t(7, 18), t(8, 12))


def test_start_outside_shift_waits_for_next_shift() -> None:
    (plan,) = terminieren([arbeit("100")], FENSTER, t(7, 23))
    assert (plan.start, plan.ende) == (t(8, 6), t(8, 7))


def test_deadline_at_risk() -> None:
    puenktlich, spaet = arbeit("400", termin=t(7, 14)), arbeit("100", termin=t(7, 14, 30))
    plaene = terminieren([puenktlich, spaet], FENSTER, t(7, 10))
    assert [p.gefaehrdet for p in plaene] == [False, True]


def test_unknown_rate_makes_the_rest_unplannable() -> None:
    plaene = terminieren([arbeit("100"), arbeit("100", None), arbeit("100")], FENSTER, t(7, 6))
    assert plaene[0].ende == t(7, 7)
    assert [(p.start, p.ende, p.gefaehrdet) for p in plaene[1:]] == [(None, None, False)] * 2


def test_beyond_horizon_is_unplannable() -> None:
    (plan,) = terminieren([arbeit("100000")], FENSTER, t(7, 6))
    assert (plan.start, plan.ende) == (None, None)


def test_finished_quantity_takes_no_time() -> None:
    plaene = terminieren([arbeit("0"), arbeit("100")], FENSTER, t(7, 22, 30))
    assert [(p.start, p.ende) for p in plaene] == [(t(8, 6), t(8, 6)), (t(8, 6), t(8, 7))]
