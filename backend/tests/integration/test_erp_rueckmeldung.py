# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ERP-Rückmeldung: Outbox-Einträge entstehen in der Transaktion der Buchung."""

import asyncio
import uuid
from typing import Any

from httpx import AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import ErpRueckmeldung, Event
from app.domain.erp_rueckmeldung import Zustellung
from app.domain.permissions import Principal
from app.integrations.erp import ErpNichtErreichbar
from app.services.erp_rueckmeldung import zustellen
from tests.auth_helpers import TestIdp
from tests.integration.api_helpers import create_linie, create_material, ok, problem
from tests.integration.conftest import as_role
from tests.integration.test_api_ausfuehrung import (
    AUFTRAEGE,
    _freigegebener_auftrag,
    _grund,
    _material_mit_rezeptur,
    _starten,
    _v,
    _werker,
)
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


class FakeZiel:
    """Schlägt für Schlüssel in ``stoerung`` fehl und protokolliert jeden Versuch."""

    name = "Fake"

    def __init__(self, verzoegerung: float = 0.0) -> None:
        self.stoerung: set[str] = set()
        self.versuche: list[str] = []
        self._verzoegerung = verzoegerung

    async def suchen(self, zustellung: Zustellung) -> str | None:
        return None

    async def buchen(self, zustellung: Zustellung) -> str:
        self.versuche.append(zustellung.schluessel)
        await asyncio.sleep(self._verzoegerung)
        if zustellung.schluessel in self.stoerung:
            raise ErpNichtErreichbar("keine Verbindung")
        return f"B-{zustellung.schluessel[:8]}"


SYSTEM = Principal(subject="system:test", username="erp-test", name="Test", roles=frozenset())


async def _alles_zustellen(sm: Sm, ziel: FakeZiel, max_versuche: int = 3) -> None:
    while await zustellen(sm, ziel, SYSTEM, max_versuche=max_versuche):
        pass


async def _jetzt_faellig(sm: Sm, schluessel: str, **werte: Any) -> None:
    async with sm() as session, session.begin():
        await session.execute(
            update(ErpRueckmeldung)
            .where(ErpRueckmeldung.schluessel == schluessel)
            .values(naechster_versuch=func.now(), **werte)
        )


async def _zwei_buchungen(api: AsyncClient, idp: TestIdp, setup: dict[str, Any]) -> tuple[str, str]:
    await _starten(api, idp, setup["auftrag"])
    url = f"{AUFTRAEGE}/{setup['auftrag']['id']}/buchungen"
    a, b = str(uuid.uuid4()), str(uuid.uuid4())
    for schluessel in (a, b):
        ok(await api.post(url, json={"id": schluessel, "menge": "5"}, headers=_werker(idp)))
    return a, b


async def test_worker_retries_with_backoff_keeps_order_and_gives_up(
    api: AsyncClient, idp: TestIdp, setup: dict[str, Any], sessionmaker: Sm
) -> None:
    sm = sessionmaker
    a, b = await _zwei_buchungen(api, idp, setup)
    ziel = FakeZiel()
    ziel.stoerung.add(a)

    await _alles_zustellen(sm, ziel)
    erster, zweiter = await _outbox(sm, setup["auftrag"]["id"])
    assert (erster.status, erster.versuche, zweiter.status) == ("fehler", 1, "offen")
    assert erster.letzter_fehler == "ErpNichtErreichbar: keine Verbindung"
    assert erster.naechster_versuch > erster.angelegt_am, "Backoff verschiebt den Versuch"
    assert b not in ziel.versuche, "die spätere Buchung überholt nicht"

    # Bis zum Höchstwert wiederholen → aufgegeben, mit Domain-Event
    for _ in range(2):
        await _jetzt_faellig(sm, a)
        await _alles_zustellen(sm, ziel)
    erster, zweiter = await _outbox(sm, setup["auftrag"]["id"])
    assert (erster.status, erster.versuche, zweiter.status) == ("aufgegeben", 3, "offen")
    async with sm() as session:
        typen = list(
            await session.scalars(
                select(Event.typ).where(Event.job_order_id == uuid.UUID(setup["auftrag"]["id"]))
            )
        )
    assert "erp_rueckmeldung.aufgegeben" in typen

    # Aufgegebene bleiben liegen, bis sie manuell zurückgesetzt werden
    await _jetzt_faellig(sm, a)
    await _alles_zustellen(sm, ziel)
    assert ziel.versuche.count(a) == 3

    ziel.stoerung.clear()
    await _jetzt_faellig(sm, a, status="offen", versuche=0)
    await _alles_zustellen(sm, ziel)
    erster, zweiter = await _outbox(sm, setup["auftrag"]["id"])
    assert (erster.status, erster.erp_beleg, erster.letzter_fehler) == (
        "gesendet",
        f"B-{a[:8]}",
        None,
    )
    assert erster.gesendet_am is not None
    assert (zweiter.status, zweiter.versuche) == ("gesendet", 1)
    assert [s for s in ziel.versuche if s in (a, b)] == [a, a, a, a, b]


