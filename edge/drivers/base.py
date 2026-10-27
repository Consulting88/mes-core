# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Gemeinsame Schnittstelle aller Treiber."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol

Quality = Literal["good", "uncertain", "bad"]


@dataclass(frozen=True, slots=True)
class TagReading:
    address: str
    value: float | int | bool | str | None
    quality: Quality
    timestamp: datetime
    """Immer UTC."""


class Driver(Protocol):
    async def connect(self) -> None: ...

    async def read(self, addresses: Sequence[str]) -> list[TagReading]: ...

    async def close(self) -> None: ...
