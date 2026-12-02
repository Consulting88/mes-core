# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""SAP S/4HANA über OData v2: Fertigungsaufträge lesen, Rückmeldungen buchen.

Dieselbe Abbildung wie der Mock (``app.integrations.erp``), echte Transportschicht:

* Aufträge: ``API_PRODUCTION_ORDER_2_SRV/A_ProductionOrder_2`` – freigegeben und nicht technisch
  abgeschlossen (Kennzeichen „X“/leer), optional je Werk; serverseitiges Blättern über
  ``__next``. Der Arbeitsplatz kommt aus dem ersten Vorgang (``to_ProductionOrderOperation``).
* Rückmeldungen: ``API_PROD_ORDER_CONFIRMATION_2_SRV/ProdnOrdConf2`` (Mengen, Abschluss) und
  ``API_MATERIAL_DOCUMENT_SRV/A_MaterialDocumentHeader`` (Verbrauch).

Schreiben braucht ein CSRF-Token (``x-csrf-token: fetch``) samt Session-Cookies; läuft es ab,
holt der Client einmal ein neues. SAP kennt keine Idempotenzschlüssel: Vor dem Buchen sucht
das Ziel deshalb einen Beleg mit dem Schlüssel im Belegtext (Rückmeldetext bzw.
Kopftext des Materialbelegs) und liefert dessen Nummer, statt doppelt zu buchen.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from app.domain.auftrag import AuftragsZeile
from app.domain.erp_rueckmeldung import Zustellung
from app.integrations.erp import ErpNichtErreichbar, map_sap_auftrag, map_sap_rueckmeldung

AUFTRAG_FELDER = (
    "ManufacturingOrder",
    "Material",
    "TotalQuantity",
    "ProductionUnit",
    "MfgOrderPlannedStartDate",
    "ProductionPlant",
    "OrderIsReleased",
    "OrderIsTechnicallyCompleted",
)
MAX_SEITEN = 100
"""Schutz vor Endlosschleifen beim Blättern (bei 500 je Seite: 50 000 Aufträge)."""


class SapFehler(Exception):
    """SAP hat die Anfrage fachlich abgelehnt (4xx); die Meldung kommt aus SAP."""


@dataclass(frozen=True, slots=True)
class SapVerbindung:
    url: str
    """Basis-URL des Systems, z. B. ``https://s4.example.com``."""
    mandant: str | None = None
    """``sap-client``; leer = Standardmandant der Verbindung."""
    benutzer: str | None = None
    passwort: str | None = None
    """Basic Auth des Kommunikationsbenutzers."""
    api_key: str | None = None
    """Header ``APIKey`` (SAP Business Accelerator Hub, Sandbox)."""
    timeout_s: float = 30.0
    ca_datei: Path | None = None
    """Eigene CA für das TLS-Zertifikat des SAP-Systems."""
    auftrag_pfad: str = "/sap/opu/odata/sap/API_PRODUCTION_ORDER_2_SRV"
    rueckmeldung_pfad: str = "/sap/opu/odata/sap/API_PROD_ORDER_CONFIRMATION_2_SRV"
    materialbeleg_pfad: str = "/sap/opu/odata/sap/API_MATERIAL_DOCUMENT_SRV"


def _odata_text(wert: str) -> str:
    """String-Literal für ``$filter``: einfache Anführungszeichen verdoppeln."""
    return "'" + wert.replace("'", "''") + "'"


def _sap_meldung(response: httpx.Response) -> str:
    try:
        fehler = response.json()["error"]
        meldung = fehler["message"]["value"] if isinstance(fehler["message"], dict) else fehler
        return f"{fehler.get('code', response.status_code)}: {meldung}"
    except (ValueError, KeyError, TypeError):
        return f"HTTP {response.status_code}: {response.text[:300]}"


