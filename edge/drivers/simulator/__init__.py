# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Simulator: plausible Messwerte ohne Hardware – für Demo, Schulung und Tests.

Adresse: ``<art>?<param>=<wert>&…``, z. B.

* ``konstant?wert=42``
* ``sinus?min=60&max=80&periode_s=120``
* ``rampe?min=0&max=100&dauer_s=60`` (Sägezahn)
* ``zaehler?rate=1.5`` (monoton steigend, ganzzahlig; rate = Stück/s)
* ``waage?ziel=50&dauer_s=20&halten_s=10`` (füllt bis ``ziel``, bleibt stehen, entleert;
  beim Füllen ``uncertain`` wie eine unruhige Waage)
* ``wechsel?periode_s=30`` (bool, z. B. Maschine läuft)
"""

import math
import time
from collections.abc import Callable, Sequence
from urllib.parse import parse_qsl

from drivers.base import AddressError, TagReading, now_utc

ARTEN = {"konstant", "sinus", "rampe", "zaehler", "waage", "wechsel"}


def parse(address: str) -> tuple[str, dict[str, float]]:
    art, _, query = address.partition("?")
    if art not in ARTEN:
        raise AddressError(f"Simulator: unbekannte Art {art!r} (erlaubt: {sorted(ARTEN)})")
    try:
        params = {k: float(v) for k, v in parse_qsl(query, strict_parsing=bool(query))}
    except ValueError as exc:
        raise AddressError(f"Simulator: Parameter in {address!r} ungültig") from exc
    return art, params


class SimulatorDriver:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._start = clock()

    def validate(self, address: str) -> None:
        parse(address)

    async def connect(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def read(self, addresses: Sequence[str]) -> list[TagReading]:
        t = self._clock() - self._start
        return [self._wert(a, t) for a in addresses]

    @staticmethod
    def _wert(address: str, t: float) -> TagReading:
        art, p = parse(address)
        timestamp = now_utc()
        if art == "konstant":
            return TagReading(address, p.get("wert", 0.0), "good", timestamp)
        if art == "sinus":
            low, high = p.get("min", 0.0), p.get("max", 100.0)
            phase = 2 * math.pi * t / p.get("periode_s", 60.0)
            wert = low + (high - low) * (0.5 + 0.5 * math.sin(phase))
            return TagReading(address, round(wert, 3), "good", timestamp)
        if art == "rampe":
            low, high = p.get("min", 0.0), p.get("max", 100.0)
            anteil = (t % p.get("dauer_s", 60.0)) / p.get("dauer_s", 60.0)
            return TagReading(address, round(low + (high - low) * anteil, 3), "good", timestamp)
        if art == "zaehler":
            return TagReading(address, int(t * p.get("rate", 1.0)), "good", timestamp)
        if art == "wechsel":
            periode = p.get("periode_s", 30.0)
            return TagReading(address, (t % periode) < periode / 2, "good", timestamp)
        # waage: füllen → halten (stabil) → leer (stabil)
        ziel, dauer, halten = p.get("ziel", 50.0), p.get("dauer_s", 20.0), p.get("halten_s", 10.0)
        zyklus = t % (dauer + halten + halten)
        if zyklus < dauer:
            return TagReading(address, round(ziel * zyklus / dauer, 2), "uncertain", timestamp)
        if zyklus < dauer + halten:
            return TagReading(address, ziel, "good", timestamp)
        return TagReading(address, 0.0, "good", timestamp)
