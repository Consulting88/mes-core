# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Plugin-Hooks gegen die echte Datenbank."""

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.db.models import Material
from app.db.session import create_sessionmaker
from app.domain.enums import Role
from app.domain.permissions import Principal
from app.plugins.api import NachSchreibKontext, Plugin, PluginAbgelehnt, SchreibKontext
from app.plugins.registry import PluginRegistry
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
