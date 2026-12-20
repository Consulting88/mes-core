# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""SAP S/4HANA über OData v2 – gegen ein simuliertes SAP (httpx.MockTransport)."""

import base64
import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from app.config import Settings
from app.domain.erp_rueckmeldung import Zustellung
from app.integrations.erp import AusgangUnklar, ErpFehler, ErpNichtErreichbar
from app.integrations.sap_odata import (
    SapClient,
    SapFehler,
    SapODataQuelle,
    SapODataZiel,
    SapVerbindung,
)
from app.main import build_erp_quelle, build_erp_ziel, build_sap_client

AUFTRAEGE = "/sap/opu/odata/sap/API_PRODUCTION_ORDER_2_SRV/A_ProductionOrder_2"
RUECKMELDUNG = "/sap/opu/odata/sap/API_PROD_ORDER_CONFIRMATION_2_SRV"
MATERIALBELEG = "/sap/opu/odata/sap/API_MATERIAL_DOCUMENT_SRV"

Handler = Callable[[httpx.Request], httpx.Response]


def _client(handler: Handler, **verbindung: Any) -> SapClient:
    return SapClient(
        SapVerbindung(url="https://s4.test/", **verbindung),
        transport=httpx.MockTransport(handler),
    )


def _odata(*saetze: dict[str, Any], weiter: str | None = None) -> httpx.Response:
    d: dict[str, Any] = {"results": list(saetze)}
    if weiter:
        d["__next"] = weiter
    return httpx.Response(200, json={"d": d})


def _auftrag(nr: str, **felder: Any) -> dict[str, Any]:
    return {
        "ManufacturingOrder": nr,
        "Material": "100-4711",
        "TotalQuantity": "1200.000",
        "ProductionUnit": "KG",
        "MfgOrderPlannedStartDate": "/Date(1793260800000)/",
        "ProductionPlant": "1010",
        "OrderIsReleased": "X",
        "OrderIsTechnicallyCompleted": "",
        **felder,
    }


async def test_source_pages_filters_and_maps_work_centers() -> None:
    anfragen: list[httpx.Request] = []

    def sap(request: httpx.Request) -> httpx.Response:
        anfragen.append(request)
        if request.url.params.get("$skiptoken") == "2":
            # Zweite Seite: ein Auftrag, den SAP trotz Filter als abgeschlossen liefert.
            return _odata(_auftrag("000001000125", OrderIsTechnicallyCompleted="X"))
        return _odata(
            _auftrag(
                "000001000123",
                to_ProductionOrderOperation={
                    "results": [
                        {"ManufacturingOrderOperation": "0020", "WorkCenter": "VERP01"},
                        {"ManufacturingOrderOperation": "0010", "WorkCenter": "MISCH01"},
                    ]
                },
            ),
            _auftrag("000001000124", to_ProductionOrderOperation={"results": []}),
            weiter=f"https://s4.test{AUFTRAEGE}?$skiptoken=2&sap-client=100",
        )

    client = _client(sap, mandant="100", benutzer="MES_COMM", passwort="geheim")
    quelle = SapODataQuelle(client, {"MISCH01": "werk1/mischerei/linie1"}, werk="1010")
    zeilen = await quelle.offene_auftraege()
    await client.aclose()

    assert [(z.erp_nr, z.linie) for z in zeilen] == [
        ("1000123", "werk1/mischerei/linie1"),  # erster Vorgang bestimmt die Linie
        ("1000124", None),
    ]
    assert zeilen[0].einheit == "kg"
    assert zeilen[0].termin == datetime.fromtimestamp(1793260800, tz=UTC)
    erste = anfragen[0]
    assert erste.url.path == AUFTRAEGE
    assert erste.url.params["sap-client"] == "100"
    assert erste.url.params["$filter"] == (
        "OrderIsReleased eq 'X' and OrderIsTechnicallyCompleted eq '' and ProductionPlant eq '1010'"
    )
    assert erste.url.params["$expand"] == "to_ProductionOrderOperation"
    assert (
        erste.headers["Authorization"] == "Basic " + base64.b64encode(b"MES_COMM:geheim").decode()
    )
    assert anfragen[1].url.params["$skiptoken"] == "2", "folgt __next"