class SapClient:
    """Dünner OData-v2-Client mit Anmeldung, Mandant und CSRF-Token."""

    def __init__(
        self, verbindung: SapVerbindung, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        headers = {"Accept": "application/json"}
        if verbindung.api_key:
            headers["APIKey"] = verbindung.api_key
        auth = (
            httpx.BasicAuth(verbindung.benutzer, verbindung.passwort or "")
            if verbindung.benutzer
            else None
        )
        self.verbindung = verbindung
        self._http = httpx.AsyncClient(
            base_url=verbindung.url.rstrip("/"),
            headers=headers,
            auth=auth,
            params={"sap-client": verbindung.mandant} if verbindung.mandant else None,
            timeout=verbindung.timeout_s,
            verify=str(verbindung.ca_datei) if verbindung.ca_datei else True,
            transport=transport,
        )
        self._csrf: dict[str, str] = {}

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _schicken(self, request: httpx.Request) -> httpx.Response:
        try:
            return await self._http.send(request)
        except httpx.TransportError as exc:
            raise ErpNichtErreichbar(f"SAP nicht erreichbar: {exc!r}") from exc

    @staticmethod
    def _pruefen(response: httpx.Response) -> httpx.Response:
        """Vorübergehende Fehler (Anmeldung, Last, Ausfall) → ``ErpNichtErreichbar``,
        fachliche Ablehnung → ``SapFehler``; beides führt in der Outbox zur Wiederholung."""
        if response.status_code >= 500 or response.status_code in (401, 403, 408, 429):
            raise ErpNichtErreichbar(f"SAP {_sap_meldung(response)}")
        if response.status_code >= 400:
            raise SapFehler(_sap_meldung(response))
        return response

    async def lesen(self, pfad: str, params: Mapping[str, str] | None = None) -> dict[str, Any]:
        request = self._http.build_request(
            "GET", pfad, params={"$format": "json", **(params or {})}
        )
        daten: dict[str, Any] = self._pruefen(await self._schicken(request)).json()["d"]
        return daten

    async def _token(self, service: str, *, neu: bool = False) -> str:
        if neu or service not in self._csrf:
            request = self._http.build_request(
                "GET", f"{service}/", headers={"x-csrf-token": "fetch"}
            )
            response = self._pruefen(await self._schicken(request))
            token = response.headers.get("x-csrf-token", "")
            if not token or token.lower() == "required":
                raise ErpNichtErreichbar("SAP liefert kein CSRF-Token")
            self._csrf[service] = token
        return self._csrf[service]

    async def anlegen(self, service: str, entitaet: str, satz: Mapping[str, Any]) -> dict[str, Any]:
        """POST mit CSRF-Token; ein abgelaufenes Token wird einmal erneuert."""
        for versuch in range(2):
            request = self._http.build_request(
                "POST",
                f"{service}/{entitaet}",
                json=satz,
                headers={"x-csrf-token": await self._token(service, neu=versuch > 0)},
            )
            response = await self._schicken(request)
            abgelaufen = (
                response.status_code == 403
                and response.headers.get("x-csrf-token", "").lower() == "required"
            )
            if abgelaufen and versuch == 0:
                continue
            daten: dict[str, Any] = self._pruefen(response).json()["d"]
            return daten
        raise ErpNichtErreichbar("SAP lehnt das CSRF-Token ab")


class SapODataQuelle:
    """Offene Fertigungsaufträge aus SAP S/4HANA."""

    name = "SAP S/4HANA (OData)"

    def __init__(
        self,
        client: SapClient,
        arbeitsplatz_linie: Mapping[str, str],
        *,
        werk: str | None = None,
        seitengroesse: int = 500,
    ) -> None:
        self._client = client
        self._arbeitsplatz_linie = arbeitsplatz_linie
        self._werk = werk
        self._seitengroesse = seitengroesse

    def _parameter(self) -> dict[str, str]:
        filter_ = "OrderIsReleased eq 'X' and OrderIsTechnicallyCompleted eq ''"
        if self._werk:
            filter_ += f" and ProductionPlant eq {_odata_text(self._werk)}"
        params = {
            "$filter": filter_,
            "$select": ",".join(AUFTRAG_FELDER),
            "$top": str(self._seitengroesse),
            "$orderby": "MfgOrderPlannedStartDate,ManufacturingOrder",
        }
        if self._arbeitsplatz_linie:
            # Der Arbeitsplatz steht am Vorgang; der erste Vorgang bestimmt die Linie.
            params["$expand"] = "to_ProductionOrderOperation"
            params["$select"] += (
                ",to_ProductionOrderOperation/ManufacturingOrderOperation"
                ",to_ProductionOrderOperation/WorkCenter"
            )
        return params

    async def offene_auftraege(self) -> list[AuftragsZeile]:
        pfad = f"{self._client.verbindung.auftrag_pfad}/A_ProductionOrder_2"
        params: Mapping[str, str] = self._parameter()
        saetze: list[dict[str, Any]] = []
        for _ in range(MAX_SEITEN):
            daten = await self._client.lesen(pfad, params)
            saetze.extend(daten.get("results", []))
            weiter = daten.get("__next")
            if not weiter:
                break
            # ``__next`` (absolut oder relativ) enthält Pfad und Parameter inkl. $skiptoken.
            naechste = httpx.URL(f"https://sap{pfad}").join(str(weiter))
            pfad, params = naechste.path, dict(naechste.params)
        return [
            map_sap_auftrag(i, {**raw, "WorkCenter": _arbeitsplatz(raw)}, self._arbeitsplatz_linie)
            for i, raw in enumerate(saetze, start=1)
            # Doppelt hält besser: Kennzeichen „X“ bzw. true, falls der Filter ignoriert wird.
            if raw.get("OrderIsReleased", True) and not raw.get("OrderIsTechnicallyCompleted")
        ]


def _arbeitsplatz(raw: Mapping[str, Any]) -> str:
    if raw.get("WorkCenter"):
        return str(raw["WorkCenter"])
    vorgaenge = (raw.get("to_ProductionOrderOperation") or {}).get("results", [])
    vorgaenge = sorted(vorgaenge, key=lambda v: str(v.get("ManufacturingOrderOperation", "")))
    return str(vorgaenge[0].get("WorkCenter", "")) if vorgaenge else ""


class SapODataZiel:
    """Bucht Rückmeldungen in SAP S/4HANA; idempotent über den Schlüssel im Belegtext."""

    name = "SAP S/4HANA (OData)"

    def __init__(self, client: SapClient, *, vorgang: str = "0010", folge: str = "0") -> None:
        self._client = client
        self._vorgang = vorgang
        self._folge = folge

    async def _vorhanden(self, entitaet: str, satz: Mapping[str, Any]) -> str | None:
        v = self._client.verbindung
        if entitaet == "ProdnOrdConf2":
            daten = await self._client.lesen(
                f"{v.rueckmeldung_pfad}/ProdnOrdConf2",
                {
                    "$filter": f"OrderID eq {_odata_text(satz['OrderID'])} and "
                    f"ConfirmationText eq {_odata_text(satz['ConfirmationText'])}",
                    "$select": "ConfirmationGroup,ConfirmationCount",
                    "$top": "1",
                },
            )
            treffer = daten.get("results", [])
            return _rueckmeldenummer(treffer[0]) if treffer else None
        daten = await self._client.lesen(
            f"{v.materialbeleg_pfad}/A_MaterialDocumentHeader",
            {
                "$filter": "MaterialDocumentHeaderText eq "
                + _odata_text(satz["MaterialDocumentHeaderText"]),
                "$select": "MaterialDocument,MaterialDocumentYear",
                "$top": "1",
            },
        )
        treffer = daten.get("results", [])
        return str(treffer[0]["MaterialDocument"]) if treffer else None

    async def senden(self, zustellung: Zustellung) -> str:
        entitaet, satz = map_sap_rueckmeldung(zustellung, vorgang=self._vorgang, folge=self._folge)
        if beleg := await self._vorhanden(entitaet, satz):
            return beleg
        v = self._client.verbindung
        service = v.rueckmeldung_pfad if entitaet == "ProdnOrdConf2" else v.materialbeleg_pfad
        angelegt = await self._client.anlegen(service, entitaet, satz)
        if entitaet == "ProdnOrdConf2":
            return _rueckmeldenummer(angelegt)
        return str(angelegt["MaterialDocument"])


def _rueckmeldenummer(satz: Mapping[str, Any]) -> str:
    """Rückmeldung in SAP: Rückmeldenummer/Zähler, z. B. ``0000012345/00000001``."""
    return f"{satz['ConfirmationGroup']}/{satz['ConfirmationCount']}"
