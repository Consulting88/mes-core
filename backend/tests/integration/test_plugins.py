# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Plugin-Hooks gegen die echte Datenbank."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.db.models import Event, Material, PluginCursor
from app.db.session import create_sessionmaker
from app.domain.enums import Role
from app.domain.permissions import Principal
from app.events.reihenfolge import EventLeser
from app.plugins.api import (
    EventDaten,
    NachSchreibKontext,
    Plugin,
    PluginAbgelehnt,
    SchreibKontext,
)
from app.plugins.registry import PluginRegistry
from app.plugins.zustellung import events_zustellen
from app.services import materialien
from tests.integration.conftest import unique

PLANER = Principal(
    subject="sub-plugin", username="plugin-test", name="", roles=frozenset({Role.PLANER})
)


class Beobachter(Plugin):
    name = "beobachter"

    def __init__(self) -> None:
        self.vorher: list[tuple[list[str], list[tuple[str, str]]]] = []
        self.nachher: list[NachSchreibKontext] = []

    async def before_write(self, ctx: SchreibKontext) -> None:
        aenderungen = await ctx.aenderungen()
        self.vorher.append(
            ([e.typ for e in ctx.events], [(a.tabelle, a.aktion) for a in aenderungen])
        )

    async def after_write(self, ctx: NachSchreibKontext) -> None:
        self.nachher.append(ctx)
        raise RuntimeError("after_write darf den Schreibvorgang nicht stören")


class Verbot(Plugin):
    name = "verbot"

    async def before_write(self, ctx: SchreibKontext) -> None:
        for e in ctx.events:
            if str(e.payload.get("nummer", "")).startswith("VERBOTEN"):
                raise PluginAbgelehnt("Nummernkreis gesperrt", feld="nummer")


def _sessionmaker(engine: AsyncEngine, *plugins: Plugin) -> async_sessionmaker[AsyncSession]:
    sm = create_sessionmaker(engine)
    PluginRegistry(plugins).binden(sm)
    return sm


async def _anlegen(sm: async_sessionmaker[AsyncSession], nummer: str) -> Material:
    return await materialien.create_material(
        sm, PLANER, nummer=nummer, bezeichnung="Test", einheit="kg", chargenpflichtig=False
    )


async def test_before_and_after_write_see_events_and_changes(app_engine: AsyncEngine) -> None:
    plugin = Beobachter()
    sm = _sessionmaker(app_engine, plugin)
    assert plugin.sessionmaker is sm

    material = await _anlegen(sm, unique("PLG"))

    assert plugin.vorher == [(["material.angelegt"], [("material", "INSERT")])]
    [nach] = plugin.nachher
    assert nach.principal == PLANER
    assert nach.events[0].nr is not None
    assert nach.events[0].payload["id"] == str(material.id)
    assert [a.neu and a.neu["nummer"] for a in nach.aenderungen] == [material.nummer]


async def test_rejection_rolls_back(app_engine: AsyncEngine) -> None:
    beobachter = Beobachter()
    sm = _sessionmaker(app_engine, Verbot(), beobachter)
    nummer = unique("VERBOTEN")

    with pytest.raises(PluginAbgelehnt) as info:
        await _anlegen(sm, nummer)

    assert info.value.plugin == "verbot"
    assert beobachter.vorher == [] and beobachter.nachher == []
    async with sm() as session:
        assert await session.scalar(select(Material).where(Material.nummer == nummer)) is None


class Sammler(Plugin):
    """Sammelt ``material.angelegt``-Events eines Präfixes; scheitert einmal an ``fehler``."""

    name = "sammler"
    event_typen = frozenset({"material.angelegt"})

    def __init__(self, praefix: str, fehler: str | None = None) -> None:
        self.praefix = praefix
        self.fehler = fehler
        self.nummern: list[str] = []

    async def on_event(self, event: EventDaten) -> None:
        nummer = str(event.payload.get("nummer"))
        if not nummer.startswith(self.praefix):
            return
        if nummer == self.fehler:
            self.fehler = None
            raise RuntimeError("Ziel nicht erreichbar")
        self.nummern.append(nummer)


