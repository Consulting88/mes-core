# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ERP-Anbindung: Quelle für offene Fertigungsaufträge und Ziel für Rückmeldungen."""

import itertools
import json
import random
import re
from collections.abc import Mapping
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol

from app.domain.auftrag import AuftragsZeile
from app.domain.enums import RueckmeldeArt
from app.domain.erp_rueckmeldung import Zustellung
from app.integrations.csv_auftraege import parse_decimal

BEISPIEL_DATEI = Path(__file__).parent / "fixtures" / "sap_fertigungsauftraege.json"

# SAP-Mengeneinheiten (intern) → Einheiten im MES-Materialstamm.
EINHEITEN: Mapping[str, str] = {"KG": "kg", "G": "g", "L": "l", "ST": "Stk", "PC": "Stk", "M": "m"}

_ODATA_DATE = re.compile(r"/Date\((-?\d+)(?:[+-]\d+)?\)/")


class AuftragsQuelle(Protocol):
    name: str

    async def offene_auftraege(self) -> list[AuftragsZeile]: ...


class RueckmeldeZiel(Protocol):
    name: str

    async def suchen(self, zustellung: Zustellung) -> str | None:
        """Belegnummer der Rückmeldung, falls sie im ERP schon gebucht (und nicht storniert) ist.

        Darf nichts verändern; jede Ausnahme gilt als „Suche gescheitert“.
        """
        ...

    async def buchen(self, zustellung: Zustellung) -> str:
        """Bucht die Rückmeldung ohne weitere Prüfung und liefert die Belegnummer.

        ``ErpFehler`` nur, wenn die Buchung sicher nicht ausgeführt wurde (wird wiederholt).
        Jede andere Ausnahme gilt als unklarer Ausgang und wird nie blind wiederholt.
        """
        ...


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


# ---------- Rückmeldung ----------

_SAP_EINHEIT: Mapping[str, str] = {"kg": "KG", "g": "G", "l": "L", "Stk": "ST", "m": "M"}


def odata_datum(wert: datetime) -> str:
    return f"/Date({int(wert.timestamp() * 1000)})/"


def _sap_auftrag(erp_nr: str) -> str:
    return erp_nr.zfill(12) if erp_nr.isdigit() else erp_nr


def map_sap_rueckmeldung(
    z: Zustellung, *, vorgang: str = "0010", folge: str = "0"
) -> tuple[str, dict[str, Any]]:
    """Zustellung → (OData-Entität, Datensatz) im Format der SAP-S/4HANA-APIs.

    Mengen: ``API_PROD_ORDER_CONFIRMATION_2_SRV/ProdnOrdConf2`` als Zeitrückmeldung auf den
    Vorgang ``vorgang`` der Folge ``folge`` (Teil-/Endrückmeldung),
    Verbrauch: ``API_MATERIAL_DOCUMENT_SRV/A_MaterialDocumentHeader`` (Bewegungsart 261/262).
    """
    p = z.payload
    einheit = _SAP_EINHEIT.get(p["einheit"], p["einheit"])
    buchungsdatum = odata_datum(z.angelegt_am)
    if z.art == RueckmeldeArt.VERBRAUCH:
        menge = Decimal(p["menge"])
        return "A_MaterialDocumentHeader", {
            "GoodsMovementCode": "03",
            "PostingDate": buchungsdatum,
            "MaterialDocumentHeaderText": z.schluessel[:25],
            "to_MaterialDocumentItem": [
                {
                    "Material": p["material_nummer"],
                    "Batch": p["chargennr"],
                    "GoodsMovementType": "261" if menge > 0 else "262",
                    "ManufacturingOrder": _sap_auftrag(p["erp_nr"]),
                    "QuantityInEntryUnit": str(abs(menge)),
                    "EntryUnit": einheit,
                }
            ],
        }
    satz: dict[str, Any] = {
        "OrderID": _sap_auftrag(p["erp_nr"]),
        "Sequence": folge,
        "OrderOperation": vorgang,
        "PostingDate": buchungsdatum,
        "ConfirmationUnit": einheit,
        "ConfirmationText": z.schluessel[:40],
    }
    if z.art == RueckmeldeArt.MENGE:
        satz |= {
            "FinalConfirmationType": "",
            "ConfirmationYieldQuantity": p["menge"],
            "ConfirmationScrapQuantity": p["ausschuss"],
        }
    else:
        # Mengen sind bereits teilrückgemeldet; die Endrückmeldung schließt mit Zeiten ab.
        produktiv_min = (p["laufzeit_s"] - p["stillstand_ungeplant_s"]) / 60
        satz |= {
            "FinalConfirmationType": "X",
            "ConfirmationYieldQuantity": "0",
            "ConfirmationScrapQuantity": "0",
            "ConfirmedExecutionStartDate": odata_datum(datetime.fromisoformat(p["start"])),
            "ConfirmedExecutionEndDate": odata_datum(datetime.fromisoformat(p["ende"])),
            "OpWorkQuantityUnit1": "MIN",
            "OpConfirmedWorkQuantity1": f"{produktiv_min:.1f}",
        }
    return "ProdnOrdConf2", satz


