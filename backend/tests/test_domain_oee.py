# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from app.domain.oee import (
    Belegung,
    Buchung,
    Schicht,
    SchichtmodellError,
    Stillstand,
    ZeitraumError,
    aktuelle_schicht,
    kennzahlen,
    pareto,
    pruefe_schichtmodell,
    pruefe_zeitraum,
    schichtfenster,
    tagesfenster,
    zeitraum_vorgabe,
)

BERLIN = ZoneInfo("Europe/Berlin")
DREI_SCHICHTEN = [
    Schicht("Früh", time(6), time(14)),
    Schicht("Spät", time(14), time(22)),
    Schicht("Nacht", time(22), time(6)),
]
T0 = datetime(2026, 10, 27, 5, 0, tzinfo=UTC)  # 06:00 Berlin (Winterzeit)
SPAET = T0 + timedelta(hours=8)


def h(stunden: float) -> datetime:
    return T0 + timedelta(hours=stunden)


def grund(
    beginn: float, ende: float | None, code: str = "STOER", geplant: bool = False
) -> Stillstand:
    return Stillstand(h(beginn), None if ende is None else h(ende), code, code.title(), geplant)


def buchung(stunde: float, gut: str, aus: str = "0", ideal: str | None = "100") -> Buchung:
    return Buchung(h(stunde), Decimal(gut), Decimal(aus), None if ideal is None else Decimal(ideal))


class TestSchichtmodell:
    def test_default_model_is_valid(self) -> None:
        pruefe_schichtmodell(DREI_SCHICHTEN)

    def test_gaps_are_allowed(self) -> None:
        pruefe_schichtmodell(
            [Schicht("Früh", time(6), time(14)), Schicht("Spät", time(15), time(23))]
        )

    def test_duplicate_names(self) -> None:
        with pytest.raises(SchichtmodellError, match="doppelt"):
            pruefe_schichtmodell(
                [Schicht("A", time(6), time(14)), Schicht("A", time(14), time(22))]
            )

    @pytest.mark.parametrize(
        "zweite",
        [
            Schicht("B", time(13), time(20)),
            Schicht("B", time(4), time(7)),
            Schicht("B", time(5), time(5, 30)),
        ],
    )
    def test_overlap_including_night_shift(self, zweite: Schicht) -> None:
        with pytest.raises(SchichtmodellError, match="überschneiden"):
            pruefe_schichtmodell(
                [Schicht("Nacht", time(22), time(6)), Schicht("A", time(6), time(14)), zweite]
            )

    def test_begin_equals_end(self) -> None:
        with pytest.raises(SchichtmodellError, match="gleich"):
            Schicht("X", time(6), time(6))


class TestFenster:
    def test_one_day_in_shifts(self) -> None:
        von = datetime(2026, 10, 27, tzinfo=BERLIN)
        fenster = schichtfenster(DREI_SCHICHTEN, BERLIN, von, von + timedelta(days=1))
        assert [(f.name, f.datum.day) for f in fenster] == [
            ("Nacht", 26),
            ("Früh", 27),
            ("Spät", 27),
            ("Nacht", 27),
        ]
        # Nachtschicht vom Vortag und die angebrochene am Ende werden zugeschnitten.
        assert fenster[0].ende - fenster[0].beginn == timedelta(hours=6)
        assert fenster[-1].ende - fenster[-1].beginn == timedelta(hours=2)
        assert sum((f.ende - f.beginn for f in fenster), timedelta()) == timedelta(days=1)

    def test_dst_end_night_shift_has_nine_hours(self) -> None:
        # 25.10.2026: Umstellung auf Winterzeit, die Nacht 24./25. hat eine Stunde mehr.
        von = datetime(2026, 10, 24, 22, tzinfo=BERLIN)
        bis = datetime(2026, 10, 25, 6, tzinfo=BERLIN)
        fenster = schichtfenster(DREI_SCHICHTEN, BERLIN, von, bis)
        assert len(fenster) == 1
        assert fenster[0].name == "Nacht"
        assert fenster[0].datum == date(2026, 10, 24)
        assert fenster[0].ende - fenster[0].beginn == timedelta(hours=9)

    def test_days(self) -> None:
        von = datetime(2026, 10, 24, tzinfo=BERLIN)
        fenster = tagesfenster(BERLIN, von, von + timedelta(days=2))
        assert [f.datum.day for f in fenster] == [24, 25]
        assert fenster[1].ende - fenster[1].beginn == timedelta(hours=25)

    def test_current_shift(self) -> None:
        nacht = aktuelle_schicht(DREI_SCHICHTEN, BERLIN, datetime(2026, 10, 28, 3, tzinfo=BERLIN))
        assert nacht is not None
        assert (nacht.name, nacht.datum) == ("Nacht", date(2026, 10, 27))
        assert nacht.ende == datetime(2026, 10, 28, 5, tzinfo=UTC)

    def test_no_current_shift_in_gap(self) -> None:
        nur_frueh = [Schicht("Früh", time(6), time(14))]
        assert (
            aktuelle_schicht(nur_frueh, BERLIN, datetime(2026, 10, 28, 15, tzinfo=BERLIN)) is None
        )

    @pytest.mark.parametrize(
        ("von", "bis", "meldung"),
        [
            (h(1), h(1), "nach von"),
            (h(0), h(0) + timedelta(days=32), "31 Tage"),
            (datetime(2026, 1, 1), datetime(2026, 1, 2), "Zeitzone"),  # noqa: DTZ001
        ],
    )
    def test_invalid_range(self, von: datetime, bis: datetime, meldung: str) -> None:
        with pytest.raises(ZeitraumError, match=meldung):
            pruefe_zeitraum(von, bis)


