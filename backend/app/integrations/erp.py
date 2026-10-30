# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ERP-Anbindung: austauschbare Quelle für offene Fertigungsaufträge."""

import json
import re
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from app.domain.auftrag import AuftragsZeile
from app.integrations.csv_auftraege import parse_decimal

BEISPIEL_DATEI = Path(__file__).parent / "fixtures" / "sap_fertigungsauftraege.json"

# SAP-Mengeneinheiten (intern) → Einheiten im MES-Materialstamm.
EINHEITEN: Mapping[str, str] = {"KG": "kg", "G": "g", "L": "l", "ST": "Stk", "PC": "Stk", "M": "m"}

_ODATA_DATE = re.compile(r"/Date\((-?\d+)(?:[+-]\d+)?\)/")


class AuftragsQuelle(Protocol):
    name: str

    async def offene_auftraege(self) -> list[AuftragsZeile]: ...


def parse_odata_datum(value: Any) -> datetime | None:
    """OData v2 ``/Date(1730000000000)/`` oder ISO-8601 → UTC."""
    if not value:
        return None
    text = str(value)
    if match := _ODATA_DATE.fullmatch(text):
        return datetime.fromtimestamp(int(match.group(1)) / 1000, tz=UTC)
    parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def map_sap_auftrag(
    nummer: int, raw: Mapping[str, Any], arbeitsplatz_linie: Mapping[str, str]
) -> AuftragsZeile:
    """Ein Datensatz aus ``API_PRODUCTION_ORDER_2_SRV/A_ProductionOrder_2``."""
    einheit = str(raw.get("ProductionUnit", ""))
    return AuftragsZeile(
        zeile=nummer,
        erp_nr=str(raw["ManufacturingOrder"]).lstrip("0") or "0",
        material_nummer=str(raw["Material"]),
        sollmenge=parse_decimal(str(raw["TotalQuantity"])),
        einheit=EINHEITEN.get(einheit.upper(), einheit),
        termin=parse_odata_datum(raw.get("MfgOrderPlannedStartDate")),
        linie=arbeitsplatz_linie.get(str(raw.get("WorkCenter", ""))) or None,
    )


class SapMockQuelle:
    """Liest Fertigungsaufträge im SAP-OData-v2-Format aus einer JSON-Datei.

    Platzhalter für den echten OData-Client: gleiche Abbildung, andere Transportschicht.
    """

    name = "SAP (Mock)"

    def __init__(self, datei: Path, arbeitsplatz_linie: Mapping[str, str]) -> None:
        self._datei = datei
        self._arbeitsplatz_linie = arbeitsplatz_linie

    async def offene_auftraege(self) -> list[AuftragsZeile]:
        payload = json.loads(self._datei.read_text(encoding="utf-8"))
        results = payload["d"]["results"]
        return [
            map_sap_auftrag(i, raw, self._arbeitsplatz_linie)
            for i, raw in enumerate(results, start=1)
            if raw.get("OrderIsReleased", True) and not raw.get("OrderIsTechnicallyCompleted")
        ]
