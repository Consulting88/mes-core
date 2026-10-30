# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Gemeinsame Schnittstelle aller Treiber."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal, Protocol

Quality = Literal["good", "uncertain", "bad"]
Value = float | int | bool | str | None


@dataclass(frozen=True, slots=True)
class TagReading:
    address: str
    value: Value
    quality: Quality
    timestamp: datetime
    """Immer UTC."""


class DriverError(Exception):
    """Verbindung oder Gerät gestört – der Konnektor meldet ``bad`` und verbindet neu."""


class AddressError(ValueError):
    """Adresse im Tag-Mapping ungültig – Konfigurationsfehler, schon beim Start gemeldet."""


class Driver(Protocol):
    def validate(self, address: str) -> None:
        """Prüft eine Adresse beim Start; wirft ``AddressError``."""
        ...

    async def connect(self) -> None: ...

    async def read(self, addresses: Sequence[str]) -> list[TagReading]: ...

    async def close(self) -> None: ...


def now_utc() -> datetime:
    return datetime.now(UTC)


def bad(address: str, timestamp: datetime | None = None) -> TagReading:
    return TagReading(address, None, "bad", timestamp or now_utc())
