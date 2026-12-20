# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ERP-Rückmeldung (Outbox): Inhalte, Schlüssel und Wiederholungsstrategie.

Rückmeldungen entstehen in derselben Transaktion wie die Buchung und werden danach
asynchron zugestellt. Wiederholt wird nur, was sicher nicht gebucht ist; ist der Ausgang einer
Buchung unklar, wird der Beleg über den Schlüssel im ERP gesucht und sonst von Hand entschieden.
Inhalte sind MES-neutral (Zahlen als Strings); die Abbildung auf das ERP-Format übernimmt der
Adapter.
"""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

BACKOFF_START = timedelta(seconds=10)
BACKOFF_MAX = timedelta(hours=1)
FEHLERTEXT_MAX = 2000


def naechster_versuch_in(versuche: int) -> timedelta:
    """Wartezeit nach ``versuche`` gescheiterten Versuchen: 10 s, 20 s, 40 s … höchstens 1 h."""
    if versuche < 1:
        return timedelta(0)
    faktor: int = 2 ** min(versuche - 1, 20)
    return min(BACKOFF_START * faktor, BACKOFF_MAX)


def naechste_suche_in(seit_buchung: timedelta) -> timedelta:
    """Unklarer Ausgang: Abstand bis zur nächsten Suche. So lang wie die Zeit seit der Buchung,
    also sich verdoppelnd: mindestens 10 s, höchstens 1 h."""
    return min(max(seit_buchung, BACKOFF_START), BACKOFF_MAX)


def schluessel_buchung(buchung_id: uuid.UUID) -> str:
    """Mengen- und Verbrauchsbuchungen: die ID vom Terminal ist bereits idempotent."""
    return str(buchung_id)


def schluessel_abschluss(auftrag_id: uuid.UUID) -> str:
    return f"{auftrag_id}:abschluss"


def fehlertext(exc: BaseException) -> str:
    text = f"{type(exc).__name__}: {exc}".strip()
    return text[:FEHLERTEXT_MAX]


def _zahl(wert: Decimal) -> str:
    return format(wert.normalize(), "f")


def menge_payload(erp_nr: str, menge: Decimal, ausschuss: Decimal, einheit: str) -> dict[str, Any]:
    """Teilrückmeldung: Gutmenge und Ausschuss einer Buchung (Korrekturen negativ)."""
    return {
        "erp_nr": erp_nr,
        "menge": _zahl(menge),
        "ausschuss": _zahl(ausschuss),
        "einheit": einheit,
    }


def verbrauch_payload(
    erp_nr: str, material_nummer: str, chargennr: str, menge: Decimal, einheit: str
) -> dict[str, Any]:
    """Warenausgang zum Auftrag (Rückgabe: negative Menge)."""
    return {
        "erp_nr": erp_nr,
        "material_nummer": material_nummer,
        "chargennr": chargennr,
        "menge": _zahl(menge),
        "einheit": einheit,
    }


@dataclass(frozen=True)
class Unterbrechung:
    beginn: datetime
    ende: datetime | None
    geplant: bool


def abschluss_payload(
    erp_nr: str,
    *,
    istmenge: Decimal,
    ausschuss: Decimal,
    einheit: str,
    start: datetime,
    ende: datetime,
    unterbrechungen: Iterable[Unterbrechung],
) -> dict[str, Any]:
    """Endrückmeldung: Summen und Zeiten. Offene Stillstände zählen bis ``ende``."""
    geplant = ungeplant = 0.0
    for u in unterbrechungen:
        von, bis = max(u.beginn, start), min(u.ende or ende, ende)
        dauer = max((bis - von).total_seconds(), 0.0)
        if u.geplant:
            geplant += dauer
        else:
            ungeplant += dauer
    laufzeit = max((ende - start).total_seconds(), 0.0)
    return {
        "erp_nr": erp_nr,
        "istmenge": _zahl(istmenge),
        "ausschuss": _zahl(ausschuss),
        "einheit": einheit,
        "start": start.isoformat(),
        "ende": ende.isoformat(),
        "laufzeit_s": round(laufzeit),
        "stillstand_geplant_s": round(geplant),
        "stillstand_ungeplant_s": round(ungeplant),
    }


@dataclass(frozen=True)
class Zustellung:
    """Was der ERP-Adapter zum Senden bekommt."""

    schluessel: str
    art: str
    payload: dict[str, Any]
    angelegt_am: datetime
