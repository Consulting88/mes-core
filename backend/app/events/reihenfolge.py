# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Events lückenlos in der Reihenfolge ihrer Nummer lesen.

``event.nr`` wird beim Schreiben vergeben, sichtbar wird das Event erst mit dem Commit. Ein
Leser, der nur „größer als zuletzt“ abfragt, überspringt das Event einer noch laufenden
Transaktion für immer, sobald eine spätere vor ihr fertig ist. Deshalb endet das Lesen vor einer
fehlenden Nummer, bis feststeht, dass sie zurückgerollt wurde: Alle Transaktionen, die beim
Entdecken der Lücke liefen, sind dann beendet.
"""

from dataclasses import dataclass

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Event

_STAND = text("SELECT pg_snapshot_xmax(pg_current_snapshot())::text::bigint")
_LAUFEND = text(
    "SELECT EXISTS (SELECT FROM pg_snapshot_xip(pg_current_snapshot()) x "
    "WHERE x::text::bigint < :grenze AND x IS DISTINCT FROM pg_current_xact_id_if_assigned())"
)


@dataclass(frozen=True, slots=True)
class _Luecke:
    """Fehlende Nummern unter ``bis``; offen, solange Transaktionen unter ``grenze`` laufen."""

    ab: int
    bis: int
    grenze: int


class EventLeser:
    """Merkt sich die entdeckte Lücke. Nach einem Neustart beginnt das Warten neu."""

    def __init__(self) -> None:
        self._luecke: _Luecke | None = None

    async def naechste(self, session: AsyncSession, nach: int, limit: int) -> list[Event]:
        """Events nach Nummer ``nach``, höchstens bis zu einer noch offenen Lücke."""
        for _ in range(2):
            # Erst prüfen, dann lesen: Was inzwischen festgeschrieben ist, steht im Ergebnis.
            tot_bis = await self._tot_bis(session, nach)
            events = list(
                await session.scalars(
                    select(Event).where(Event.nr > nach).order_by(Event.nr).limit(limit)
                )
            )
            erwartet = nach + 1
            for i, e in enumerate(events):
                if e.nr != erwartet and e.nr > tot_bis:
                    if i:
                        return events[:i]
                    break
                erwartet = e.nr + 1
            else:
                return events
            if self._luecke is not None and self._luecke.ab == nach:
                return []
            grenze = (await session.execute(_STAND)).scalar_one()
            self._luecke = _Luecke(nach, events[-1].nr, grenze)
        return []

    async def _tot_bis(self, session: AsyncSession, nach: int) -> int:
        """Bis zu dieser Nummer kommt nichts mehr nach."""
        luecke = self._luecke
        if luecke is None or luecke.bis <= nach:
            self._luecke = None
            return nach
        laeuft = (await session.execute(_LAUFEND, {"grenze": luecke.grenze})).scalar_one()
        return nach if laeuft else luecke.bis
