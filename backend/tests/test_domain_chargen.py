# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later

import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.domain.chargen import (
    ChargeNichtVerwendbarError,
    OffeneChargenpositionenError,
    StatuswechselError,
    VerbrauchError,
    ensure_chargen_vollstaendig,
    ensure_statuswechsel,
    ensure_verbrauch,
    ensure_verbrauchbar,
    offene_chargenpositionen,
    sollmengen,
)

HEUTE = date(2026, 10, 30)


def test_statuswechsel_needs_comment_and_change() -> None:
    ensure_statuswechsel("gesperrt", "frei", "Prüfung bestanden")
    with pytest.raises(StatuswechselError, match="Begründung"):
        ensure_statuswechsel("gesperrt", "frei", " ")
    with pytest.raises(StatuswechselError, match="bereits"):
        ensure_statuswechsel("frei", "frei", "x")
    with pytest.raises(StatuswechselError, match="von Hand"):
        ensure_statuswechsel("frei", "verbraucht", "x")


@pytest.mark.parametrize(
    ("status", "verfall", "menge", "meldung"),
    [
        ("gesperrt", None, Decimal(1), "gesperrt"),
        ("frei", date(2026, 10, 29), Decimal(1), "abgelaufen"),
        ("frei", None, Decimal(11), "Bestand reicht nicht"),
    ],
)
def test_verbrauchbar_rejects(
    status: str, verfall: date | None, menge: Decimal, meldung: str
) -> None:
    with pytest.raises(ChargeNichtVerwendbarError, match=meldung):
        ensure_verbrauchbar(
            status=status, verfall=verfall, heute=HEUTE, bestand=Decimal(10), menge=menge
        )


def test_verbrauchbar_on_expiry_day() -> None:
    ensure_verbrauchbar(
        status="frei", verfall=HEUTE, heute=HEUTE, bestand=Decimal(10), menge=Decimal(10)
    )


def test_corrections_need_comment_and_cannot_exceed_consumption() -> None:
    ensure_verbrauch(Decimal("-5"), "zu viel entnommen", Decimal(5))
    with pytest.raises(VerbrauchError, match="Kommentar"):
        ensure_verbrauch(Decimal("-1"), "", Decimal(5))
    with pytest.raises(VerbrauchError, match="nur 5"):
        ensure_verbrauch(Decimal("-6"), "x", Decimal(5))
    with pytest.raises(VerbrauchError, match="ungleich 0"):
        ensure_verbrauch(Decimal(0), "", Decimal(0))


def test_sollmengen_scale_with_order_quantity() -> None:
    paprika, salz = uuid.uuid4(), uuid.uuid4()
    positionen = sollmengen(
        [
            (paprika, "200-1001", "Paprika", "kg", True, Decimal("50")),
            (salz, "200-1002", "Salz", "kg", False, Decimal("8")),
        ],
        erzeugnis_menge=Decimal("59.2"),
        auftragsmenge=Decimal("1200"),
    )

    assert [p.soll for p in positionen] == [Decimal("1013.513514"), Decimal("162.162162")]
    assert offene_chargenpositionen(positionen, {paprika: Decimal(0)}) == ["200-1001"]
    assert offene_chargenpositionen(positionen, {paprika: Decimal(1)}) == []


def test_chargen_vollstaendig() -> None:
    ensure_chargen_vollstaendig([])
    with pytest.raises(OffeneChargenpositionenError) as exc:
        ensure_chargen_vollstaendig(["200-1001"])
    assert exc.value.materialien == ["200-1001"]
