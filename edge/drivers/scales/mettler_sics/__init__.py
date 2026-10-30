# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Mettler Toledo MT-SICS (Level 0).

Adressen: ``SI`` (sofort, auch in Bewegung) und ``S`` (wartet auf Stillstand).
Antwort: ``S S      100.00 kg`` (stabil), ``S D      99.80 kg`` (dynamisch),
``S I`` (beschäftigt), ``S +`` / ``S -`` (Über-/Unterlast), ``ES``/``ET``/``EL`` (Fehler).
"""

import re
from typing import ClassVar

from drivers.scales import ScaleProtocol, Weight

_ANTWORT = re.compile(rb"^S\s+([SD])\s+([-+]?\d+(?:\.\d+)?)\s*(\S*)\s*$")


class MettlerSics(ScaleProtocol):
    commands: ClassVar[dict[str, bytes]] = {"SI": b"SI", "S": b"S"}

    def parse(self, raw: bytes) -> Weight:
        match = _ANTWORT.match(raw.strip())
        if not match:
            return Weight(None, "", "bad")
        status, value, unit = match.groups()
        return Weight(float(value), unit.decode("ascii"), "good" if status == b"S" else "uncertain")
