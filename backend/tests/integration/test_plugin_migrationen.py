# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import uuid
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import NullPool, text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.domain.enums import Role
from app.plugins import migrationen
from app.plugins.api import Plugin, PluginAbgelehnt, Principal, SchreibKontext
from app.plugins.registry import PluginRegistry
from app.services import materialien
from tests.integration.conftest import (
    APP_ROLE,
    alembic_config,
    create_test_database,
    drop_test_database,
)

# Neueste Core-Migration (Dateien heißen 0001_…, 0002_…).
CORE_KOPF = max(
    p.name[:4] for p in (Path(__file__).parents[2] / "migrations" / "versions").glob("0*.py")
)


class NotizPlugin(Plugin):
    name = "test-notiz"
    migrationen = str(Path(__file__).parent / "testplugin_migrationen")


class OhneMigrationen(Plugin):
    name = "ohne"


async def _sql(url: str, *befehle: str) -> list[object]:
    engine = create_async_engine(url, poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            ergebnisse = []
            for befehl in befehle:
                ergebnis = await conn.execute(text(befehl))
                ergebnisse.append(ergebnis.scalar() if ergebnis.returns_rows else None)
        return ergebnisse
    finally:
        await engine.dispose()


def test_plugin_brings_its_own_migration_chain() -> None:
    # Eigene Datenbank: test_models_match_migrations soll keine Plugin-Tabellen sehen.
    db = create_test_database()
    try:
        command.upgrade(alembic_config(db), "head")
        plugins = [OhneMigrationen(), NotizPlugin()]

        erledigt = migrationen.upgrade(plugins, database_url=db.owner_url, app_role=APP_ROLE)
        assert erledigt == ["test-notiz"]
        assert migrationen.upgrade(plugins, database_url=db.owner_url, app_role=APP_ROLE) == [
            "test-notiz"
        ], "idempotent"

        core, plugin = asyncio.run(
            _sql(
                db.owner_url,
                "SELECT version_num FROM alembic_version",
                "SELECT version_num FROM alembic_version_test_notiz",
            )
        )
        assert core == CORE_KOPF and plugin == "notiz_0001", "Ketten getrennt"

        # Die Anwendung darf einfügen (Änderungslog greift), aber nichts löschen.
        notiz = uuid.uuid4()
        (log,) = asyncio.run(
            _sql(
                db.app_url,
                "SELECT set_config('mes.benutzer', 'plugin-test', true)",
                f"INSERT INTO testplugin_notiz (id, text) VALUES ('{notiz}', 'Hallo')",
                f"SELECT benutzer FROM change_log WHERE datensatz_id = '{notiz}'",
            )
        )[2:]
        assert log == "plugin-test"
        with pytest.raises(ProgrammingError, match="permission denied"):
            asyncio.run(_sql(db.app_url, "DELETE FROM testplugin_notiz"))

        command.downgrade(
            migrationen.konfiguration(NotizPlugin(), database_url=db.owner_url), "base"
        )
        (tabelle,) = asyncio.run(_sql(db.owner_url, "SELECT to_regclass('testplugin_notiz')"))
        assert tabelle is None
    finally:
        drop_test_database(db)


class NotizSchreiber(NotizPlugin):
    """Schreibt je neuem Material eine Notiz in die eigene Tabelle – in ``before_write``."""

    async def before_write(self, ctx: SchreibKontext) -> None:
        for event in ctx.events:
            if event.typ == "material.angelegt":
                await ctx.session.execute(
                    text("INSERT INTO testplugin_notiz (id, text) VALUES (:id, :text)"),
                    {"id": uuid.uuid4(), "text": str(event.payload["nummer"])},
                )


class Ablehner(Plugin):
    name = "ablehner"

    async def before_write(self, ctx: SchreibKontext) -> None:
        if any(str(e.payload.get("nummer", "")).startswith("NEIN") for e in ctx.events):
            raise PluginAbgelehnt("abgelehnt")


def test_before_write_writes_plugin_tables_atomically() -> None:
    db = create_test_database()
    try:
        command.upgrade(alembic_config(db), "head")
        migrationen.upgrade([NotizPlugin()], database_url=db.owner_url, app_role=APP_ROLE)

        async def ablauf() -> list[object]:
            engine = create_async_engine(db.app_url, poolclass=NullPool)
            try:
                sm = async_sessionmaker(engine, expire_on_commit=False)
                PluginRegistry([NotizSchreiber(), Ablehner()]).binden(sm)
                principal = Principal(
                    subject="s", username="plugin-test", name="", roles=frozenset({Role.ADMIN})
                )
                await materialien.create_material(
                    sm,
                    principal,
                    nummer="JA-1",
                    bezeichnung="x",
                    einheit="kg",
                    chargenpflichtig=False,
                )
                with pytest.raises(PluginAbgelehnt):
                    await materialien.create_material(
                        sm,
                        principal,
                        nummer="NEIN-1",
                        bezeichnung="x",
                        einheit="kg",
                        chargenpflichtig=False,
                    )
            finally:
                await engine.dispose()
            return await _sql(
                db.owner_url,
                "SELECT string_agg(text, ',') FROM testplugin_notiz",
                "SELECT string_agg(benutzer, ',') FROM change_log"
                " WHERE tabelle = 'testplugin_notiz'",
            )

        notizen, log = asyncio.run(ablauf())
        assert notizen == "JA-1", "die abgelehnte Änderung hinterlässt keine Notiz"
        assert log == "plugin-test", "Änderungslog mit dem Benutzer des Schreibvorgangs"
    finally:
        drop_test_database(db)
