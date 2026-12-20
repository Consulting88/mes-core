# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""MQTT-Anbindung: Readiness-Check, Bridge für Messwerte und Weiterleitung der Domain-Events.

Messwerte: ``<uns_pfad>/<tag>`` mit ``{wert, einheit, qualitaet, ts}`` (vom Edge-Konnektor).
Edge-Status: ``<root>/edge/<edge_id>/status``. Events: ``<root>/mes/events/<typ>``.
"""

import asyncio
import contextlib
import json
import logging
import re
import ssl
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

import aiomqtt
from pydantic import AwareDatetime, BaseModel, ConfigDict, ValidationError
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert

from app.config import Settings
from app.db.models import EdgeStatus, Equipment, Event, MqttCursor, TagAktuell, TagValue
from app.events.reihenfolge import EventLeser
from app.services.common import Sessionmaker

logger = logging.getLogger(__name__)

EQUIPMENT_NEU_LADEN_S = 30.0
EVENT_BATCH = 200
_TOPIC_SEGMENT = re.compile(r"[^a-z0-9_.-]")


def _client(settings: Settings, identifier: str | None = None) -> aiomqtt.Client:
    return aiomqtt.Client(
        hostname=settings.mqtt_host,
        port=settings.mqtt_port,
        username=settings.mqtt_username,
        password=settings.mqtt_password.get_secret_value() if settings.mqtt_password else None,
        identifier=identifier,
        timeout=settings.mqtt_timeout_s,
        tls_context=(
            ssl.create_default_context(cafile=settings.mqtt_ca_datei) if settings.mqtt_tls else None
        ),
    )


def mqtt_probe(settings: Settings) -> Callable[[], Awaitable[None]]:
    async def probe() -> None:
        async with _client(settings):
            pass

    return probe


# --- Nachrichten


class Messwert(BaseModel):
    model_config = ConfigDict(extra="ignore")

    wert: float | int | bool | str | None
    einheit: str | None = None
    qualitaet: Literal["good", "uncertain", "bad"]
    ts: AwareDatetime


class Heartbeat(BaseModel):
    model_config = ConfigDict(extra="ignore")

    edge_id: str
    status: Literal["online", "offline"]
    ts: AwareDatetime
    puffer: int | None = None


@dataclass(frozen=True, slots=True)
class Zeile:
    equipment_id: uuid.UUID
    tag: str
    einheit: str | None
    zeit: datetime
    wert: float | None
    wert_text: str | None
    qualitaet: str


def zeile(equipment_id: uuid.UUID, tag: str, m: Messwert) -> Zeile:
    wert: float | None = None
    wert_text: str | None = None
    if isinstance(m.wert, bool):
        wert = 1.0 if m.wert else 0.0
    elif isinstance(m.wert, int | float):
        wert = float(m.wert)
    elif isinstance(m.wert, str):
        wert_text = m.wert
    qualitaet = m.qualitaet if (wert is not None or wert_text is not None) else "bad"
    return Zeile(equipment_id, tag, m.einheit, m.ts, wert, wert_text, qualitaet)


@dataclass
class Statistik:
    geschrieben: int = 0
    unbekannt: int = 0
    ungueltig: int = 0
    gemeldet: set[str] = field(default_factory=set)

    def einmal(self, schluessel: str, nachricht: str, *args: object) -> None:
        """Pro Topic nur einmal loggen – ein falsch konfigurierter Edge flutet sonst das Log."""
        if schluessel not in self.gemeldet and len(self.gemeldet) < 1000:
            self.gemeldet.add(schluessel)
            logger.warning(nachricht, *args)


class Bridge:
    """Empfängt Messwerte und Heartbeats und schreibt sie gebündelt in die Datenbank."""

    def __init__(self, sessionmaker: Sessionmaker, settings: Settings) -> None:
        self.sm = sessionmaker
        self.settings = settings
        self.root = settings.mqtt_uns_root
        self.statistik = Statistik()
        self._equipment: dict[str, uuid.UUID] = {}
        self._geladen = -EQUIPMENT_NEU_LADEN_S
        self._puffer: list[Zeile] = []

    async def equipment_laden(self) -> None:
        async with self.sm() as session:
            rows = await session.execute(select(Equipment.uns_pfad, Equipment.id))
            self._equipment = {pfad: id_ for pfad, id_ in rows}
        self._geladen = asyncio.get_running_loop().time()

    async def _equipment_id(self, pfad: str) -> uuid.UUID | None:
        if pfad not in self._equipment:
            jetzt = asyncio.get_running_loop().time()
            if jetzt - self._geladen >= EQUIPMENT_NEU_LADEN_S:
                await self.equipment_laden()
        return self._equipment.get(pfad)

    async def verarbeiten(self, topic: str, payload: bytes) -> None:
        teile = topic.split("/")
        if teile[0] != self.root or len(teile) < 3 or teile[1] == "mes":
            return
        if teile[1] == "edge" and len(teile) == 4 and teile[3] == "status":
            await self._heartbeat(topic, payload)
            return
        pfad, tag = "/".join(teile[:-1]), teile[-1]
        try:
            messwert = Messwert.model_validate_json(payload)
        except ValidationError as exc:
            self.statistik.ungueltig += 1
            self.statistik.einmal(topic, "Ungültiger Messwert auf %s: %s", topic, exc.errors()[:1])
            return
        equipment_id = await self._equipment_id(pfad)
        if equipment_id is None:
            self.statistik.unbekannt += 1
            self.statistik.einmal(
                pfad, "Unbekannte Anlage %s (Topic %s) – in den Stammdaten anlegen", pfad, topic
            )
            return
        self._puffer.append(zeile(equipment_id, tag, messwert))

    async def _heartbeat(self, topic: str, payload: bytes) -> None:
        try:
            hb = Heartbeat.model_validate_json(payload)
        except ValidationError:
            self.statistik.einmal(topic, "Ungültiger Edge-Status auf %s", topic)
            return
        werte = {"status": hb.status, "zeit": hb.ts, "puffer": hb.puffer}
        stmt = insert(EdgeStatus).values(edge_id=hb.edge_id, **werte)
        stmt = stmt.on_conflict_do_update(
            index_elements=[EdgeStatus.edge_id],
            set_={**werte, "empfangen_am": text("now()")},
            # Ein verspätet zugestellter Last Will überschreibt keinen neueren Status.
            where=EdgeStatus.zeit <= stmt.excluded.zeit,
        )
        async with self.sm.begin() as session:
            await session.execute(stmt)

    async def schreiben(self) -> int:
        """Schreibt den Puffer: Zeitreihe (Duplikate ignoriert) und letzter Wert je Tag."""
        zeilen, self._puffer = self._puffer, []
        if not zeilen:
            return 0
        werte = [
            {
                "equipment_id": z.equipment_id,
                "tag": z.tag,
                "zeit": z.zeit,
                "wert": z.wert,
                "wert_text": z.wert_text,
                "qualitaet": z.qualitaet,
            }
            for z in zeilen
        ]
        letzte: dict[tuple[uuid.UUID, str], Zeile] = {}
        for z in zeilen:
            alt = letzte.get((z.equipment_id, z.tag))
            if alt is None or z.zeit >= alt.zeit:
                letzte[(z.equipment_id, z.tag)] = z
        aktuell = insert(TagAktuell).values(
            [
                {
                    "equipment_id": z.equipment_id,
                    "tag": z.tag,
                    "einheit": z.einheit,
                    "zeit": z.zeit,
                    "wert": z.wert,
                    "wert_text": z.wert_text,
                    "qualitaet": z.qualitaet,
                }
                for z in letzte.values()
            ]
        )
        aktuell = aktuell.on_conflict_do_update(
            index_elements=[TagAktuell.equipment_id, TagAktuell.tag],
            set_={
                c: aktuell.excluded[c]
                for c in ("einheit", "zeit", "wert", "wert_text", "qualitaet")
            },
            # Nachgelieferte Werte aus dem Edge-Puffer überschreiben keinen neueren.
            where=TagAktuell.zeit <= aktuell.excluded.zeit,
        )
        async with self.sm.begin() as session:
            await session.execute(insert(TagValue).values(werte).on_conflict_do_nothing())
            await session.execute(aktuell)
        self.statistik.geschrieben += len(zeilen)
        return len(zeilen)

    async def run(self) -> None:
        while True:
            try:
                await self.equipment_laden()
                async with _client(self.settings, "mes-backend-bridge") as client:
                    await client.subscribe(f"{self.root}/#", qos=1)
                    logger.info("MQTT-Bridge verbunden, abonniert: %s/#", self.root)
                    schreiber = asyncio.create_task(self._schreib_schleife())
                    try:
                        async for message in client.messages:
                            payload = message.payload
                            if isinstance(payload, bytes | bytearray):
                                await self.verarbeiten(message.topic.value, bytes(payload))
                            if len(self._puffer) >= self.settings.mqtt_batch_max:
                                await self.schreiben()
                    finally:
                        schreiber.cancel()
                        with contextlib.suppress(asyncio.CancelledError):
                            await schreiber
                        await self.schreiben()
            except aiomqtt.MqttError as exc:
                logger.warning("MQTT-Bridge getrennt (%s), neuer Versuch in 5 s", exc)
                await asyncio.sleep(5)
            except Exception:
                logger.exception("MQTT-Bridge gestört, neuer Versuch in 5 s")
                await asyncio.sleep(5)

    async def _schreib_schleife(self) -> None:
        while True:
            await asyncio.sleep(self.settings.mqtt_batch_s)
            try:
                await self.schreiben()
            except Exception:
                # Datenbank kurz weg: diese Werte gehen verloren, die Bridge läuft weiter.
                logger.exception("Messwerte konnten nicht geschrieben werden")


# --- Domain-Events nach MQTT


def event_topic(root: str, typ: str) -> str:
    return f"{root}/mes/events/{_TOPIC_SEGMENT.sub('_', typ.lower())}"


def event_payload(e: Event) -> bytes:
    data: dict[str, Any] = {
        "id": str(e.id),
        "nr": e.nr,
        "zeitstempel": e.zeitstempel.isoformat(),
        "typ": e.typ,
        "equipment_id": str(e.equipment_id) if e.equipment_id else None,
        "job_order_id": str(e.job_order_id) if e.job_order_id else None,
        "payload": e.payload,
    }
    return json.dumps(data, ensure_ascii=False, default=str).encode()


async def events_senden(
    sessionmaker: Sessionmaker,
    client: aiomqtt.Client,
    root: str,
    leser: EventLeser | None = None,
) -> int:
    """Sendet neue Events (at least once). Die Cursor-Zeile wird gesperrt: Laufen mehrere
    Backend-Instanzen, sendet immer nur eine."""
    async with sessionmaker.begin() as session:
        cursor = await session.get(MqttCursor, "events", with_for_update={"skip_locked": True})
        if cursor is None:
            return 0
        events = await (leser or EventLeser()).naechste(session, cursor.nr, EVENT_BATCH)
        for e in events:
            await client.publish(event_topic(root, e.typ), event_payload(e), qos=1)
        if events:
            cursor.nr = events[-1].nr
        return len(events)


async def event_schleife(sessionmaker: Sessionmaker, settings: Settings) -> None:
    leser = EventLeser()
    while True:
        try:
            async with _client(settings, "mes-backend-events") as client:
                while True:
                    if not await events_senden(sessionmaker, client, settings.mqtt_uns_root, leser):
                        await asyncio.sleep(1.0)
        except aiomqtt.MqttError as exc:
            logger.warning("Event-Weiterleitung getrennt (%s), neuer Versuch in 5 s", exc)
            await asyncio.sleep(5)
        except Exception:
            logger.exception("Event-Weiterleitung gestört, neuer Versuch in 5 s")
            await asyncio.sleep(5)
