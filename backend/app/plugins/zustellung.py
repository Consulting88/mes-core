# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""``on_event``: liest die Event-Tabelle je Plugin mit eigenem Cursor (mindestens einmal).

Die Cursor-Zeile wird mit SKIP LOCKED gesperrt – laufen mehrere Backend-Instanzen, stellt
immer nur eine zu. Scheitert ein Event, bleibt der Cursor davor stehen und das Plugin
wartet mit Backoff; andere Plugins und der Core laufen weiter.
"""

import asyncio
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, literal, select
from sqlalchemy.dialects.postgresql import insert

from app.db.models import Event, PluginCursor
from app.domain.erp_rueckmeldung import fehlertext, naechster_versuch_in
from app.plugins.typen import EventDaten, Plugin
from app.services.common import Sessionmaker

logger = logging.getLogger(__name__)

EVENT_BATCH = 100


async def events_zustellen(
    sessionmaker: Sessionmaker, plugin: Plugin, *, batch: int = EVENT_BATCH
) -> int:
    """Ein Durchgang; liefert die Zahl der verarbeiteten Events (0 = nichts zu tun)."""
    async with sessionmaker.begin() as session:
        cursor = await session.get(PluginCursor, plugin.name, with_for_update={"skip_locked": True})
        if cursor is None:
            # Neu: ab dem aktuellen Stand. Gesperrt (andere Instanz): Konflikt, nichts zu tun.
            await session.execute(
                insert(PluginCursor)
                .from_select(
                    ["name", "nr"],
                    select(literal(plugin.name), func.coalesce(func.max(Event.nr), 0)),
                )
                .on_conflict_do_nothing()
            )
            return 0
        jetzt = datetime.now(UTC)
        if cursor.naechster_versuch > jetzt:
            return 0
        events = (
            await session.scalars(
                select(Event).where(Event.nr > cursor.nr).order_by(Event.nr).limit(batch)
            )
        ).all()
        verarbeitet = 0
        for e in events:
            if plugin.event_typen is None or e.typ in plugin.event_typen:
                try:
                    await plugin.on_event(EventDaten.aus(e))
                except Exception as exc:
                    cursor.versuche += 1
                    cursor.letzter_fehler = fehlertext(exc)
                    cursor.naechster_versuch = jetzt + naechster_versuch_in(cursor.versuche)
                    cursor.aktualisiert_am = jetzt
                    logger.warning(
                        "Plugin %s: on_event für Event %s fehlgeschlagen (Versuch %s): %s",
                        plugin.name,
                        e.nr,
                        cursor.versuche,
                        cursor.letzter_fehler,
                    )
                    return 0
            cursor.nr = e.nr
            cursor.versuche = 0
            cursor.letzter_fehler = None
            verarbeitet += 1
        if verarbeitet:
            cursor.aktualisiert_am = jetzt
        return verarbeitet


async def plugin_event_schleife(
    sessionmaker: Sessionmaker, plugin: Plugin, intervall_s: float
) -> None:
    while True:
        try:
            verarbeitet = await events_zustellen(sessionmaker, plugin)
        except Exception:
            logger.exception("Plugin %s: Event-Zustellung gestört", plugin.name)
            verarbeitet = 0
        if not verarbeitet:
            await asyncio.sleep(intervall_s)


@dataclass(frozen=True, slots=True)
class CursorStand:
    nr: int
    rueckstand: int
    versuche: int
    naechster_versuch: datetime
    letzter_fehler: str | None
    aktualisiert_am: datetime


async def cursor_stand(sessionmaker: Sessionmaker, namen: Sequence[str]) -> dict[str, CursorStand]:
    if not namen:
        return {}
    async with sessionmaker() as session:
        letzte = await session.scalar(select(func.coalesce(func.max(Event.nr), 0))) or 0
        cursors = await session.scalars(select(PluginCursor).where(PluginCursor.name.in_(namen)))
        return {
            c.name: CursorStand(
                nr=c.nr,
                rueckstand=max(letzte - c.nr, 0),
                versuche=c.versuche,
                naechster_versuch=c.naechster_versuch,
                letzter_fehler=c.letzter_fehler,
                aktualisiert_am=c.aktualisiert_am,
            )
            for c in cursors
        }