class TestKennzahlen:
    def test_textbook_example(self) -> None:
        # 8 h belegt, 30 min Pause (geplant), 1 h Störung, 600 Stück bei 100/h, 30 Ausschuss.
        k = kennzahlen(
            h(0),
            h(8),
            h(10),
            [Belegung(h(0), h(8))],
            [grund(2, 2.5, "PAUSE", geplant=True), grund(4, 5)],
            [buchung(3, "300"), buchung(7, "270", "30")],
        )
        assert k.belegungszeit_s == 7.5 * 3600
        assert k.laufzeit_s == 6.5 * 3600
        assert k.verfuegbarkeit == pytest.approx(6.5 / 7.5)
        assert k.leistung == pytest.approx(6 / 6.5)
        assert k.qualitaet == pytest.approx(0.95)
        assert k.oee == pytest.approx(6 / 7.5 * 0.95)
        assert k.ohne_auftrag_s == 0

    def test_open_intervals_count_until_now(self) -> None:
        k = kennzahlen(h(0), h(8), h(3), [Belegung(h(1), None)], [grund(2, None)], [])
        assert k.fenster_s == 3 * 3600
        assert k.belegt_s == 2 * 3600
        assert k.ungeplanter_stillstand_s == 3600
        assert k.ohne_auftrag_s == 3600
        assert k.verfuegbarkeit == pytest.approx(0.5)
        assert k.leistung == 0
        assert k.oee == 0

    def test_intervals_are_clipped_to_window(self) -> None:
        # Auftrag und Störung reichen über die Schichtgrenze.
        belegung = [Belegung(h(-2), h(10))]
        stoerung = [grund(7, 9)]
        frueh = kennzahlen(h(0), h(8), h(12), belegung, stoerung, [])
        spaet = kennzahlen(h(8), h(16), h(12), belegung, stoerung, [])
        assert frueh.ungeplanter_stillstand_s == spaet.ungeplanter_stillstand_s == 3600
        assert frueh.belegt_s == 8 * 3600
        assert spaet.belegt_s == 2 * 3600
        assert spaet.ohne_auftrag_s == 2 * 3600

    def test_downtime_outside_order_is_ignored(self) -> None:
        k = kennzahlen(h(0), h(8), h(8), [Belegung(h(0), h(4))], [grund(5, 6)], [])
        assert k.ungeplanter_stillstand_s == 0

    def test_overlapping_planned_downtime_wins(self) -> None:
        k = kennzahlen(
            h(0),
            h(8),
            h(8),
            [Belegung(h(0), h(8))],
            [grund(1, 3, "PAUSE", geplant=True), grund(2, 4)],
            [],
        )
        assert k.geplanter_stillstand_s == 2 * 3600
        assert k.ungeplanter_stillstand_s == 3600

    def test_bookings_count_in_their_window(self) -> None:
        k = kennzahlen(
            h(0), h(8), h(9), [Belegung(h(0), h(8))], [], [buchung(7.9, "10"), buchung(8, "99")]
        )
        assert k.gutmenge == 10

    def test_unknown_ideal_rate(self) -> None:
        k = kennzahlen(h(0), h(8), h(8), [Belegung(h(0), h(8))], [], [buchung(1, "10", ideal=None)])
        assert k.leistung is None
        assert k.qualitaet == 1
        assert k.oee is None

    def test_correction_without_ideal_rate_is_harmless(self) -> None:
        k = kennzahlen(
            h(0),
            h(8),
            h(8),
            [Belegung(h(0), h(8))],
            [],
            [buchung(1, "800"), buchung(2, "-5", "5", ideal=None)],
        )
        assert k.leistung == pytest.approx(1.0)
        assert k.qualitaet == pytest.approx(795 / 800)

    def test_performance_above_one_is_not_capped(self) -> None:
        k = kennzahlen(h(0), h(1), h(1), [Belegung(h(0), h(1))], [], [buchung(0.5, "150")])
        assert k.leistung == pytest.approx(1.5)

    def test_no_order_no_ratios(self) -> None:
        k = kennzahlen(h(0), h(8), h(8), [], [], [])
        assert (k.verfuegbarkeit, k.leistung, k.qualitaet, k.oee) == (None, None, None, None)
        assert k.ohne_auftrag_s == 8 * 3600

    def test_window_in_future_is_empty(self) -> None:
        k = kennzahlen(h(8), h(16), h(2), [Belegung(h(0), None)], [], [])
        assert k.fenster_s == 0
        assert k.verfuegbarkeit is None

    def test_only_planned_downtime(self) -> None:
        k = kennzahlen(
            h(0), h(1), h(1), [Belegung(h(0), h(1))], [grund(0, 1, "PAUSE", geplant=True)], []
        )
        assert k.belegungszeit_s == 0
        assert k.oee is None


