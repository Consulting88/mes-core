# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later

import random
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from app.domain.erp_rueckmeldung import Zustellung
from app.integrations.erp import (
    BEISPIEL_DATEI,
    AuftragsQuelle,
    AusgangUnklar,
    ErpNichtErreichbar,
    RueckmeldeZiel,
    SapMockQuelle,
    SapMockZiel,
    map_sap_auftrag,
    map_sap_rueckmeldung,
    parse_odata_datum,
)


async def test_mock_delivers_open_orders_only() -> None:
    quelle: AuftragsQuelle = SapMockQuelle(BEISPIEL_DATEI, {"MISCH01": "werk1/mischerei/linie1"})

    zeilen = await quelle.offene_auftraege()

    # Der technisch abgeschlossene Auftrag 1000099 fehlt.
    assert [z.erp_nr for z in zeilen] == ["1000123", "1000124", "1000125"]
    assert zeilen[0].linie == "werk1/mischerei/linie1"
    assert zeilen[2].linie is None, "Arbeitsplatz ohne Zuordnung → keine Linie"


def test_sap_record_mapping() -> None:
    zeile = map_sap_auftrag(
        1,
        {
            "ManufacturingOrder": "000001000123",
            "Material": "100-4711",
            "TotalQuantity": "1200.000",
            "ProductionUnit": "KG",
            "MfgOrderPlannedStartDate": "/Date(1793260800000)/",
            "WorkCenter": "MISCH01",
        },
        {},
    )

    assert zeile.erp_nr == "1000123", "führende Nullen aus SAP werden entfernt"
    assert zeile.sollmenge == Decimal("1200.000")
    assert zeile.einheit == "kg"
    assert zeile.termin == datetime.fromtimestamp(1793260800, tz=UTC)


def test_odata_dates() -> None:
    assert parse_odata_datum(None) is None
    assert parse_odata_datum("/Date(0)/") == datetime(1970, 1, 1, tzinfo=UTC)
    assert parse_odata_datum("2026-11-03T06:00:00Z") == datetime(2026, 11, 3, 6, tzinfo=UTC)


def _zustellung(art: str, payload: dict[str, Any], schluessel: str = "k1") -> Zustellung:
    return Zustellung(schluessel, art, payload, datetime(2026, 10, 30, 8, 0, tzinfo=UTC))


MENGE = {"erp_nr": "1000123", "menge": "250", "ausschuss": "2.5", "einheit": "kg"}


def test_sap_confirmation_mapping() -> None:
    entitaet, satz = map_sap_rueckmeldung(_zustellung("menge", MENGE))
    assert entitaet == "ProdnOrdConf2"
    assert satz["OrderID"] == "000001000123"
    assert (satz["ConfirmationYieldQuantity"], satz["ConfirmationScrapQuantity"]) == ("250", "2.5")
    assert (satz["ConfirmationUnit"], satz["FinalConfirmationType"]) == ("KG", "")
    assert satz["PostingDate"] == "/Date(1793347200000)/"

    _, ende = map_sap_rueckmeldung(
        _zustellung(
            "abschluss",
            {
                "erp_nr": "1000123",
                "istmenge": "240",
                "ausschuss": "2.5",
                "einheit": "Stk",
                "start": "2026-10-30T06:00:00+00:00",
                "ende": "2026-10-30T14:00:00+00:00",
                "laufzeit_s": 28800,
                "stillstand_geplant_s": 0,
                "stillstand_ungeplant_s": 1800,
            },
        )
    )
    assert (ende["FinalConfirmationType"], ende["ConfirmationUnit"]) == ("X", "ST")
    assert ende["OpConfirmedWorkQuantity1"] == "450.0"


def test_goods_issue_and_return_mapping() -> None:
    payload = {
        "erp_nr": "A-7",
        "material_nummer": "RM-1",
        "chargennr": "L1",
        "menge": "-10",
        "einheit": "kg",
    }
    entitaet, satz = map_sap_rueckmeldung(_zustellung("verbrauch", payload))
    [position] = satz["to_MaterialDocumentItem"]
    assert entitaet == "A_MaterialDocumentHeader"
    assert (position["GoodsMovementType"], position["QuantityInEntryUnit"]) == ("262", "10")
    assert position["ManufacturingOrder"] == "A-7", "nicht-numerische Nummern bleiben"


async def test_mock_target_finds_its_documents_and_persists(tmp_path: Path) -> None:
    datei = tmp_path / "belege.jsonl"
    ziel: RueckmeldeZiel = SapMockZiel(datei)
    assert await ziel.suchen(_zustellung("menge", MENGE)) is None
    beleg = await ziel.buchen(_zustellung("menge", MENGE))
    assert await ziel.suchen(_zustellung("menge", MENGE)) == beleg
    assert await ziel.buchen(_zustellung("menge", MENGE, "k2")) != beleg

    neu = SapMockZiel(datei)
    assert await neu.suchen(_zustellung("menge", MENGE)) == beleg
    assert len(datei.read_text(encoding="utf-8").splitlines()) == 2


async def test_mock_target_simulates_outage_and_unknown_outcome() -> None:
    with pytest.raises(ErpNichtErreichbar):
        await SapMockZiel(fehlerquote=1.0).suchen(_zustellung("menge", MENGE))

    ziel = SapMockZiel(unklarquote=1.0, zufall=random.Random(1))  # noqa: S311
    for n in range(20):
        with pytest.raises(AusgangUnklar):
            await ziel.buchen(_zustellung("menge", MENGE, f"k{n}"))
    assert 0 < len(ziel.belege) < 20, "ein Teil ist trotzdem gebucht"