async def test_source_without_line_mapping_does_not_expand_and_quotes_plant() -> None:
    anfragen: list[httpx.Request] = []

    def sap(request: httpx.Request) -> httpx.Response:
        anfragen.append(request)
        return _odata()

    client = _client(sap, api_key="hub-key")
    assert await SapODataQuelle(client, {}, werk="O'Brien").offene_auftraege() == []
    await client.aclose()

    assert "$expand" not in anfragen[0].url.params
    assert anfragen[0].url.params["$filter"].endswith("ProductionPlant eq 'O''Brien'")
    assert anfragen[0].headers["APIKey"] == "hub-key"


def _zustellung(art: str, **payload: Any) -> Zustellung:
    basis = {"erp_nr": "1000123", "einheit": "kg"}
    return Zustellung(
        schluessel="0b7c3c1e-2f7e-4a52-9d0e-6a1d1c2b3a4f",
        art=art,
        payload={**basis, **payload},
        angelegt_am=datetime(2026, 12, 2, 10, tzinfo=UTC),
    )


async def _senden(ziel: SapODataZiel, zustellung: Zustellung) -> str:
    """Wie die Outbox: erst suchen, dann buchen."""
    return await ziel.suchen(zustellung) or await ziel.buchen(zustellung)


class SimuliertesSap:
    """Merkt sich Anfragen; Antworten je Fall über die Attribute."""

    def __init__(self) -> None:
        self.anfragen: list[httpx.Request] = []
        self.vorhanden: list[dict[str, Any]] = []
        self.token_abgelaufen = False
        self.post_status = 201
        self.post_fehler: dict[str, Any] | None = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.anfragen.append(request)
        if request.method == "GET" and request.headers.get("x-csrf-token") == "fetch":
            return httpx.Response(200, headers={"x-csrf-token": f"tok-{len(self.anfragen)}"})
        if request.method == "GET":
            return _odata(*self.vorhanden)
        if self.token_abgelaufen:
            self.token_abgelaufen = False
            return httpx.Response(403, headers={"x-csrf-token": "Required"})
        if self.post_fehler is not None:
            return httpx.Response(self.post_status, json={"error": self.post_fehler})
        satz = json.loads(request.content)
        if request.url.path.endswith("ProdnOrdConf2"):
            return httpx.Response(
                201,
                json={"d": {**satz, "ConfirmationGroup": "0000012345", "ConfirmationCount": "1"}},
            )
        return httpx.Response(
            201,
            json={"d": {**satz, "MaterialDocument": "4900001234", "MaterialDocumentYear": "2026"}},
        )

    def posts(self) -> list[httpx.Request]:
        return [a for a in self.anfragen if a.method == "POST"]


async def test_target_posts_quantity_confirmation_with_csrf_token() -> None:
    sap = SimuliertesSap()
    client = _client(sap)
    ziel = SapODataZiel(client, vorgang="0020", folge="0")

    beleg = await _senden(ziel, _zustellung("menge", menge="120", ausschuss="2"))

    assert beleg == "0000012345/1"
    [post] = sap.posts()
    assert post.url.path == f"{RUECKMELDUNG}/ProdnOrdConf2"
    assert post.headers["x-csrf-token"].startswith("tok-")
    satz = json.loads(post.content)
    assert (satz["OrderID"], satz["OrderOperation"], satz["Sequence"]) == (
        "000001000123",
        "0020",
        "0",
    )
    assert (satz["ConfirmationYieldQuantity"], satz["ConfirmationScrapQuantity"]) == ("120", "2")
    # Vor dem Buchen wurde nach einem Beleg mit dem Schlüssel gesucht.
    suche = sap.anfragen[0]
    assert (
        "ConfirmationText eq '0b7c3c1e-2f7e-4a52-9d0e-6a1d1c2b3a4f'" in suche.url.params["$filter"]
    )
    # Ein zweites Senden nutzt das Token weiter.
    await _senden(ziel, _zustellung("menge", menge="5", ausschuss="0"))
    assert sum(1 for a in sap.anfragen if a.headers.get("x-csrf-token") == "fetch") == 1
    await client.aclose()


