# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Outbox gegen ein simuliertes SAP: Ein unklarer Ausgang führt nie zu einer Doppelbuchung."""

import asyncio
import contextlib
import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, update

from app.db.models import ErpRueckmeldung, Event
from app.integrations.sap_odata import SapClient, SapODataZiel, SapVerbindung
from app.services import erp_rueckmeldung as service
from tests.auth_helpers import TestIdp
from tests.integration.api_helpers import create_material, ok, problem
from tests.integration.conftest import as_role
from tests.integration.test_api_ausfuehrung import AUFTRAEGE
from tests.integration.test_api_ausfuehrung import setup as setup
from tests.integration.test_api_chargen import (
    freigeben,
    gestarteter_auftrag,
    rezeptur,
    verbrauch,
    wareneingang,
)
from tests.integration.test_erp_rueckmeldung import (
    SYSTEM,
    Sm,
    _jetzt_faellig,
    _outbox,
    _zwei_buchungen,
)

URL = "/api/v1/erp-rueckmeldungen"


class SapAnlage:
    """Bucht Belege und findet sie über den Belegtext wieder.

    ``stoerungen``: je Buchung eine, danach läuft alles normal.
    """

    def __init__(self) -> None:
        self.belege: list[dict[str, Any]] = []
        self.unterwegs: list[dict[str, Any]] = []
        """Angekommen, aber noch nicht gebucht."""
        self.stoerungen: list[str] = []
        self.posts = 0
        self.post_da = asyncio.Event()
        self.weiter = asyncio.Event()
        client = SapClient(
            SapVerbindung(url="https://s4.test"), transport=httpx.MockTransport(self._antwort)
        )
        self.ziel = SapODataZiel(client)
        self.schliessen = client.aclose

    def nachholen(self) -> None:
        """SAP arbeitet die liegengebliebenen Anfragen doch noch ab."""
        for satz in self.unterwegs:
            self._buchen(satz)
        self.unterwegs.clear()

    def _buchen(self, satz: dict[str, Any]) -> dict[str, Any]:
        nr = f"{len(self.belege) + 1:010d}"
        self.belege.append(
            {
                **satz,
                "ConfirmationGroup": nr,
                "ConfirmationCount": "1",
                "MaterialDocument": nr,
                "to_MaterialDocumentItem": {"results": []},
            }
        )
        return self.belege[-1]

    async def _antwort(self, request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.headers.get("x-csrf-token") == "fetch":
            return httpx.Response(200, headers={"x-csrf-token": "tok"})
        if request.method == "GET":
            text = request.url.params["$filter"].rsplit(" eq '", 1)[1].rstrip("'")
            treffer = [
                b
                for b in self.belege
                if text in (b.get("ConfirmationText"), b.get("MaterialDocumentHeaderText"))
            ]
            return httpx.Response(200, json={"d": {"results": treffer}})
        stoerung = self.stoerungen.pop(0) if self.stoerungen else ""
        if stoerung == "keine Verbindung":
            raise httpx.ConnectError("keine Route", request=request)
        self.posts += 1
        satz = json.loads(request.content)
        if stoerung == "Zeitüberschreitung":
            self.unterwegs.append(satz)
            raise httpx.ReadTimeout("zu langsam", request=request)
        if stoerung == "504":
            self.unterwegs.append(satz)
            return httpx.Response(504, text="Gateway Timeout")
        if stoerung == "hängt":
            self.unterwegs.append(satz)
            self.post_da.set()
            await self.weiter.wait()
            self.unterwegs.remove(satz)
        return httpx.Response(201, json={"d": self._buchen(satz)})


@pytest.fixture
async def sap() -> AsyncIterator[SapAnlage]:
    anlage = SapAnlage()
    yield anlage
    await anlage.schliessen()


async def _durchgang(sm: Sm, sap: SapAnlage) -> int:
    return await service.zustellen(sm, sap.ziel, SYSTEM, max_versuche=10)


async def _eintraege(sm: Sm, setup: dict[str, Any]) -> tuple[ErpRueckmeldung, ErpRueckmeldung]:
    erster, zweiter = await _outbox(sm, setup["auftrag"]["id"])
    return erster, zweiter


async def _ereignisse(sm: Sm, setup: dict[str, Any]) -> list[Event]:
    async with sm() as session:
        return list(
            await session.scalars(
                select(Event)
                .where(
                    Event.job_order_id == uuid.UUID(setup["auftrag"]["id"]),
                    Event.typ.like("erp_rueckmeldung.%"),
                )
                .order_by(Event.zeitstempel)
            )
        )


@pytest.fixture
async def buchungen(
    api: AsyncClient, idp: TestIdp, setup: dict[str, Any], sessionmaker: Sm
) -> tuple[str, str]:
    """Zwei Buchungen eines Auftrags; Reste anderer Tests stören nicht."""
    async with sessionmaker() as session, session.begin():
        await session.execute(
            update(ErpRueckmeldung)
            .where(ErpRueckmeldung.status != "gesendet")
            .values(status="gesendet", buchung_begonnen_am=None)
        )
    return await _zwei_buchungen(api, idp, setup)


@pytest.mark.parametrize("stoerung", ["Zeitüberschreitung", "504"])
async def test_late_booking_after_lost_response_is_found_not_repeated(
    buchungen: tuple[str, str],
    setup: dict[str, Any],
    sessionmaker: Sm,
    sap: SapAnlage,
    stoerung: str,
) -> None:
    sm, (a, b) = sessionmaker, buchungen
    sap.stoerungen = [stoerung]

    await _durchgang(sm, sap)
    for _ in range(3):  # SAP hat noch nicht gebucht: suchen, aber nicht noch einmal buchen
        await _jetzt_faellig(sm, a)
        await _durchgang(sm, sap)
    erster, zweiter = await _eintraege(sm, setup)
    assert (sap.posts, sap.belege) == (1, [])
    assert (erster.status, erster.versuche, zweiter.status) == ("unklar", 1, "offen")
    assert erster.naechster_versuch > datetime.now(UTC), "die nächste Suche kommt später"
    [ereignis] = await _ereignisse(sm, setup)
    assert ereignis.typ == "erp_rueckmeldung.unklar"
    assert ("ReadTimeout" if stoerung != "504" else "HTTP 504") in ereignis.payload["fehler"]

    sap.nachholen()
    await _jetzt_faellig(sm, a)
    while await _durchgang(sm, sap):
        pass
    erster, zweiter = await _eintraege(sm, setup)
    assert [x["ConfirmationText"] for x in sap.belege] == [a, b], "je Buchung genau ein Beleg"
    assert (erster.status, erster.erp_beleg, erster.letzter_fehler) == (
        "gesendet",
        "0000000001/1",
        None,
    )
    assert (erster.buchung_begonnen_am, zweiter.status) == (None, "gesendet")


async def test_crash_between_booking_and_commit_is_recognized(
    buchungen: tuple[str, str], setup: dict[str, Any], sessionmaker: Sm, sap: SapAnlage
) -> None:
    sm, (a, _) = sessionmaker, buchungen
    sap.stoerungen = ["hängt"]
    worker = asyncio.create_task(_durchgang(sm, sap))
    await sap.post_da.wait()

    # Schon während der Anfrage für alle sichtbar, also vor dem Senden committet
    erster, _ = await _eintraege(sm, setup)
    assert erster.buchung_begonnen_am is not None
    assert (erster.status, erster.versuche) == ("offen", 1)

    worker.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await worker

    await _durchgang(sm, sap)  # Neustart: SAP hat noch nicht gebucht
    erster, _ = await _eintraege(sm, setup)
    assert (erster.status, sap.posts) == ("unklar", 1)

    sap.nachholen()
    await _jetzt_faellig(sm, a)
    await _durchgang(sm, sap)
    erster, _ = await _eintraege(sm, setup)
    assert (erster.status, erster.erp_beleg, len(sap.belege)) == ("gesendet", "0000000001/1", 1)


async def test_lost_database_after_booking_does_not_repeat_it(
    buchungen: tuple[str, str],
    setup: dict[str, Any],
    sessionmaker: Sm,
    sap: SapAnlage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def weg(*_: Any) -> None:
        raise ConnectionError("Datenbank weg")

    with monkeypatch.context() as m, pytest.raises(ConnectionError):
        m.setattr(service._Ergebnis, "gesendet", weg)
        await _durchgang(sessionmaker, sap)
    assert (sap.posts, len(sap.belege)) == (1, 1)

    await _durchgang(sessionmaker, sap)
    erster, _ = await _eintraege(sessionmaker, setup)
    assert (erster.status, erster.erp_beleg) == ("gesendet", "0000000001/1")
    assert len(sap.belege) == 1


async def test_failed_connection_is_retried_as_before(
    buchungen: tuple[str, str], setup: dict[str, Any], sessionmaker: Sm, sap: SapAnlage
) -> None:
    sm, (a, b) = sessionmaker, buchungen
    sap.stoerungen = ["keine Verbindung"]

    await _durchgang(sm, sap)
    erster, _ = await _eintraege(sm, setup)
    assert (erster.status, erster.versuche, erster.buchung_begonnen_am) == ("fehler", 1, None)

    await _jetzt_faellig(sm, a)
    while await _durchgang(sm, sap):
        pass
    erster, zweiter = await _eintraege(sm, setup)
    assert (erster.status, erster.versuche, zweiter.status) == ("gesendet", 2, "gesendet")
    assert [x["ConfirmationText"] for x in sap.belege] == [a, b]


async def test_second_worker_stays_away_while_booking(
    buchungen: tuple[str, str], setup: dict[str, Any], sessionmaker: Sm, sap: SapAnlage
) -> None:
    sm = sessionmaker
    sap.stoerungen = ["hängt"]
    worker = asyncio.create_task(_durchgang(sm, sap))
    await sap.post_da.wait()

    # Die Vormerkung ist committet, die Sperre hält trotzdem: weder buchen noch „unklar“ melden.
    assert await _durchgang(sm, sap) == 0
    erster, _ = await _eintraege(sm, setup)
    assert (erster.status, sap.posts) == ("offen", 1)

    sap.weiter.set()
    assert await worker == 1
    erster, _ = await _eintraege(sm, setup)
    assert (erster.status, sap.posts, len(sap.belege)) == ("gesendet", 1, 1)


async def test_parallel_workers_book_each_entry_once(
    buchungen: tuple[str, str], sessionmaker: Sm, sap: SapAnlage
) -> None:
    async def worker() -> None:
        for _ in range(10):
            await _durchgang(sessionmaker, sap)

    await asyncio.gather(worker(), worker())

    assert [x["ConfirmationText"] for x in sap.belege] == list(buchungen)


async def _unklar_nach_wartezeit(sm: Sm, sap: SapAnlage, schluessel: str) -> None:
    sap.stoerungen = ["Zeitüberschreitung"]
    await _durchgang(sm, sap)
    async with sm() as session, session.begin():
        await session.execute(
            update(ErpRueckmeldung)
            .where(ErpRueckmeldung.schluessel == schluessel)
            .values(buchung_begonnen_am=func.now() - timedelta(minutes=11))
        )


async def test_human_confirms_the_booking(
    api: AsyncClient,
    idp: TestIdp,
    buchungen: tuple[str, str],
    setup: dict[str, Any],
    sessionmaker: Sm,
    sap: SapAnlage,
) -> None:
    sm, (_, b) = sessionmaker, buchungen
    sap.stoerungen = ["Zeitüberschreitung"]
    await _durchgang(sm, sap)
    erster, zweiter = await _eintraege(sm, setup)
    planer = as_role(idp, "planer")
    url = f"{URL}/{erster.id}"

    problem(await api.post(f"{url}/erneut-senden", headers=planer), 409)
    werker = as_role(idp, "werker")
    problem(await api.post(f"{url}/gebucht", json={"beleg": "77/1"}, headers=werker), 403)
    problem(await api.post(f"{url}/nicht-gebucht", headers=werker), 403)
    problem(await api.post(f"{url}/gebucht", json={"beleg": "  "}, headers=planer), 422)
    problem(await api.post(f"{url}/gebucht", json={"beleg": "7\x007"}, headers=planer), 422)
    problem(await api.post(f"{URL}/{zweiter.id}/gebucht", json={"beleg": "1"}, headers=planer), 409)
    fertig = ok(await api.post(f"{url}/gebucht", json={"beleg": " 77/1 "}, headers=planer))
    assert (fertig["status"], fertig["erp_beleg"]) == ("gesendet", "77/1")
    assert (fertig["buchung_begonnen_am"], fertig["nachbuchen_ab"]) == (None, None)
    problem(await api.post(f"{url}/gebucht", json={"beleg": "78/1"}, headers=planer), 409)

    while await _durchgang(sm, sap):
        pass
    assert [x["ConfirmationText"] for x in sap.belege] == [b], "nur der Nachfolger wird gebucht"
    ereignis = (await _ereignisse(sm, setup))[-1]
    assert ereignis.typ == "erp_rueckmeldung.als_gebucht_gemeldet"
    assert (ereignis.payload["benutzer"], ereignis.payload["beleg"]) == ("test-planer", "77/1")


async def test_human_releases_for_another_booking(
    api: AsyncClient,
    idp: TestIdp,
    buchungen: tuple[str, str],
    setup: dict[str, Any],
    sessionmaker: Sm,
    sap: SapAnlage,
) -> None:
    sm, (a, b) = sessionmaker, buchungen
    sap.stoerungen = ["Zeitüberschreitung"]
    await _durchgang(sm, sap)
    erster, _ = await _eintraege(sm, setup)
    planer = as_role(idp, "planer")
    url = f"{URL}/{erster.id}/nicht-gebucht"

    # Zu früh: SAP könnte die Buchung noch ausführen.
    problem(await api.post(url, headers=planer), 409)
    [gezeigt] = ok(await api.get(URL, params={"status": "unklar"}, headers=planer))["items"]
    assert gezeigt["nachbuchen_ab"] > gezeigt["buchung_begonnen_am"]

    await _unklar_nach_wartezeit(sm, sap, a)
    neu = ok(await api.post(url, headers=planer))
    assert (neu["status"], neu["versuche"], neu["buchung_begonnen_am"]) == ("offen", 0, None)
    sap.stoerungen.clear()
    while await _durchgang(sm, sap):
        pass
    assert [x["ConfirmationText"] for x in sap.belege] == [a, b]
    assert [e.typ for e in await _ereignisse(sm, setup)] == [
        "erp_rueckmeldung.unklar",
        "erp_rueckmeldung.als_nicht_gebucht_gemeldet",
    ]


async def test_wrong_release_still_finds_the_late_booking(
    api: AsyncClient,
    idp: TestIdp,
    buchungen: tuple[str, str],
    setup: dict[str, Any],
    sessionmaker: Sm,
    sap: SapAnlage,
) -> None:
    await _unklar_nach_wartezeit(sessionmaker, sap, buchungen[0])
    erster, _ = await _eintraege(sessionmaker, setup)
    sap.nachholen()
    ok(await api.post(f"{URL}/{erster.id}/nicht-gebucht", headers=as_role(idp, "planer")))
    await _durchgang(sessionmaker, sap)
    erster, _ = await _eintraege(sessionmaker, setup)
    assert (erster.status, sap.posts, len(sap.belege)) == ("gesendet", 1, 1)


async def test_same_shortened_key_does_not_swallow_a_consumption(
    api: AsyncClient, idp: TestIdp, sessionmaker: Sm, sap: SapAnlage
) -> None:
    """Im Kopftext des Materialbelegs stehen nur 25 der 36 Zeichen des Schlüssels."""
    rohstoff = await create_material(api, idp, chargenpflichtig=True)
    erzeugnis = await create_material(api, idp, chargenpflichtig=True)
    await rezeptur(api, idp, erzeugnis, rohstoff)
    roh = await freigeben(api, idp, await wareneingang(api, idp, rohstoff, "100"))
    auftrag_id = (await gestarteter_auftrag(api, idp, erzeugnis, "50"))["auftrag"]["id"]
    anfang = str(uuid.uuid4())[:25]
    for ende in ("00000000001", "00000000002"):
        buchung = {**verbrauch(roh["id"], "3"), "id": anfang + ende}
        ok(
            await api.post(
                f"{AUFTRAEGE}/{auftrag_id}/verbrauch", json=buchung, headers=as_role(idp, "werker")
            )
        )
    while await _durchgang(sessionmaker, sap):
        pass

    erster, zweiter = await _outbox(sessionmaker, auftrag_id)
    assert (erster.status, zweiter.status) == ("gesendet", "unklar")
    assert zweiter.letzter_fehler is not None and erster.schluessel in zweiter.letzter_fehler

    # Auch von Hand gehört ein Beleg nur zu einer Rückmeldung.
    planer = as_role(idp, "planer")
    url = f"{URL}/{zweiter.id}/gebucht"
    body = problem(await api.post(url, json={"beleg": erster.erp_beleg}, headers=planer), 409)
    assert erster.schluessel in body["detail"]
    ok(await api.post(url, json={"beleg": f"{erster.erp_beleg}/2"}, headers=planer))


async def test_lost_response_with_same_shortened_key_stays_open_for_both(
    api: AsyncClient, idp: TestIdp, sessionmaker: Sm, sap: SapAnlage
) -> None:
    """Geht die Antwort zur ersten Buchung verloren, darf die zweite deren Beleg nicht erben."""
    rohstoff = await create_material(api, idp, chargenpflichtig=True)
    erzeugnis = await create_material(api, idp, chargenpflichtig=True)
    await rezeptur(api, idp, erzeugnis, rohstoff)
    roh = await freigeben(api, idp, await wareneingang(api, idp, rohstoff, "100"))
    anfang = str(uuid.uuid4())[:25]
    auftraege: list[str] = []
    sap.stoerungen = ["Zeitüberschreitung"]
    for ende in ("00000000001", "00000000002"):
        auftrag = await gestarteter_auftrag(api, idp, erzeugnis, "50")
        auftraege.append(auftrag["auftrag"]["id"])
        buchung = {**verbrauch(roh["id"], "3"), "id": anfang + ende}
        url = f"{AUFTRAEGE}/{auftraege[-1]}/verbrauch"
        ok(await api.post(url, json=buchung, headers=as_role(idp, "werker")))
        while await _durchgang(sessionmaker, sap):
            pass
        sap.nachholen()

    stand = [(await _outbox(sessionmaker, a))[0].status for a in auftraege]
    assert stand == ["unklar", "unklar"]
    assert len(sap.belege) == 1, "nichts blind nachgebucht"
