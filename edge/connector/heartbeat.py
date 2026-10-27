# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Heartbeat: meldet den Online-Status des Edge-Konnektors per MQTT (retained, mit Last Will)."""

import asyncio
import json
import logging
from datetime import UTC, datetime
from typing import Literal

import aiomqtt

from connector.config import EdgeConfig, EdgeSettings

logger = logging.getLogger(__name__)

Status = Literal["online", "offline"]


def status_topic(config: EdgeConfig) -> str:
    return f"{config.uns_root}/edge/{config.edge_id}/status"


def build_payload(edge_id: str, status: Status, now: datetime) -> bytes:
    if now.tzinfo is None:
        raise ValueError("Zeitstempel muss zeitzonenbehaftet sein (UTC)")
    return json.dumps(
        {"edge_id": edge_id, "status": status, "ts": now.astimezone(UTC).isoformat()}
    ).encode()


async def run(config: EdgeConfig, settings: EdgeSettings) -> None:
    topic = status_topic(config)
    will = aiomqtt.Will(
        topic,
        payload=build_payload(config.edge_id, "offline", datetime.now(UTC)),
        qos=1,
        retain=True,
    )
    while True:
        try:
            async with aiomqtt.Client(
                hostname=settings.mqtt_host,
                port=settings.mqtt_port,
                identifier=f"mes-edge-{config.edge_id}",
                will=will,
            ) as client:
                logger.info("Mit MQTT verbunden (%s:%s)", settings.mqtt_host, settings.mqtt_port)
                while True:
                    payload = build_payload(config.edge_id, "online", datetime.now(UTC))
                    await client.publish(topic, payload, qos=1, retain=True)
                    settings.health_file.touch()
                    await asyncio.sleep(config.heartbeat_interval_s)
        except aiomqtt.MqttError as exc:
            logger.warning(
                "MQTT-Verbindung fehlgeschlagen (%s), neuer Versuch in %ss",
                exc,
                settings.reconnect_delay_s,
            )
            await asyncio.sleep(settings.reconnect_delay_s)
