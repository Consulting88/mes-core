# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Erfassung: fragt die Tags eines Treibers im konfigurierten Takt ab und legt geänderte Werte
in den Puffer. Treiberstörungen werden als ``bad`` gemeldet, die Verbindung mit Backoff neu
aufgebaut – ein gestörter Treiber hält die anderen nicht auf.
"""

import asyncio
import json
import logging
import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC
from typing import Protocol

from connector.config import TagConfig
from drivers.base import Driver, DriverError, TagReading, bad

logger = logging.getLogger(__name__)

MAX_BACKOFF_S = 60.0


class Senke(Protocol):
    def anhaengen(self, topic: str, payload: bytes) -> None: ...


def build_payload(tag: TagConfig, reading: TagReading) -> bytes:
    return json.dumps(
        {
            "wert": reading.value,
            "einheit": tag.unit,
            "qualitaet": reading.quality,
            "ts": reading.timestamp.astimezone(UTC).isoformat(),
        },
        ensure_ascii=False,
    ).encode()


@dataclass(slots=True)
class _Zuletzt:
    reading: TagReading
    gesendet: float


class Filter:
    """Totzone und Mindesttakt je Tag (``deadband``, ``max_interval_s``)."""

    def __init__(self) -> None:
        self._zuletzt: dict[str, _Zuletzt] = {}

    def senden(self, tag: TagConfig, reading: TagReading, jetzt: float) -> bool:
        vorher = self._zuletzt.get(tag.topic)
        if vorher is None or self._anders(tag, vorher.reading, reading):
            self._zuletzt[tag.topic] = _Zuletzt(reading, jetzt)
            return True
        if jetzt - vorher.gesendet >= tag.max_interval_s:
            vorher.gesendet = jetzt
            return True
        return False

    @staticmethod
    def _anders(tag: TagConfig, alt: TagReading, neu: TagReading) -> bool:
        if alt.quality != neu.quality or type(alt.value) is not type(neu.value):
            return True
        a, b = alt.value, neu.value
        if isinstance(a, int | float) and isinstance(b, int | float) and not isinstance(b, bool):
            grenze = tag.deadband or 0.0
            return math.fabs(b - a) > grenze if grenze else b != a
        return a != b


class Erfassung:
    def __init__(self, driver_id: str, driver: Driver, tags: list[TagConfig], senke: Senke) -> None:
        self.driver_id = driver_id
        self.driver = driver
        self.senke = senke
        self.filter = Filter()
        gruppen: dict[int, list[TagConfig]] = defaultdict(list)
        for tag in tags:
            gruppen[tag.interval_ms].append(tag)
        self.gruppen = dict(gruppen)
        self._verbunden = False
        self._lock = asyncio.Lock()

    async def run(self) -> None:
        async with asyncio.TaskGroup() as tg:
            for interval_ms, tags in self.gruppen.items():
                tg.create_task(self._takt(interval_ms / 1000, tags))

    async def _takt(self, intervall_s: float, tags: list[TagConfig]) -> None:
        loop = asyncio.get_running_loop()
        naechster = loop.time()
        backoff = 1.0
        while True:
            ok = await self.einmal(tags)
            if ok:
                backoff = 1.0
                naechster += intervall_s
                # Hinkt der Takt hinterher (langsames Gerät), nicht nachholen, sondern weiter.
                naechster = max(naechster, loop.time())
                await asyncio.sleep(naechster - loop.time())
            else:
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, MAX_BACKOFF_S)
                naechster = loop.time()

    async def einmal(self, tags: list[TagConfig]) -> bool:
        """Ein Abfragezyklus. ``False`` bei Treiberstörung (dann wurde ``bad`` gemeldet)."""
        jetzt = asyncio.get_running_loop().time()
        try:
            async with self._lock:
                if not self._verbunden:
                    await self.driver.connect()
                    self._verbunden = True
                    logger.info("Treiber %s verbunden", self.driver_id)
            readings = await self.driver.read([t.address for t in tags])
        except (DriverError, OSError, TimeoutError) as exc:
            if self._verbunden:
                logger.warning("Treiber %s gestört: %s", self.driver_id, exc)
            async with self._lock:
                self._verbunden = False
                await self.driver.close()
            readings = [bad(t.address) for t in tags]
            self._ablegen(tags, readings, jetzt)
            return False
        self._ablegen(tags, readings, jetzt)
        return True

    def _ablegen(self, tags: list[TagConfig], readings: list[TagReading], jetzt: float) -> None:
        for tag, reading in zip(tags, readings, strict=True):
            if self.filter.senden(tag, reading, jetzt):
                self.senke.anhaengen(tag.topic, build_payload(tag, reading))
