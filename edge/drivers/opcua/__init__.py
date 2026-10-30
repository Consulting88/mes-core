# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""OPC UA (asyncua). Adresse = NodeId, z. B. ``ns=2;s=Mischer1.Temperatur``.

Alle Tags eines Abfragetakts werden in einem Read gelesen. Qualität und Zeitstempel kommen
vom Server (StatusCode, SourceTimestamp).
"""

import contextlib
import os
from collections.abc import Sequence
from datetime import UTC

from asyncua import ua
from asyncua.client.client import Client
from asyncua.ua.uaerrors import UaError
from pydantic import BaseModel, ConfigDict, Field

from drivers.base import AddressError, DriverError, Quality, TagReading, Value, bad, now_utc


class OpcUaParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    endpoint: str = Field(pattern=r"^opc\.tcp://")
    username: str | None = None
    password_env: str | None = None
    """Name der Umgebungsvariable mit dem Passwort – nie das Passwort selbst in config.yaml."""
    timeout_s: float = Field(default=4.0, gt=0)


def _quality(status: ua.StatusCode | None) -> Quality:
    if status is None or status.is_good():
        return "good"
    return "uncertain" if status.is_uncertain() else "bad"


def _value(raw: object) -> Value:
    if raw is None or isinstance(raw, bool | int | float | str):
        return raw
    return str(raw)


class OpcUaDriver:
    def __init__(self, params: OpcUaParams) -> None:
        self.params = params
        self.client: Client | None = None

    def validate(self, address: str) -> None:
        try:
            ua.NodeId.from_string(address)
        except ValueError as exc:
            raise AddressError(f"OPC UA: NodeId {address!r} ungültig") from exc

    async def connect(self) -> None:
        p = self.params
        client = Client(p.endpoint, timeout=p.timeout_s)
        if p.username:
            client.set_user(p.username)
            if p.password_env:
                client.set_password(os.environ.get(p.password_env, ""))
        try:
            await client.connect()
        except (OSError, TimeoutError, UaError) as exc:
            raise DriverError(f"OPC UA {p.endpoint}: {exc}") from exc
        self.client = client

    async def close(self) -> None:
        if self.client is not None:
            with contextlib.suppress(OSError, TimeoutError, UaError):
                await self.client.disconnect()
        self.client = None

    async def read(self, addresses: Sequence[str]) -> list[TagReading]:
        if self.client is None:
            raise DriverError("OPC UA: nicht verbunden")
        nodes = [self.client.get_node(a) for a in addresses]
        try:
            werte = await self.client.read_attributes(nodes)
        except (OSError, TimeoutError, UaError) as exc:
            raise DriverError(f"OPC UA {self.params.endpoint}: {exc}") from exc
        readings = []
        for address, dv in zip(addresses, werte, strict=True):
            quality = _quality(dv.StatusCode)
            if quality == "bad" or dv.Value is None:
                readings.append(bad(address))
                continue
            ts = dv.SourceTimestamp or dv.ServerTimestamp
            timestamp = ts.replace(tzinfo=UTC) if ts and ts.tzinfo is None else ts or now_utc()
            readings.append(TagReading(address, _value(dv.Value.Value), quality, timestamp))
        return readings
