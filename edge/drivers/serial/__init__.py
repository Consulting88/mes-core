# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""RS-232 (pyserial-asyncio) – auch über Seriell-Ethernet-Wandler (``tcp://host:port``).

Generischer Treiber: Adresse = Befehl, der gesendet wird; aus der Antwort wird die erste Zahl
gelesen. Die Waagentreiber bauen auf ``SerialLine`` auf.
"""

import asyncio
import contextlib
import re
from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from drivers.base import AddressError, DriverError, TagReading, bad, now_utc

NUMBER = re.compile(rb"[-+]?\s*\d+(?:[.,]\d+)?")


class SerialParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    port: str = Field(min_length=1, description="/dev/ttyUSB0, COM3 oder tcp://host:port")
    baudrate: int = 9600
    bytesize: Literal[7, 8] = 8
    parity: Literal["N", "E", "O"] = "N"
    stopbits: Literal[1, 2] = 1
    timeout_s: float = Field(default=2.0, gt=0)
    terminator: str = "\r\n"


class SerialLine:
    """Eine Leitung, Anfrage/Antwort nacheinander (Geräte am RS-232 können nur eins zur Zeit)."""

    def __init__(self, params: SerialParams) -> None:
        self.params = params
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._lock = asyncio.Lock()

    async def open(self) -> None:
        p = self.params
        try:
            if p.port.startswith("tcp://"):
                host, _, port = p.port.removeprefix("tcp://").rpartition(":")
                self._reader, self._writer = await asyncio.wait_for(
                    asyncio.open_connection(host, int(port)), p.timeout_s
                )
            else:
                import serial_asyncio_fast

                self._reader, self._writer = await serial_asyncio_fast.open_serial_connection(
                    url=p.port,
                    baudrate=p.baudrate,
                    bytesize=p.bytesize,
                    parity=p.parity,
                    stopbits=p.stopbits,
                )
        except (OSError, TimeoutError, ValueError) as exc:
            raise DriverError(f"{p.port}: {exc}") from exc

    async def request(self, command: bytes) -> bytes:
        if self._reader is None or self._writer is None:
            raise DriverError(f"{self.params.port}: nicht verbunden")
        terminator = self.params.terminator.encode()
        async with self._lock:
            try:
                self._writer.write(command + terminator)
                await self._writer.drain()
                line = await asyncio.wait_for(
                    self._reader.readuntil(terminator[-1:]), self.params.timeout_s
                )
            except (OSError, TimeoutError, asyncio.IncompleteReadError) as exc:
                await self.close()
                raise DriverError(f"{self.params.port}: keine Antwort ({exc!r})") from exc
        return line.rstrip(b"\r\n")

    async def close(self) -> None:
        if self._writer is not None:
            self._writer.close()
            with contextlib.suppress(OSError):
                await self._writer.wait_closed()
        self._reader = self._writer = None


def parse_number(raw: bytes) -> float | None:
    match = NUMBER.search(raw)
    if not match:
        return None
    return float(match.group().replace(b" ", b"").replace(b",", b"."))


class SerialDriver:
    def __init__(self, params: SerialParams) -> None:
        self.line = SerialLine(params)

    def validate(self, address: str) -> None:
        if not address.isprintable():
            raise AddressError(f"Seriell: Befehl {address!r} enthält Steuerzeichen")

    async def connect(self) -> None:
        await self.line.open()

    async def close(self) -> None:
        await self.line.close()

    async def read(self, addresses: Sequence[str]) -> list[TagReading]:
        readings = []
        for address in addresses:
            raw = await self.line.request(address.encode("ascii"))
            value = parse_number(raw)
            readings.append(
                bad(address) if value is None else TagReading(address, value, "good", now_utc())
            )
        return readings