class ErpFehler(Exception):
    """Sicher nicht gebucht: Die Outbox darf es erneut versuchen."""


class ErpNichtErreichbar(ErpFehler):
    """ERP vorübergehend nicht erreichbar, die Anfrage wurde nicht ausgeführt."""


class AusgangUnklar(Exception):
    """Die Buchung ging ans ERP, ihr Ausgang ist unbekannt."""


class SapMockZiel:
    """Simuliertes SAP: hängt Belege an eine JSONL-Datei an (optional) und vergibt Nummern.

    ``fehlerquote`` (0…1) simuliert Ausfälle für Demo und Tests, ``unklarquote`` Buchungen ohne
    Antwort: Etwa die Hälfte davon ist trotzdem gebucht und wird bei der Suche gefunden.
    """

    name = "SAP (Mock)"

    def __init__(
        self,
        datei: Path | None = None,
        fehlerquote: float = 0.0,
        unklarquote: float = 0.0,
        zufall: random.Random | None = None,
    ) -> None:
        self._datei = datei
        self.fehlerquote = fehlerquote
        self.unklarquote = unklarquote
        self._zufall = zufall or random.Random()  # noqa: S311 – nur Simulation
        self.belege: dict[str, str] = {}
        if datei is not None and datei.exists():
            for zeile in datei.read_text(encoding="utf-8").splitlines():
                eintrag = json.loads(zeile)
                self.belege[eintrag["schluessel"]] = eintrag["beleg"]
        self._nummern = itertools.count(len(self.belege) + 1)

    async def suchen(self, zustellung: Zustellung) -> str | None:
        if self._zufall.random() < self.fehlerquote:
            raise ErpNichtErreichbar("SAP-Mock: simulierter Ausfall (HTTP 503)")
        return self.belege.get(zustellung.schluessel)

    async def buchen(self, zustellung: Zustellung) -> str:
        if self._zufall.random() >= self.unklarquote:
            return self._anlegen(zustellung)
        if self._zufall.random() < 0.5:
            self._anlegen(zustellung)
        raise AusgangUnklar("SAP-Mock: simulierte Zeitüberschreitung")

    def _anlegen(self, zustellung: Zustellung) -> str:
        entitaet, satz = map_sap_rueckmeldung(zustellung)
        praefix = "49" if entitaet == "A_MaterialDocumentHeader" else "10"
        beleg = f"{praefix}{next(self._nummern):08d}"
        self.belege[zustellung.schluessel] = beleg
        if self._datei is not None:
            eintrag = {
                "schluessel": zustellung.schluessel,
                "beleg": beleg,
                "entitaet": entitaet,
                "daten": satz,
            }
            with self._datei.open("a", encoding="utf-8") as f:
                f.write(json.dumps(eintrag, ensure_ascii=False) + "\n")
        return beleg
