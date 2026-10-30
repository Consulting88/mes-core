# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Modbus TCP (pymodbus).

Adresse: ``<bereich>:<register>[:<typ>][*<faktor>]``

* bereich: ``hr`` (Holding Register), ``ir`` (Input Register), ``coil``, ``di`` (Discrete Input)
* typ (nur Register): int16, uint16 (Standard), int32, uint32, float32, float64
* faktor: Skalierung, z. B. ``ir:5:int16*0.1`` für Zehntelgrad

Beispiel: ``hr:100:float32``. Die Wortreihenfolge für 32/64 Bit steht in ``params.word_order``.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from pymodbus.client import AsyncModbusTcpClient
from pymodbus.exceptions import ModbusException

from drivers.base import AddressError, DriverError, TagReading, Value, bad, now_utc

_ADRESSE = re.compile(
    r"^(?P<bereich>hr|ir|coil|di):(?P<register>\d+)"
    r"(?::(?P<typ>u?int16|u?int32|float32|float64))?(?:\*(?P<faktor>[-+]?\d+(?:\.\d+)?))?$"
)
_REGISTER = {"int16": 1, "uint16": 1, "int32": 2, "uint32": 2, "float32": 2, "float64": 4}


class ModbusParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    host: str = Field(min_length=1)
    port: int = 502
    device_id: int = Field(default=1, ge=0, le=247)
    timeout_s: float = Field(default=2.0, gt=0)
    word_order: Literal["big", "little"] = "big"


@dataclass(frozen=True, slots=True)
class ModbusAddress:
    bereich: str
    register: int
    typ: str
    faktor: float | None


def parse(address: str) -> ModbusAddress:
    match = _ADRESSE.match(address)
    if not match:
        raise AddressError(f"Modbus: Adresse {address!r} ungültig (z. B. hr:100:float32)")
    bereich = match["bereich"]
    if bereich in ("coil", "di") and (match["typ"] or match["faktor"]):
        raise AddressError(f"Modbus: {bereich} liefert bool – Typ/Faktor nicht möglich")
    faktor = float(match["faktor"]) if match["faktor"] else None
    return ModbusAddress(bereich, int(match["register"]), match["typ"] or "uint16", faktor)


class ModbusDriver:
    def __init__(self, params: ModbusParams) -> None:
        self.params = params
        self.client = AsyncModbusTcpClient(
            params.host, port=params.port, timeout=params.timeout_s, retries=0
        )

    def validate(self, address: str) -> None:
        parse(address)

    async def connect(self) -> None:
        if not await self.client.connect():
            raise DriverError(f"Modbus {self.params.host}:{self.params.port} nicht erreichbar")

    async def close(self) -> None:
        self.client.close()

    async def read(self, addresses: Sequence[str]) -> list[TagReading]:
        return [await self._read(a) for a in addresses]

    async def _read(self, address: str) -> TagReading:
        a = parse(address)
        device = self.params.device_id
        try:
            if a.bereich in ("coil", "di"):
                lesen = (
                    self.client.read_coils
                    if a.bereich == "coil"
                    else self.client.read_discrete_inputs
                )
                antwort = await lesen(a.register, count=1, device_id=device)
                if antwort.isError():
                    return bad(address)
                return TagReading(address, bool(antwort.bits[0]), "good", now_utc())
            lesen_r = (
                self.client.read_holding_registers
                if a.bereich == "hr"
                else self.client.read_input_registers
            )
            antwort = await lesen_r(a.register, count=_REGISTER[a.typ], device_id=device)
        except ModbusException as exc:
            raise DriverError(f"Modbus {self.params.host}: {exc}") from exc
        if antwort.isError():
            # Ausnahmeantwort (z. B. Register fehlt): Tag schlecht, Verbindung ok.
            return bad(address)
        datatype = getattr(self.client.DATATYPE, a.typ.upper())
        raw = self.client.convert_from_registers(
            antwort.registers, datatype, word_order=self.params.word_order
        )
        assert isinstance(raw, int | float)  # noqa: S101 – Zahlentypen liefern genau einen Wert
        value: Value = raw * a.faktor if a.faktor is not None else raw
        return TagReading(address, value, "good", now_utc())
