# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Waagentreiber. Gemeinsam: Stillstand → ``good``, Bewegung → ``uncertain``, Fehler → ``bad``.

Der Wert kommt in der an der Waage eingestellten Einheit; ``unit`` im Tag-Mapping muss dazu
passen. Weicht die gemeldete Einheit ab, wird der Wert als ``bad`` verworfen statt still falsch
übernommen.
"""

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from typing import ClassVar

from pydantic import ConfigDict

from drivers.base import AddressError, Quality, TagReading, bad, now_utc
from drivers.serial import SerialLine, SerialParams


class ScaleParams(SerialParams):
    model_config = ConfigDict(extra="forbid")

    unit: str | None = None
    """Erwartete Einheit (z. B. ``kg``); leer = nicht prüfen."""


@dataclass(frozen=True, slots=True)
class Weight:
    value: float | None
    unit: str
    quality: Quality


class ScaleProtocol(ABC):
    """Basis für ein Waagenprotokoll: Befehle je Adresse und Antwort-Parser."""

    commands: ClassVar[dict[str, bytes]]

    @abstractmethod
    def parse(self, raw: bytes) -> Weight: ...


class ScaleDriver:
    def __init__(self, params: ScaleParams, protocol: ScaleProtocol) -> None:
        self.line = SerialLine(params)
        self.unit = params.unit
        self.protocol = protocol

    def validate(self, address: str) -> None:
        if address not in self.protocol.commands:
            raise AddressError(
                f"Waage: Adresse {address!r} unbekannt (erlaubt: {sorted(self.protocol.commands)})"
            )

    async def connect(self) -> None:
        await self.line.open()

    async def close(self) -> None:
        await self.line.close()

    async def read(self, addresses: Sequence[str]) -> list[TagReading]:
        readings = []
        for address in addresses:
            weight = self.protocol.parse(await self.line.request(self.protocol.commands[address]))
            if weight.value is None or (self.unit and weight.unit and weight.unit != self.unit):
                readings.append(bad(address))
            else:
                readings.append(TagReading(address, weight.value, weight.quality, now_utc()))
        return readings