async def test_parallel_workers_send_each_entry_once(
    api: AsyncClient, idp: TestIdp, sessionmaker: Sm
) -> None:
    # Je Auftrag eine Buchung, damit beide Worker etwas zu tun haben.
    schluessel = []
    for _ in range(3):
        material = await _material_mit_rezeptur(api, idp)
        auftrag = await _freigegebener_auftrag(api, idp, material, await create_linie(api, idp))
        await _starten(api, idp, auftrag)
        s = str(uuid.uuid4())
        ok(
            await api.post(
                f"{AUFTRAEGE}/{auftrag['id']}/buchungen",
                json={"id": s, "menge": "1"},
                headers=_werker(idp),
            )
        )
        schluessel.append(s)
    ziel = FakeZiel(verzoegerung=0.1)

    await asyncio.gather(*(_alles_zustellen(sessionmaker, ziel) for _ in range(3)))

    assert sorted(s for s in ziel.versuche if s in schluessel) == sorted(schluessel)


async def test_api_lists_summarizes_and_resends(
    api: AsyncClient, idp: TestIdp, setup: dict[str, Any], sessionmaker: Sm
) -> None:
    a, b = await _zwei_buchungen(api, idp, setup)
    await _jetzt_faellig(sessionmaker, a, status="aufgegeben", versuche=10, letzter_fehler="503")
    url = "/api/v1/erp-rueckmeldungen"
    leser = _werker(idp)

    seite = ok(await api.get(url, params={"suche": setup["auftrag"]["erp_nr"]}, headers=leser))
    assert seite["total"] == 2
    zweiter, erster = seite["items"]
    assert (erster["schluessel"], erster["status"], erster["wartet"]) == (a, "aufgegeben", False)
    assert (zweiter["schluessel"], zweiter["status"], zweiter["wartet"]) == (b, "offen", True)
    assert erster["payload"]["menge"] == "5"
    gefiltert = ok(
        await api.get(
            url,
            params={"suche": setup["auftrag"]["erp_nr"], "status": "aufgegeben", "art": "menge"},
            headers=leser,
        )
    )
    assert [e["schluessel"] for e in gefiltert["items"]] == [a]

    zaehler = ok(await api.get(f"{url}/zusammenfassung", headers=leser))
    assert zaehler["aufgegeben"] >= 1
    assert set(zaehler) == {"ziel", "offen", "gesendet", "fehler", "aufgegeben", "unklar"}

    problem(await api.post(f"{url}/{erster['id']}/erneut-senden", headers=leser), 403)
    planer = as_role(idp, "planer")
    problem(await api.post(f"{url}/{zweiter['id']}/erneut-senden", headers=planer), 409)
    problem(await api.post(f"{url}/{uuid.uuid4()}/erneut-senden", headers=planer), 404)
    neu = ok(await api.post(f"{url}/{erster['id']}/erneut-senden", headers=planer))
    assert (neu["status"], neu["versuche"], neu["letzter_fehler"]) == ("offen", 0, "503")
