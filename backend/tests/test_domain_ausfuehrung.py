# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later

from decimal import Decimal

import pytest

from app.domain.ausfuehrung import (
    AbweichungOhneKommentarError,
    MengenkorrekturError,
    OffenePflichtschritteError,
    UebernahmeError,
    UngueltigeIstwerteError,
    abweichungen,
    ensure_beendbar,
    ensure_quittierbar,
    neue_summen,
    pruefe_uebernahme,
)
from app.domain.rezeptur import InvalidRecipeError, Sollparameter

DAUER = Sollparameter("Dauer", Decimal(12), "min", Decimal(11), Decimal(13))
TEMP = Sollparameter("Temperatur", Decimal(30), "°C", None, Decimal(30))


class TestIstwerte:
    def test_within_tolerance(self) -> None:
        assert abweichungen([DAUER, TEMP], {"Dauer": Decimal(12), "Temperatur": Decimal(28)}) == []

    @pytest.mark.parametrize("wert", [Decimal("10.9"), Decimal("13.1")])
    def test_outside_tolerance(self, wert: Decimal) -> None:
        assert abweichungen([DAUER], {"Dauer": wert}) == ["Dauer"]

    def test_bounds_are_inclusive(self) -> None:
        assert abweichungen([DAUER], {"Dauer": Decimal(11)}) == []
        assert abweichungen([DAUER], {"Dauer": Decimal(13)}) == []

    def test_only_upper_bound(self) -> None:
        assert abweichungen([TEMP], {"Temperatur": Decimal(31)}) == ["Temperatur"]
        assert abweichungen([TEMP], {"Temperatur": Decimal(-5)}) == []

    def test_missing_value(self) -> None:
        with pytest.raises(UngueltigeIstwerteError, match="fehlt: Temperatur"):
            abweichungen([DAUER, TEMP], {"Dauer": Decimal(12)})

    def test_unknown_value(self) -> None:
        with pytest.raises(UngueltigeIstwerteError, match="Unbekannter Parameter: Druck"):
            abweichungen([DAUER], {"Dauer": Decimal(12), "Druck": Decimal(1)})

    def test_no_parameters_no_values(self) -> None:
        assert abweichungen([], {}) == []


def test_deviation_requires_comment() -> None:
    with pytest.raises(AbweichungOhneKommentarError, match="Dauer"):
        ensure_quittierbar(["Dauer"], "  ")
    ensure_quittierbar(["Dauer"], "Mischer lief 1 min länger, Rücksprache Schichtleitung")
    ensure_quittierbar([], "")


def test_open_mandatory_steps_block_finish() -> None:
    with pytest.raises(OffenePflichtschritteError) as info:
        ensure_beendbar([5, 2])
    assert info.value.schritte == [2, 5]
    ensure_beendbar([])


class TestMengen:
    def test_booking_adds_up(self) -> None:
        assert neue_summen((Decimal(10), Decimal(1)), Decimal(5), Decimal(0), "") == (
            Decimal(15),
            Decimal(1),
        )

    def test_empty_booking_rejected(self) -> None:
        with pytest.raises(MengenkorrekturError, match="angeben"):
            neue_summen((Decimal(0), Decimal(0)), Decimal(0), Decimal(0), "")

    def test_correction_needs_comment(self) -> None:
        with pytest.raises(MengenkorrekturError, match="Kommentar"):
            neue_summen((Decimal(10), Decimal(0)), Decimal(-2), Decimal(0), "")
        assert neue_summen((Decimal(10), Decimal(0)), Decimal(-2), Decimal(0), "Fehlbuchung")[
            0
        ] == Decimal(8)

    def test_sum_never_negative(self) -> None:
        with pytest.raises(MengenkorrekturError, match="negativ"):
            neue_summen((Decimal(1), Decimal(0)), Decimal(-2), Decimal(0), "Korrektur")


# --- Übernahme aus Messwert


def _waage(quelle: str | None = "werk1/linie1/waage1/gewicht") -> Sollparameter:
    return Sollparameter("Gewicht", Decimal("50"), "kg", quelle=quelle)


def test_uebernahme_ok() -> None:
    pruefe_uebernahme(_waage(), Decimal("50.02"), Decimal("50.02"), "good", 2.0)


@pytest.mark.parametrize(
    ("param", "messwert", "qualitaet", "alter", "meldung"),
    [
        (_waage(None), Decimal("50"), "good", 1.0, "keine Messwert-Quelle"),
        (_waage(), None, None, None, "kein Messwert"),
        (_waage(), Decimal("50"), "uncertain", 1.0, "nicht stabil"),
        (_waage(), Decimal("50"), "good", 120.0, "120 s alt"),
        (_waage(), Decimal("50.1"), "good", 1.0, "weicht"),
    ],
)
def test_uebernahme_rejected(
    param: Sollparameter,
    messwert: Decimal | None,
    qualitaet: str | None,
    alter: float | None,
    meldung: str,
) -> None:
    with pytest.raises(UebernahmeError, match=meldung):
        pruefe_uebernahme(param, Decimal("50"), messwert, qualitaet, alter)


def test_quelle_must_be_tag_path() -> None:
    with pytest.raises(InvalidRecipeError, match="Tag-Pfad"):
        Sollparameter("Gewicht", Decimal("50"), "kg", quelle="Waage 1")