class TestPareto:
    def test_sorted_with_cumulative_share(self) -> None:
        eintraege = pareto(
            [
                grund(0, 1, "MATERIAL"),
                grund(2, 5, "STOER"),
                grund(6, 7, "MATERIAL"),
                grund(1, 2, "PAUSE", geplant=True),
            ],
            h(0),
            h(8),
            h(8),
        )
        assert [(e.grund_code, e.dauer_s, e.anzahl) for e in eintraege] == [
            ("STOER", 3 * 3600, 1),
            ("MATERIAL", 2 * 3600, 2),
        ]
        assert eintraege[0].anteil == pytest.approx(0.6)
        assert eintraege[-1].kumuliert == pytest.approx(1.0)

    def test_open_and_clipped(self) -> None:
        eintraege = pareto([grund(-1, 1), grund(7, None, "RUESTEN")], h(0), h(8), h(7.5))
        assert {e.grund_code: e.dauer_s for e in eintraege} == {"STOER": 3600, "RUESTEN": 1800}

    def test_empty(self) -> None:
        assert pareto([], h(0), h(8), h(8)) == []


class TestVorgaben:
    JETZT = datetime(2026, 10, 28, 3, tzinfo=BERLIN)

    def test_current_shift(self) -> None:
        von, bis = zeitraum_vorgabe("schicht", DREI_SCHICHTEN, BERLIN, self.JETZT)
        assert von == datetime(2026, 10, 27, 22, tzinfo=BERLIN)
        assert bis == datetime(2026, 10, 28, 6, tzinfo=BERLIN)

    def test_today_and_week_in_plant_time(self) -> None:
        jetzt = datetime(2026, 10, 27, 23, 30, tzinfo=UTC)  # in Berlin schon der 28.
        assert zeitraum_vorgabe("heute", DREI_SCHICHTEN, BERLIN, jetzt) == (
            datetime(2026, 10, 28, tzinfo=BERLIN),
            datetime(2026, 10, 29, tzinfo=BERLIN),
        )
        von, bis = zeitraum_vorgabe("7tage", DREI_SCHICHTEN, BERLIN, jetzt)
        assert von == datetime(2026, 10, 22, tzinfo=BERLIN)
        assert bis == datetime(2026, 10, 29, tzinfo=BERLIN)
        pruefe_zeitraum(von, bis)

    def test_gap_falls_back_to_last_hour(self) -> None:
        nur_frueh = [Schicht("Früh", time(6), time(14))]
        von, bis = zeitraum_vorgabe("schicht", nur_frueh, BERLIN, self.JETZT)
        assert bis - von == timedelta(hours=1)

    def test_unknown(self) -> None:
        with pytest.raises(ZeitraumError):
            zeitraum_vorgabe("monat", DREI_SCHICHTEN, BERLIN, self.JETZT)


def test_hints() -> None:
    ohne_takt = kennzahlen(
        h(0), h(1), h(1), [Belegung(h(0), h(1))], [], [buchung(0.5, "1", ideal=None)]
    )
    zu_schnell = kennzahlen(h(0), h(1), h(1), [Belegung(h(0), h(1))], [], [buchung(0.5, "150")])
    normal = kennzahlen(h(0), h(1), h(1), [Belegung(h(0), h(1))], [], [buchung(0.5, "90")])
    assert ohne_takt.hinweise == ["ideal_leistung_fehlt"]
    assert zu_schnell.hinweise == ["leistung_ueber_100"]
    assert normal.hinweise == []
