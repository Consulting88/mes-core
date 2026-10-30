# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""MQTT-Bridge, Event-Weiterleitung und Messwert-API gegen die echte Datenbank.

Der Broker wird hier nicht gebraucht: Die Bridge bekommt Nachrichten direkt, die
Weiterleitung einen Fake-Client. Den Weg über Mosquitto prüft der Compose-Smoke-Test.
"""

import json
from datetime import UTC, datetime, timedelta
from typing import Any

from httpx import AsyncClient, Response
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.events.mqtt import Bridge, event_topic, events_senden
from tests.auth_helpers import ISSUER, TestIdp
from tests.integration.api_helpers import create_linie, create_material, ok, problem
from tests.integration.conftest import as_role

JETZT = datetime(2026, 10, 30, 8, 0, tzinfo=UTC)


def liste(response: Response) -> list[dict[str, Any]]:
    assert response.status_code == 200, response.text
    body: list[dict[str, Any]] = response.json()
    return body


def payload(wert: Any, qualitaet: str = "good", ts: datetime = JETZT, **extra: Any) -> bytes:
    return json.dumps(
        {"wert": wert, "einheit": "kg", "qualitaet": qualitaet, "ts": ts.isoformat(), **extra}
    ).encode()


def bridge(sessionmaker: async_sessionmaker[AsyncSession], root: str) -> Bridge:
    settings = Settings(
        database_url=SecretStr("postgresql+asyncpg://unbenutzt@localhost/x"),
        oidc_issuer=ISSUER,
        mqtt_uns_root=root,
    )
    return Bridge(sessionmaker, settings)


async def test_bridge_stores_values_and_api_returns_them(
    api: AsyncClient, idp: TestIdp, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    linie = await create_linie(api, idp)
    pfad = linie["uns_pfad"]
    b = bridge(sessionmaker, pfad.split("/")[0])

    await b.verarbeiten(f"{pfad}/gewicht", payload(49.5, "uncertain"))
    await b.verarbeiten(f"{pfad}/gewicht", payload(50, ts=JETZT + timedelta(seconds=1)))
    await b.verarbeiten(f"{pfad}/laeuft", payload(True))
    await b.verarbeiten(f"{pfad}/status", payload("Störung 17"))
    await b.verarbeiten(f"{pfad}/temperatur", payload(None, "bad"))
    await b.verarbeiten(f"{pfad}/kaputt", b"kein json")
    await b.verarbeiten(f"{pfad}/gibtsnicht/x", payload(1))
    assert await b.schreiben() == 5
    assert (b.statistik.ungueltig, b.statistik.unbekannt) == (1, 1)

    # Doppelt zugestellt (QoS 1) und verspätet aus dem Edge-Puffer: kein Fehler, kein Rückschritt.
    await b.verarbeiten(f"{pfad}/gewicht", payload(50, ts=JETZT + timedelta(seconds=1)))
    await b.verarbeiten(f"{pfad}/gewicht", payload(10, ts=JETZT - timedelta(minutes=5)))
    await b.schreiben()

    leser = as_role(idp, "werker")
    werte = {
        w["tag"]: w
        for w in liste(await api.get(f"/api/v1/equipment/{linie['id']}/tags", headers=leser))
    }

    assert werte["gewicht"]["wert"] == 50.0
    assert werte["gewicht"]["qualitaet"] == "good"
    assert werte["gewicht"]["einheit"] == "kg"
    assert werte["laeuft"]["wert"] == 1.0
    assert werte["status"]["wert_text"] == "Störung 17"
    assert (werte["temperatur"]["wert"], werte["temperatur"]["qualitaet"]) == (None, "bad")

    verlauf = liste(
        await api.get(
            f"/api/v1/equipment/{linie['id']}/tags/gewicht/verlauf",
            params={
                "von": (JETZT - timedelta(minutes=10)).isoformat(),
                "bis": (JETZT + timedelta(minutes=10)).isoformat(),
                "punkte": 2,
            },
            headers=leser,
        )
    )
    assert len(verlauf) == 2
    assert (verlauf[0]["min"], verlauf[0]["max"]) == (10.0, 10.0)
    assert (verlauf[1]["min"], verlauf[1]["max"]) == (49.5, 50.0)


async def test_values_of_child_equipment_are_included(
    api: AsyncClient, idp: TestIdp, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    linie = await create_linie(api, idp)
    maschine = ok(
        await api.post(
            "/api/v1/equipment",
            json={
                "typ": "maschine",
                "kennung": "waage1",
                "bezeichnung": "Waage 1",
                "parent_id": linie["id"],
            },
            headers=as_role(idp, "planer"),
        ),
        201,
    )
    b = bridge(sessionmaker, linie["uns_pfad"].split("/")[0])
    await b.verarbeiten(f"{maschine['uns_pfad']}/gewicht", payload(12.5))
    await b.schreiben()
    leser = as_role(idp, "werker")

    mit = liste(await api.get(f"/api/v1/equipment/{linie['id']}/tags", headers=leser))
    ohne = liste(
        await api.get(
            f"/api/v1/equipment/{linie['id']}/tags", params={"unteranlagen": False}, headers=leser
        )
    )

    assert [(w["equipment_bezeichnung"], w["tag"]) for w in mit] == [("Waage 1", "gewicht")]
    assert ohne == []


async def test_edge_status_and_late_last_will(
    api: AsyncClient, idp: TestIdp, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    b = bridge(sessionmaker, "werk1")
    edge_id = f"edge-{JETZT.timestamp():.0f}"

    def hb(status: str, ts: datetime) -> bytes:
        return json.dumps(
            {"edge_id": edge_id, "status": status, "ts": ts.isoformat(), "puffer": 3}
        ).encode()

    await b.verarbeiten(f"werk1/edge/{edge_id}/status", hb("online", JETZT))
    await b.verarbeiten(f"werk1/edge/{edge_id}/status", hb("offline", JETZT - timedelta(hours=1)))

    edges = liste(await api.get("/api/v1/edge", headers=as_role(idp, "werker")))
    edge = next(e for e in edges if e["edge_id"] == edge_id)
    assert (edge["status"], edge["puffer"], edge["veraltet"]) == ("online", 3, False)


async def test_verlauf_rejects_invalid_range(api: AsyncClient, idp: TestIdp) -> None:
    linie = await create_linie(api, idp)
    url = f"/api/v1/equipment/{linie['id']}/tags/x/verlauf"
    leser = as_role(idp, "werker")

    problem(
        await api.get(
            url, params={"von": JETZT.isoformat(), "bis": JETZT.isoformat()}, headers=leser
        ),
        422,
    )
    problem(
        await api.get(
            url,
            params={"von": JETZT.isoformat(), "bis": (JETZT + timedelta(days=40)).isoformat()},
            headers=leser,
        ),
        422,
    )
    problem(await api.get("/api/v1/edge"), 401)


class FakeClient:
    def __init__(self) -> None:
        self.gesendet: list[tuple[str, dict[str, Any]]] = []

    async def publish(self, topic: str, payload: bytes, qos: int = 0) -> None:
        self.gesendet.append((topic, json.loads(payload)))


async def test_events_are_forwarded_once_in_order(
    api: AsyncClient, idp: TestIdp, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    client = FakeClient()
    while await events_senden(sessionmaker, client, "werk1"):  # type: ignore[arg-type]
        pass
    client.gesendet.clear()

    material = await create_material(api, idp)
    while await events_senden(sessionmaker, client, "werk1"):  # type: ignore[arg-type]
        pass
    erneut = await events_senden(sessionmaker, client, "werk1")  # type: ignore[arg-type]

    assert erneut == 0
    assert client.gesendet, "Event zum neuen Material fehlt"
    topic, event = client.gesendet[-1]
    assert topic == event_topic("werk1", event["typ"])
    assert topic.startswith("werk1/mes/events/")
    assert material["nummer"] in json.dumps(event["payload"])
    nummern = [e["nr"] for _, e in client.gesendet]
    assert nummern == sorted(nummern)


def test_event_topic_is_mqtt_safe() -> None:
    assert event_topic("werk1", "Auftrag.Gestartet") == "werk1/mes/events/auftrag.gestartet"
    assert event_topic("werk1", "a/b+#") == "werk1/mes/events/a_b__"