async def test_target_is_idempotent_via_document_text() -> None:
    sap = SimuliertesSap()
    sap.vorhanden = [{"ConfirmationGroup": "0000099999", "ConfirmationCount": "3"}]
    client = _client(sap)

    beleg = await _senden(SapODataZiel(client), _zustellung("menge", menge="1", ausschuss="0"))
    await client.aclose()

    assert beleg == "0000099999/3"
    assert sap.posts() == [], "schon gebucht – nicht doppelt"


async def test_target_renews_expired_csrf_token_once() -> None:
    sap = SimuliertesSap()
    client = _client(sap)
    ziel = SapODataZiel(client)
    await _senden(ziel, _zustellung("menge", menge="1", ausschuss="0"))

    sap.token_abgelaufen = True
    assert await _senden(ziel, _zustellung("menge", menge="2", ausschuss="0")) == "0000012345/1"
    await client.aclose()

    tokens = [a.headers["x-csrf-token"] for a in sap.posts()]
    assert len(tokens) == 3 and tokens[1] != tokens[2], "abgelaufenes Token neu geholt"


async def test_target_books_consumption_as_material_document() -> None:
    sap = SimuliertesSap()
    client = _client(sap)

    beleg = await _senden(
        SapODataZiel(client),
        _zustellung("verbrauch", menge="-1.5", material_nummer="200-1001", chargennr="CH-1"),
    )
    await client.aclose()

    assert beleg == "4900001234"
    [post] = sap.posts()
    assert post.url.path == f"{MATERIALBELEG}/A_MaterialDocumentHeader"
    [position] = json.loads(post.content)["to_MaterialDocumentItem"]
    assert (position["GoodsMovementType"], position["QuantityInEntryUnit"]) == ("262", "1.5")
    assert (
        "MaterialDocumentHeaderText eq '0b7c3c1e-2f7e-4a52-9"
        in sap.anfragen[0].url.params["$filter"]
    )


