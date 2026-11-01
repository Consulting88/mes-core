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
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.plugins.api import Plugin, SignaturErforderlich, aktuelle_signatur, ausfuehrung_lesen
from tests.auth_helpers import TestIdp
from tests.integration.api_helpers import ok, problem
from tests.integration.conftest import IntegrationDatabase
from tests.integration.test_api_ausfuehrung import AUFTRAEGE, _starten, _werker
from tests.integration.test_api_ausfuehrung import setup as setup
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

    assert daten["format"] == 1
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
