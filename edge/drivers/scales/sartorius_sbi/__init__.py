# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sartorius SBI (Sartorius Balance Interface).

Adresse ``P`` sendet ``ESC P`` (Druckbefehl). Antwort mit 16 oder 22 Zeichen, z. B.
``+    123.45 g  `` oder mit Kennung ``N     +    123.45 g  ``. Ohne Einheit = Waage noch in
Bewegung. ``High``/``Low`` = Über-/Unterlast.
"""

import re
from typing import ClassVar

from drivers.scales import ScaleProtocol, Weight

_WERT = re.compile(rb"([-+])\s*(\d+(?:\.\d+)?)\s*([A-Za-z%]*)\s*$")


class SartoriusSbi(ScaleProtocol):
    commands: ClassVar[dict[str, bytes]] = {"P": b"\x1bP"}

    def parse(self, raw: bytes) -> Weight:
        match = _WERT.search(raw.rstrip())
        if not match:
            return Weight(None, "", "bad")
        sign, value, unit = match.groups()
        wert = float(value) * (-1 if sign == b"-" else 1)
        return Weight(wert, unit.decode("ascii"), "good" if unit else "uncertain")
