# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""MQTT-Anbindung. Vorerst nur der Readiness-Check; die Bridge folgt in Schritt 7."""

from collections.abc import Awaitable, Callable

import aiomqtt

from app.config import Settings


def mqtt_probe(settings: Settings) -> Callable[[], Awaitable[None]]:
    async def probe() -> None:
        async with aiomqtt.Client(
            hostname=settings.mqtt_host,
            port=settings.mqtt_port,
            timeout=settings.mqtt_timeout_s,
        ):
            pass

    return probe
