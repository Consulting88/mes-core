# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import UTC, datetime
from decimal import Decimal

from app.integrations.erp import (
    BEISPIEL_DATEI,
    AuftragsQuelle,
    SapMockQuelle,
    map_sap_auftrag,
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
