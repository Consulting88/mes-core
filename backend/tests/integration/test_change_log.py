# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later

import uuid
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.db.models import ChangeLog, Event, Material, MaterialLot
from app.db.session import unit_of_work
from tests.integration.conftest import APP_ROLE, unique


async def _log_entries(
    sessionmaker: async_sessionmaker[AsyncSession], datensatz_id: uuid.UUID
) -> list[ChangeLog]:
    async with sessionmaker() as session:
        result = await session.scalars(
            select(ChangeLog).where(ChangeLog.datensatz_id == datensatz_id).order_by(ChangeLog.id)
        )
        return list(result)


async def _create_material(
    sessionmaker: async_sessionmaker[AsyncSession], benutzer: str = "anna"
) -> Material:
    material = Material(nummer=unique("M"), bezeichnung="Zucker", einheit="kg")
    async with unit_of_work(sessionmaker, benutzer) as session:
        session.add(material)
    return material


async def test_insert_update_delete_are_logged(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    material = await _create_material(sessionmaker, benutzer="anna")

    async with unit_of_work(sessionmaker, "bernd") as session:
        loaded = await session.get_one(Material, material.id)
        loaded.bezeichnung = "Zucker fein"

    async with unit_of_work(sessionmaker, "carla") as session:
        await session.delete(await session.get_one(Material, material.id))

    insert, update, delete = await _log_entries(sessionmaker, material.id)

    assert (insert.aktion, insert.benutzer, insert.tabelle) == ("INSERT", "anna", "material")
    assert insert.alt is None
    assert insert.neu is not None
    assert insert.neu["nummer"] == material.nummer
    assert insert.db_benutzer == APP_ROLE

    assert (update.aktion, update.benutzer) == ("UPDATE", "bernd")
    assert update.alt is not None
    assert update.neu is not None
    assert update.alt["bezeichnung"] == "Zucker"
    assert update.neu["bezeichnung"] == "Zucker fein"
    assert update.neu["version"] == 2
    assert "nummer" not in update.neu, "UPDATE protokolliert nur geänderte Felder"

    assert (delete.aktion, delete.benutzer, delete.neu) == ("DELETE", "carla", None)
    assert delete.alt is not None
    assert delete.alt["bezeichnung"] == "Zucker fein"


async def test_entries_of_one_transaction_share_transaction_id(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    material = Material(nummer=unique("M"), bezeichnung="Mehl", einheit="kg")
    lot = MaterialLot(chargennr=unique("L"), menge=Decimal("10"), status="frei")
    async with unit_of_work(sessionmaker, "anna") as session:
        session.add(material)
        await session.flush()
        lot.material_id = material.id
        session.add(lot)

    [material_entry] = await _log_entries(sessionmaker, material.id)
    [lot_entry] = await _log_entries(sessionmaker, lot.id)
    assert material_entry.transaktion_id == lot_entry.transaktion_id


async def test_write_without_user_is_marked_unknown(app_engine: AsyncEngine) -> None:
    material_id = uuid.uuid4()
    async with app_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO material (id, nummer, bezeichnung, einheit) "
                "VALUES (:id, :nummer, 'Salz', 'kg')"
            ),
            {"id": material_id, "nummer": unique("M")},
        )
        result = await conn.execute(
            text("SELECT benutzer FROM change_log WHERE datensatz_id = :id"), {"id": material_id}
        )
        assert result.scalar_one() == "unbekannt"


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE change_log SET benutzer = 'manipuliert'",
        "DELETE FROM change_log",
        "TRUNCATE change_log",
        "INSERT INTO change_log (benutzer, db_benutzer, aktion, tabelle, datensatz_id, "
        "transaktion_id) VALUES ('x', 'x', 'INSERT', 'material', gen_random_uuid(), 1)",
    ],
)
async def test_app_role_cannot_tamper_with_change_log(
    app_engine: AsyncEngine, statement: str
) -> None:
    with pytest.raises(DBAPIError, match="permission denied"):
        async with app_engine.begin() as conn:
            await conn.execute(text(statement))


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE change_log SET benutzer = 'manipuliert'",
        "DELETE FROM change_log",
        "TRUNCATE change_log",
    ],
)
async def test_even_owner_cannot_modify_change_log(
    sessionmaker: async_sessionmaker[AsyncSession], owner_engine: AsyncEngine, statement: str
) -> None:
    await _create_material(sessionmaker)  # damit es mindestens einen Eintrag gibt

    with pytest.raises(DBAPIError, match="append-only"):
        async with owner_engine.begin() as conn:
            await conn.execute(text(statement))


async def test_events_are_append_only(
    sessionmaker: async_sessionmaker[AsyncSession], app_engine: AsyncEngine
) -> None:
    payload: dict[str, Any] = {"grund": "test"}
    event = Event(typ="test.ereignis", payload=payload)
    async with unit_of_work(sessionmaker, "anna") as session:
        session.add(event)

    with pytest.raises(DBAPIError, match="permission denied"):
        async with app_engine.begin() as conn:
            await conn.execute(text("DELETE FROM event WHERE id = :id"), {"id": event.id})