async def _cursor(sm: async_sessionmaker[AsyncSession], name: str) -> PluginCursor:
    async with sm() as session:
        cursor = await session.get(PluginCursor, name)
        assert cursor is not None
        return cursor


async def _alles_zustellen(sm: async_sessionmaker[AsyncSession], plugin: Plugin) -> None:
    while await events_zustellen(sm, plugin, batch=5):
        pass


async def test_on_event_starts_at_current_end_and_keeps_order(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    praefix = unique("EVT")
    plugin = Sammler(praefix)
    plugin.name = unique("sammler").lower()  # type: ignore[misc]
    await _anlegen(sessionmaker, f"{praefix}-alt")

    assert await events_zustellen(sessionmaker, plugin) == 0  # legt den Cursor an
    for i in range(7):
        await _anlegen(sessionmaker, f"{praefix}-{i}")
    await _alles_zustellen(sessionmaker, plugin)

    assert plugin.nummern == [f"{praefix}-{i}" for i in range(7)]
    async with sessionmaker() as session:
        assert (await _cursor(sessionmaker, plugin.name)).nr == await session.scalar(
            select(func.max(Event.nr))
        )


async def test_on_event_failure_retries_with_backoff(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    praefix = unique("EVT")
    plugin = Sammler(praefix, fehler=f"{praefix}-1")
    plugin.name = unique("sammler").lower()  # type: ignore[misc]
    await events_zustellen(sessionmaker, plugin)
    for i in range(3):
        await _anlegen(sessionmaker, f"{praefix}-{i}")

    await _alles_zustellen(sessionmaker, plugin)

    assert plugin.nummern == [f"{praefix}-0"]
    cursor = await _cursor(sessionmaker, plugin.name)
    assert cursor.versuche == 1
    assert cursor.letzter_fehler == "RuntimeError: Ziel nicht erreichbar"
    assert cursor.naechster_versuch > datetime.now(UTC)

    async with sessionmaker.begin() as session:
        await session.execute(
            update(PluginCursor)
            .where(PluginCursor.name == plugin.name)
            .values(naechster_versuch=func.now())
        )
    await _alles_zustellen(sessionmaker, plugin)

    assert plugin.nummern == [f"{praefix}-{i}" for i in range(3)]
    cursor = await _cursor(sessionmaker, plugin.name)
    assert (cursor.versuche, cursor.letzter_fehler) == (0, None)


async def test_on_event_waits_for_an_open_transaction_instead_of_skipping_it(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    praefix = unique("EVT")
    plugin = Sammler(praefix)
    plugin.name = unique("sammler").lower()  # type: ignore[misc]
    await events_zustellen(sessionmaker, plugin)

    async with sessionmaker() as langsam:
        # Lange Transaktion (z. B. ein Rückruf): das Event hat schon seine Nummer.
        langsam.add(Event(typ="material.angelegt", payload={"nummer": f"{praefix}-langsam"}))
        await langsam.flush()
        await _anlegen(sessionmaker, f"{praefix}-schnell")
        await _alles_zustellen(sessionmaker, plugin)
        assert plugin.nummern == []
        await langsam.commit()
    await _alles_zustellen(sessionmaker, plugin)
    assert plugin.nummern == [f"{praefix}-langsam", f"{praefix}-schnell"]


async def test_on_event_passes_rolled_back_numbers_even_under_constant_load(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    praefix = unique("EVT")
    plugin = Sammler(praefix)
    plugin.name = unique("sammler").lower()  # type: ignore[misc]
    await events_zustellen(sessionmaker, plugin)
    leser = EventLeser()

    async with sessionmaker() as erste, sessionmaker() as zweite:
        erste.add(Event(typ="material.angelegt", payload={"nummer": f"{praefix}-verworfen"}))
        await erste.flush()
        await _anlegen(sessionmaker, f"{praefix}-bleibt")
        assert await events_zustellen(sessionmaker, plugin, leser=leser) == 0
        # Bevor die erste endet, läuft schon die nächste Transaktion: Sie hält nichts auf.
        await zweite.execute(text("SELECT pg_current_xact_id()"))
        await erste.rollback()
        assert await events_zustellen(sessionmaker, plugin, leser=leser) == 1
    assert plugin.nummern == [f"{praefix}-bleibt"]
