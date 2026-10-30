# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ERP-Rückmeldung: Outbox-Einträge entstehen in der Transaktion der Buchung."""

import uuid
from typing import Any

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import ErpRueckmeldung
from tests.auth_helpers import TestIdp
from tests.integration.api_helpers import create_material, ok, problem
from tests.integration.conftest import as_role
from tests.integration.test_api_ausfuehrung import AUFTRAEGE, _grund, _starten, _v, _werker
from tests.integration.test_api_ausfuehrung import setup as setup
from tests.integration.test_api_chargen import (
    freigeben,
    gestarteter_auftrag,
    rezeptur,
    verbrauch,
    wareneingang,
)

Sm = async_sessionmaker[AsyncSession]


async def _outbox(sessionmaker: Sm, auftrag_id: str) -> list[ErpRueckmeldung]:
    async with sessionmaker() as session:
        rows = await session.scalars(
            select(ErpRueckmeldung)
            .where(ErpRueckmeldung.job_order_id == uuid.UUID(auftrag_id))
            .order_by(ErpRueckmeldung.nr)
        )
        return list(rows)


async def test_bookings_and_finish_are_queued_once_in_order(
    api: AsyncClient, idp: TestIdp, setup: dict[str, Any], sessionmaker: Sm
) -> None:
    auftrag_id = setup["auftrag"]["id"]
    url = f"{AUFTRAEGE}/{auftrag_id}"
    werker = _werker(idp)

    # Vor dem Start scheitert die Buchung – und hinterlässt nichts in der Outbox.
    problem(
        await api.post(
            f"{url}/buchungen", json={"id": str(uuid.uuid4()), "menge": "1"}, headers=werker
        ),
        409,
    )
    assert await _outbox(sessionmaker, auftrag_id) == []

    state = await _starten(api, idp, setup["auftrag"])
    buchung = {"id": str(uuid.uuid4()), "menge": "250", "ausschuss": "2.5"}
    ok(await api.post(f"{url}/buchungen", json=buchung, headers=werker))
    ok(await api.post(f"{url}/buchungen", json=buchung, headers=werker))
    problem(await api.post(f"{url}/buchungen", json={**buchung, "menge": "1"}, headers=werker), 409)
    korrektur = {"id": str(uuid.uuid4()), "menge": "-10", "kommentar": "Falsch gezählt"}
    state = ok(await api.post(f"{url}/buchungen", json=korrektur, headers=werker))

    grund = await _grund(api, idp, "MATERIAL")
    state = ok(
        await api.post(
            f"{url}/unterbrechen",
            json={"grund_id": grund["id"]},
            headers={**werker, **_v(state)},
        )
    )
    state = ok(await api.post(f"{url}/fortsetzen", headers={**werker, **_v(state)}))
    state = ok(
        await api.post(
            f"{url}/schritte/1/quittieren", json={"istwerte": {"Gewicht": "50"}}, headers=werker
        )
    )
    ok(await api.post(f"{url}/beenden", headers={**werker, **_v(state)}))

    eintraege = await _outbox(sessionmaker, auftrag_id)
    assert [(e.art, e.status, e.versuche) for e in eintraege] == [
        ("menge", "offen", 0),
        ("menge", "offen", 0),
        ("abschluss", "offen", 0),
    ]
    menge, korr, abschluss = eintraege
    assert menge.schluessel == buchung["id"]
    assert menge.payload == {
        "erp_nr": setup["auftrag"]["erp_nr"],
        "menge": "250",
        "ausschuss": "2.5",
        "einheit": setup["material"]["einheit"],
    }
    assert (korr.payload["menge"], korr.payload["ausschuss"]) == ("-10", "0")
    assert abschluss.schluessel == f"{auftrag_id}:abschluss"
    assert (abschluss.payload["istmenge"], abschluss.payload["ausschuss"]) == ("240", "2.5")
    assert abschluss.payload["stillstand_geplant_s"] == 0
    assert abschluss.payload["laufzeit_s"] >= abschluss.payload["stillstand_ungeplant_s"] >= 0


async def test_consumption_is_queued_with_material_and_lot(
    api: AsyncClient, idp: TestIdp, sessionmaker: Sm
) -> None:
    werker = as_role(idp, "werker")
    rohstoff = await create_material(api, idp, chargenpflichtig=True)
    erzeugnis = await create_material(api, idp, chargenpflichtig=True)
    await rezeptur(api, idp, erzeugnis, rohstoff)
    roh = await freigeben(api, idp, await wareneingang(api, idp, rohstoff, "100"))
    auftrag = await gestarteter_auftrag(api, idp, erzeugnis, "50")
    url = f"{AUFTRAEGE}/{auftrag['auftrag']['id']}/verbrauch"

    buchung = verbrauch(roh["id"], "30")
    ok(await api.post(url, json=buchung, headers=werker))
    ok(await api.post(url, json=buchung, headers=werker))
    problem(await api.post(url, json=verbrauch(roh["id"], "500"), headers=werker), 409)

    [eintrag] = await _outbox(sessionmaker, auftrag["auftrag"]["id"])
    assert (eintrag.art, eintrag.schluessel) == ("verbrauch", buchung["id"])
    assert eintrag.payload == {
        "erp_nr": auftrag["auftrag"]["erp_nr"],
        "material_nummer": rohstoff["nummer"],
        "chargennr": roh["chargennr"],
        "menge": "30",
        "einheit": rohstoff["einheit"],
    }
