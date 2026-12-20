# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""MQTT-Verbindung: Online-Status (retained, mit Last Will) und Senden aus dem Puffer."""

import asyncio
import json
import logging
import ssl
from datetime import UTC, datetime
from typing import Literal

import aiomqtt

from connector.config import EdgeConfig, EdgeSettings
from connector.puffer import Puffer

logger = logging.getLogger(__name__)

Status = Literal["online", "offline"]
BATCH = 200


def status_topic(config: EdgeConfig) -> str:
    return f"{config.uns_root}/edge/{config.edge_id}/status"


def build_payload(edge_id: str, status: Status, now: datetime, puffer: int | None = None) -> bytes:
    if now.tzinfo is None:
        raise ValueError("Zeitstempel muss zeitzonenbehaftet sein (UTC)")
    payload: dict[str, object] = {
        "edge_id": edge_id,
        "status": status,
        "ts": now.astimezone(UTC).isoformat(),
    }
    if puffer is not None:
        payload["puffer"] = puffer
    return json.dumps(payload).encode()


async def _heartbeat(
    client: aiomqtt.Client, config: EdgeConfig, settings: EdgeSettings, puffer: Puffer
) -> None:
    topic = status_topic(config)
    while True:
        payload = build_payload(config.edge_id, "online", datetime.now(UTC), puffer.anzahl())
        await client.publish(topic, payload, qos=1, retain=True)
        settings.health_file.touch()
        await asyncio.sleep(config.heartbeat_interval_s)


async def senden(client: aiomqtt.Client, puffer: Puffer) -> None:
    """Leert den Puffer in Reihenfolge; gelöscht wird erst nach dem Ack (QoS 1)."""
    while True:
        await puffer.neu.wait()
        eintraege = puffer.naechste(BATCH)
        if not eintraege:
            puffer.neu.clear()
            continue
        for eintrag in eintraege:
            await client.publish(eintrag.topic, eintrag.payload, qos=1)
        puffer.bestaetigt(eintraege[-1].id)


async def run(config: EdgeConfig, settings: EdgeSettings, puffer: Puffer) -> None:
    will = aiomqtt.Will(
        status_topic(config),
        payload=build_payload(config.edge_id, "offline", datetime.now(UTC)),
        qos=1,
        retain=True,
    )
    password = settings.mqtt_password.get_secret_value() if settings.mqtt_password else None
    # Vor der Schleife: eine fehlende CA-Datei ist ein Konfigurationsfehler, kein Abbruch.
    tls = ssl.create_default_context(cafile=settings.mqtt_ca_file) if settings.mqtt_tls else None
    while True:
        try:
            async with aiomqtt.Client(
                hostname=settings.mqtt_host,
                port=settings.mqtt_port,
                username=settings.mqtt_username,
                password=password,
                identifier=f"mes-edge-{config.edge_id}",
                will=will,
                tls_context=tls,
            ) as client:
                logger.info(
                    "Mit MQTT verbunden (%s:%s), %d Werte im Puffer",
                    settings.mqtt_host,
                    settings.mqtt_port,
                    puffer.anzahl(),
                )
                async with asyncio.TaskGroup() as tg:
                    tg.create_task(_heartbeat(client, config, settings, puffer))
                    tg.create_task(senden(client, puffer))
        except* aiomqtt.MqttError as group:
            logger.warning(
                "MQTT-Verbindung unterbrochen (%s), neuer Versuch in %ss",
                group.exceptions[0],
                settings.reconnect_delay_s,
            )
            await asyncio.sleep(settings.reconnect_delay_s)
