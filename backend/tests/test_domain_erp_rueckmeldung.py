# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from app.domain.erp_rueckmeldung import (
    Unterbrechung,
    abschluss_payload,
    fehlertext,
    menge_payload,
    naechste_suche_in,
    naechster_versuch_in,
    schluessel_abschluss,
)

T0 = datetime(2026, 10, 30, 6, 0, tzinfo=UTC)


def test_backoff_doubles_and_is_capped() -> None:
    assert naechster_versuch_in(0) == timedelta(0)
    assert [naechster_versuch_in(n).total_seconds() for n in (1, 2, 3)] == [10, 20, 40]
    assert naechster_versuch_in(10) == timedelta(hours=1)
    assert naechster_versuch_in(10_000) == timedelta(hours=1)


def test_search_interval_grows_with_the_age_of_the_booking() -> None:
    assert naechste_suche_in(timedelta(seconds=-1)) == timedelta(seconds=10)
    assert naechste_suche_in(timedelta(minutes=5)) == timedelta(minutes=5)
    assert naechste_suche_in(timedelta(days=2)) == timedelta(hours=1)


def test_numbers_are_normalized_strings() -> None:
    payload = menge_payload("4711", Decimal("250.000000"), Decimal("0E-6"), "kg")
    assert (payload["menge"], payload["ausschuss"]) == ("250", "0")


def test_finish_splits_planned_and_unplanned_downtime_within_runtime() -> None:
    ende = T0 + timedelta(hours=8)
    payload = abschluss_payload(
        "4711",
        istmenge=Decimal("1000"),
        ausschuss=Decimal("12.5"),
        einheit="kg",
        start=T0,
        ende=ende,
        unterbrechungen=[
            Unterbrechung(T0 + timedelta(hours=2), T0 + timedelta(hours=2, minutes=30), True),
            Unterbrechung(T0 - timedelta(hours=1), T0 + timedelta(minutes=10), False),
            Unterbrechung(ende - timedelta(minutes=5), None, False),
        ],
    )
    assert payload["laufzeit_s"] == 8 * 3600
    assert payload["stillstand_geplant_s"] == 30 * 60
    assert payload["stillstand_ungeplant_s"] == 15 * 60
    assert (payload["start"], payload["istmenge"]) == (T0.isoformat(), "1000")


def test_keys_and_error_text() -> None:
    auftrag = uuid.uuid4()
    assert schluessel_abschluss(auftrag) == f"{auftrag}:abschluss"
    assert fehlertext(TimeoutError("ERP antwortet nicht")) == "TimeoutError: ERP antwortet nicht"
    assert len(fehlertext(RuntimeError("x" * 5000))) == 2000
