# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Plugin-API: Ausführung eines Auftrags lesen; Signatur in eigenen Plugin-Routen verlangen."""

import json
import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
from fastapi import APIRouter
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.db.models import Event
from app.plugins.api import (
    EventDaten,
    Plugin,
    SignaturErforderlich,
    aktuelle_signatur,
    ausfuehrung_lesen,
    betroffene_auftraege,
)
from tests.auth_helpers import TestIdp
from tests.integration.api_helpers import create_material, ok, problem
from tests.integration.conftest import IntegrationDatabase, as_role
from tests.integration.test_api_ausfuehrung import AUFTRAEGE, _starten, _werker
from tests.integration.test_api_ausfuehrung import setup as setup
from tests.integration.test_api_chargen import (
    CHARGEN,
    beenden,
    freigeben,
    produzieren,
    rezeptur,
    status_setzen,
    wareneingang,
)
from tests.integration.test_api_pruefungen import plan, pruefung
from tests.integration.test_api_signatur import _client_mit, _signatur


async def test_execution_can_be_read_as_json(
    api: AsyncClient,
    idp: TestIdp,
    setup: dict[str, Any],
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    auftrag = setup["auftrag"]
    await _starten(api, idp, auftrag)
    url = f"{AUFTRAEGE}/{auftrag['id']}"
    ok(
        await api.post(
            f"{url}/schritte/1/quittieren",
            json={"istwerte": {"Gewicht": "50.6"}, "kommentar": "Sack nachgefüllt"},
            headers=_werker(idp),
        )
    )
    ok(
        await api.post(
            f"{url}/buchungen",
            json={"id": str(uuid.uuid4()), "menge": "49.5", "ausschuss": "0.5"},
            headers=_werker(idp),
        )
    )

    async with sessionmaker() as session:
        daten = await ausfuehrung_lesen(session, uuid.UUID(auftrag["id"]))
    json.dumps(daten)  # JSON-fähig

    assert daten["format"] == 2
    assert daten["auftrag"]["erp_nr"] == auftrag["erp_nr"]
    assert daten["auftrag"]["status"] == "laufend"
    assert daten["material"]["nummer"] == setup["material"]["nummer"]
    assert daten["rezeptur"]["version"] == 1, "Rezepturversion, nicht der Sperrzähler"
    assert daten["linie"]["uns_pfad"] == setup["linie"]["uns_pfad"]
    einwiegen, mischen = daten["schritte"]
    assert einwiegen["sollparameter"][0] == {
        "name": "Gewicht",
        "soll": "50",
        "einheit": "kg",
        "min": "49.5",
        "max": "50.5",
        "quelle": None,
    }
    quittung = einwiegen["quittung"]
    assert (quittung["istwerte"], quittung["abweichung"], quittung["kommentar"]) == (
        {"Gewicht": "50.6"},
        True,
        "Sack nachgefüllt",
    )
    assert quittung["benutzer"] == "max.muster"
    assert mischen["quittung"] is None
    assert [(b["menge"], b["ausschuss"]) for b in daten["buchungen"]] == [("49.5", "0.5")]
    assert daten["rueckmeldung"]["istmenge"] == "49.5"
    assert daten["rueckmeldung"]["ende"] is None
    # Schritt 1 lag außerhalb der Toleranz: die automatische Abweichung gehört zum Auftrag.
    assert [(a["quelle"], a["status"]) for a in daten["abweichungen"]] == [("sollwert", "offen")]
    assert (daten["pruefplan"], daten["pruefungen_faellig"], daten["pruefungen"]) == (None, 0, [])
    assert (daten["stoermeldungen"], daten["vorstufen"]) == ([], [])


async def _betroffen(
    sessionmaker: async_sessionmaker[AsyncSession], typ: str, kennung: str
) -> list[str]:
    """Aufträge, die das jüngste Event dieses Typs zu ``kennung`` betrifft."""
    async with sessionmaker() as session:
        event = await session.scalar(
            select(Event)
            .where(
                Event.typ == typ,
                Event.payload["id" if "ruf" not in typ else "ausloeser"].astext == kennung,
            )
            .order_by(Event.nr.desc())
            .limit(1)
        )
        assert event is not None
        return [str(a) for a in await betroffene_auftraege(session, EventDaten.aus(event))]


async def test_quality_data_over_all_stages_and_after_the_order(
    api: AsyncClient, idp: TestIdp, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    qs, werker = as_role(idp, "qualitaet"), as_role(idp, "werker")
    roh = await create_material(api, idp, chargenpflichtig=True)
    mischung = await create_material(api, idp, chargenpflichtig=True)
    fertig = await create_material(api, idp, chargenpflichtig=True)
    await rezeptur(api, idp, mischung, roh)
    await rezeptur(api, idp, fertig, mischung)
    await plan(api, idp, fertig, "fertigung")
    lot = await freigeben(api, idp, await wareneingang(api, idp, roh, "100"))
    eins = await produzieren(api, idp, mischung, lot["id"])
    await beenden(api, idp, eins)
    misch_lot = eins["chargen"]["erzeugnis"]
    ok(await status_setzen(api, idp, misch_lot["id"], "frei"))
    zwei = await produzieren(api, idp, fertig, misch_lot["id"])
    auftrag_id = zwei["auftrag"]["id"]
    linie = zwei["auftrag"]["equipment_id"]
    stoerung = {"id": str(uuid.uuid4()), "equipment_id": linie, "titel": "Rührwerk klemmt"}
    ok(await api.post("/api/v1/stoermeldungen", json=stoerung, headers=werker), 201)
    await beenden(api, idp, zwei)

    async def lesen() -> dict[str, Any]:
        async with sessionmaker() as session:
            daten = await ausfuehrung_lesen(session, uuid.UUID(auftrag_id))
        json.dumps(daten)
        return daten

    daten = await lesen()
    assert daten["pruefungen_faellig"] == 1
    assert daten["pruefplan"]["intervall_menge"] is None
    assert [(s["titel"], s["status"]) for s in daten["stoermeldungen"]] == [
        ("Rührwerk klemmt", "offen")
    ]
    assert [v["lot_id"] for v in daten["verbrauch"]] == [misch_lot["id"]]
    assert {v["charge"]: (v["status"], v["verfall"]) for v in daten["vorstufen"]} == {
        lot["chargennr"]: ("frei", "2099-12-31"),
        misch_lot["chargennr"]: ("frei", None),
    }

    # Nach dem Auftragsende: Prüfung n. i. O. mit Grenzen und automatischer Abweichung.
    befund = pruefung(["7", "5", "5"], 1, "zu feucht")
    ok(await api.post(f"{AUFTRAEGE}/{auftrag_id}/pruefungen", json=befund, headers=werker))
    daten = await lesen()
    assert daten["pruefungen_faellig"] == 0
    [p] = daten["pruefungen"]
    assert (p["id"], p["io"], p["kommentar"]) == (befund["id"], False, "zu feucht")
    feuchte, optik = p["merkmale"]
    assert (feuchte["werte"], feuchte["min"], feuchte["max"], feuchte["io"]) == (
        ["7", "5", "5"],
        "4",
        "6",
        False,
    )
    assert (optik["art"], optik["fehlerhaft"], optik["stichprobe"]) == ("attributiv", 1, 5)
    [a] = daten["abweichungen"]
    assert (a["quelle"], a["pruefung_id"], a["status"]) == ("pruefung", befund["id"], "offen")
    assert await _betroffen(sessionmaker, "pruefung.erfasst", befund["id"]) == [auftrag_id]
    assert await _betroffen(sessionmaker, "abweichung.gemeldet", a["id"]) == [auftrag_id]

    # Der Rohstoff steckt über zwei Stufen im Erzeugnis: seine Sperre betrifft beide Aufträge.
    meldung = {
        "id": str(uuid.uuid4()),
        "titel": "Glassplitter",
        "beschreibung": "Lieferantenmeldung",
        "lot_id": lot["id"],
    }
    ok(await api.post("/api/v1/abweichungen", json=meldung, headers=qs), 201)
    antwort = await api.post(
        f"{CHARGEN}/{lot['id']}/rueckruf", json={"kommentar": "Lieferant"}, headers=qs
    )
    assert antwort.status_code == 200
    vorher = {v["charge"]: v["version"] for v in daten["vorstufen"]}
    vorstufen = {v["charge"]: v for v in (await lesen())["vorstufen"]}
    assert all(v["version"] > vorher[charge] for charge, v in vorstufen.items())
    assert vorstufen[lot["chargennr"]]["status"] == "gesperrt"
    assert len(vorstufen[lot["chargennr"]]["offene_abweichungen"]) == 1
    assert vorstufen[misch_lot["chargennr"]]["status"] == "gesperrt"
    beide = sorted([eins["auftrag"]["id"], auftrag_id])
    assert await _betroffen(sessionmaker, "charge.rueckruf", lot["id"]) == beide
    assert await _betroffen(sessionmaker, "abweichung.gemeldet", meldung["id"]) == beide


class Unterschrift(Plugin):
    """Eigene Route, die eine Signatur verlangt (z. B. Prüfung eines Berichts)."""

    name = "unterschrift"

    def register_routes(self, router: APIRouter) -> None:
        @router.post("/pruefen")
        async def pruefen() -> dict[str, str]:
            signatur = aktuelle_signatur()
            if signatur is None or signatur.bedeutung != "Geprüft":
                raise SignaturErforderlich("Geprüft", "Bericht unterschreiben")
            return {"unterzeichner": signatur.unterzeichner.username}


@pytest.fixture
async def client(
    migrated_db: IntegrationDatabase, app_engine: AsyncEngine, idp: TestIdp
) -> AsyncIterator[AsyncClient]:
    pfad = "tests.integration.test_plugin_ausfuehrung:Unterschrift"
    async for c in _client_mit(pfad, migrated_db, app_engine, idp):
        yield c


async def test_plugin_route_can_require_a_signature(client: AsyncClient, idp: TestIdp) -> None:
    url = "/api/v1/plugins/unterschrift/pruefen"
    gefordert = problem(await client.post(url), 428)
    assert gefordert["signatur"]["bedeutung"] == "Geprüft"
    antwort = await client.post(url, headers=_signatur(idp, "quinn.qs", bedeutung="Geprüft"))
    assert ok(antwort) == {"unterzeichner": "quinn.qs"}