async def test_errors_are_classified_for_the_outbox() -> None:
    sap = SimuliertesSap()
    sap.post_status = 400
    sap.post_fehler = {"code": "RU/372", "message": {"lang": "de", "value": "Vorgang fehlt"}}
    client = _client(sap)
    ziel = SapODataZiel(client)
    with pytest.raises(SapFehler, match="RU/372: Vorgang fehlt"):
        await _senden(ziel, _zustellung("menge", menge="1", ausschuss="0"))

    await client.aclose()

    def netz_weg(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("keine Route", request=request)

    weg = _client(netz_weg)
    with pytest.raises(ErpNichtErreichbar, match="nicht erreichbar"):
        await SapODataQuelle(weg, {}).offene_auftraege()
    await weg.aclose()


@pytest.mark.parametrize(
    "antwort",
    [
        httpx.ReadTimeout("zu langsam"),
        httpx.WriteTimeout("zu langsam"),
        httpx.ReadError("Verbindung getrennt"),
        httpx.RemoteProtocolError("Server disconnected without sending a response"),
        httpx.Response(500, json={"error": {"code": "X", "message": {"value": "Dump"}}}),
        httpx.Response(502, text="Bad Gateway"),
        httpx.Response(504, text="Gateway Timeout"),
        httpx.Response(408, text="Request Timeout"),
        httpx.Response(302, headers={"location": "/login"}),
        httpx.Response(201, text="<html>"),
        httpx.Response(201, json={"d": {"ConfirmationGroup": "", "ConfirmationCount": "1"}}),
        httpx.Response(201, json={"d": None}),
        httpx.Response(204),
    ],
    ids=lambda a: type(a).__name__ if isinstance(a, Exception) else f"{a.status_code}",
)
async def test_unknown_outcome_after_sending(antwort: httpx.Response | Exception) -> None:
    sap = SimuliertesSap()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method != "POST":
            return sap(request)
        if isinstance(antwort, Exception):
            raise antwort
        return antwort

    client = _client(handler)
    with pytest.raises(AusgangUnklar):
        await SapODataZiel(client).buchen(_zustellung("menge", menge="1", ausschuss="0"))
    await client.aclose()


@pytest.mark.parametrize(
    ("antwort", "methode"),
    [
        (httpx.ConnectError("keine Route"), "POST"),
        (httpx.ConnectTimeout("keine Route"), "POST"),
        (httpx.Response(401), "POST"),
        (httpx.Response(403), "POST"),
        (httpx.Response(422), "POST"),
        (httpx.Response(429), "POST"),
        # Ohne CSRF-Token geht die Buchung gar nicht erst los.
        (httpx.ReadTimeout("zu langsam"), "GET"),
        (httpx.Response(503), "GET"),
        (httpx.Response(200), "GET"),
    ],
)
async def test_certain_failure_may_be_retried(
    antwort: httpx.Response | Exception, methode: str
) -> None:
    sap = SimuliertesSap()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method != methode:
            return sap(request)
        if isinstance(antwort, Exception):
            raise antwort
        return antwort

    client = _client(handler)
    with pytest.raises(ErpFehler):
        await SapODataZiel(client).buchen(_zustellung("menge", menge="1", ausschuss="0"))
    await client.aclose()


async def test_search_ignores_cancelled_documents() -> None:
    sap = SimuliertesSap()
    client = _client(sap)
    ziel = SapODataZiel(client)
    menge = _zustellung("menge", menge="1", ausschuss="0")
    sap.vorhanden = [
        {"ConfirmationGroup": "1", "ConfirmationCount": "1", "IsReversed": True},
        {"ConfirmationGroup": "1", "ConfirmationCount": "2", "IsReversal": "X"},
    ]
    assert await ziel.suchen(menge) is None
    sap.vorhanden.append({"ConfirmationGroup": "1", "ConfirmationCount": "3", "IsReversed": False})
    assert await ziel.suchen(menge) == "1/3"
    sap.vorhanden = [{"ConfirmationText": "von Hand", "ConfirmationGroup": "9"}]
    with pytest.raises(SapFehler, match="Filter wirkt nicht"):
        await ziel.suchen(menge)

    def beleg(nr: str, **position: Any) -> dict[str, Any]:
        return {"MaterialDocument": nr, "to_MaterialDocumentItem": {"results": [position]}}

    verbrauch = _zustellung("verbrauch", menge="1", material_nummer="M", chargennr="C")
    sap.vorhanden = [
        beleg("49001", GoodsMovementIsCancelled=True, ReversedMaterialDocument=""),
        beleg("49002", GoodsMovementIsCancelled=False, ReversedMaterialDocument="49001"),
    ]
    assert await ziel.suchen(verbrauch) is None
    sap.vorhanden.append(
        beleg("49003", GoodsMovementIsCancelled=False, ReversedMaterialDocument="")
    )
    assert await ziel.suchen(verbrauch) == "49003"
    await client.aclose()


@pytest.fixture
def basis_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MES_DATABASE_URL", "postgresql+asyncpg://u@db/mes")
    monkeypatch.setenv("MES_OIDC_ISSUER", "http://keycloak.test/realms/mes")
    for name in ("MES_ERP_ADAPTER", "MES_SAP_URL", "MES_CONFIG_FILE"):
        monkeypatch.delenv(name, raising=False)


@pytest.mark.usefixtures("basis_env")
async def test_settings_select_the_sap_adapter() -> None:
    with pytest.raises(ValidationError, match="MES_SAP_URL"):
        Settings(erp_adapter="sap")

    settings = Settings(
        erp_adapter="sap",
        sap_url="https://s4.example.com",
        sap_benutzer="MES_COMM",
        sap_passwort=SecretStr("geheim"),
        sap_vorgang="0020",
    )
    sap = build_sap_client(settings)
    assert sap is not None
    assert isinstance(build_erp_quelle(settings, sap), SapODataQuelle)
    ziel = build_erp_ziel(settings, sap)
    assert isinstance(ziel, SapODataZiel)
    assert ziel.name == "SAP S/4HANA (OData)"
    await sap.aclose()
    assert build_sap_client(Settings(erp_adapter="mock")) is None


async def test_source_follows_relative_next_links() -> None:
    seiten: list[str | None] = []

    def sap(request: httpx.Request) -> httpx.Response:
        seiten.append(request.url.params.get("$skiptoken"))
        if request.url.params.get("$skiptoken"):
            return _odata(_auftrag("000001000124"))
        return _odata(_auftrag("000001000123"), weiter="A_ProductionOrder_2?$skiptoken=500")

    client = _client(sap)
    zeilen = await SapODataQuelle(client, {}).offene_auftraege()
    await client.aclose()

    assert [z.erp_nr for z in zeilen] == ["1000123", "1000124"]
    assert seiten == [None, "500"]
