# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm.exc import StaleDataError

from app.db.models import (
    Equipment,
    JobOrder,
    JobResponse,
    LotGenealogy,
    Material,
    MaterialLot,
    OperationsDefinition,
    TagValue,
)
from app.db.session import unit_of_work
from tests.integration.conftest import unique

Sessionmaker = async_sessionmaker[AsyncSession]


async def _material(sessionmaker: Sessionmaker) -> Material:
    material = Material(nummer=unique("M"), bezeichnung="Testmaterial", einheit="kg")
    async with unit_of_work(sessionmaker, "test") as session:
        session.add(material)
    return material


async def _lot(sessionmaker: Sessionmaker, material: Material) -> MaterialLot:
    lot = MaterialLot(
        material_id=material.id, chargennr=unique("L"), menge=Decimal("5"), status="frei"
    )
    async with unit_of_work(sessionmaker, "test") as session:
        session.add(lot)
    return lot


async def _werk(sessionmaker: Sessionmaker) -> Equipment:
    kennung = unique("werk").lower()
    werk = Equipment(typ="werk", kennung=kennung, bezeichnung="Werk", uns_pfad=kennung)
    async with unit_of_work(sessionmaker, "test") as session:
        session.add(werk)
    return werk


async def _expect_integrity_error(sessionmaker: Sessionmaker, *objects: object) -> None:
    with pytest.raises(IntegrityError):
        async with unit_of_work(sessionmaker, "test") as session:
            session.add_all(objects)


async def test_material_number_is_unique(sessionmaker: Sessionmaker) -> None:
    material = await _material(sessionmaker)

    await _expect_integrity_error(
        sessionmaker, Material(nummer=material.nummer, bezeichnung="Duplikat", einheit="kg")
    )


async def test_negative_lot_quantity_rejected(sessionmaker: Sessionmaker) -> None:
    material = await _material(sessionmaker)

    await _expect_integrity_error(
        sessionmaker,
        MaterialLot(
            material_id=material.id, chargennr=unique("L"), menge=Decimal("-1"), status="frei"
        ),
    )


async def test_unknown_lot_status_rejected(sessionmaker: Sessionmaker) -> None:
    material = await _material(sessionmaker)

    await _expect_integrity_error(
        sessionmaker,
        MaterialLot(material_id=material.id, chargennr=unique("L"), menge=Decimal(1), status="weg"),
    )


async def test_lot_cannot_be_its_own_parent(sessionmaker: Sessionmaker) -> None:
    lot = await _lot(sessionmaker, await _material(sessionmaker))

    await _expect_integrity_error(
        sessionmaker, LotGenealogy(parent_lot_id=lot.id, child_lot_id=lot.id, menge=Decimal(1))
    )


async def test_only_one_released_operations_definition_per_material(
    sessionmaker: Sessionmaker,
) -> None:
    material = await _material(sessionmaker)
    async with unit_of_work(sessionmaker, "test") as session:
        session.add(
            OperationsDefinition(
                material_id=material.id, version_nr=1, bezeichnung="V1", status="freigegeben"
            )
        )
        # Entwürfe daneben sind erlaubt.
        session.add(
            OperationsDefinition(
                material_id=material.id, version_nr=2, bezeichnung="V2", status="entwurf"
            )
        )

    await _expect_integrity_error(
        sessionmaker,
        OperationsDefinition(
            material_id=material.id, version_nr=3, bezeichnung="V3", status="freigegeben"
        ),
    )


async def test_werk_must_be_root(sessionmaker: Sessionmaker) -> None:
    werk = await _werk(sessionmaker)

    await _expect_integrity_error(
        sessionmaker,
        Equipment(
            parent_id=werk.id,
            typ="werk",
            kennung="werk2",
            bezeichnung="Falsch",
            uns_pfad=f"{werk.uns_pfad}/werk2",
        ),
    )
    await _expect_integrity_error(
        sessionmaker,
        Equipment(typ="linie", kennung="linie1", bezeichnung="Ohne Eltern", uns_pfad=unique("l")),
    )


async def test_equipment_kennung_format(sessionmaker: Sessionmaker) -> None:
    werk = await _werk(sessionmaker)

    await _expect_integrity_error(
        sessionmaker,
        Equipment(
            parent_id=werk.id,
            typ="bereich",
            kennung="Misch Bereich",
            bezeichnung="Ungültig",
            uns_pfad=f"{werk.uns_pfad}/x",
        ),
    )


async def test_job_response_end_after_start(sessionmaker: Sessionmaker) -> None:
    material = await _material(sessionmaker)
    rezeptur = OperationsDefinition(material_id=material.id, version_nr=1, bezeichnung="R")
    auftrag = JobOrder(erp_nr=unique("A"), sollmenge=Decimal(100))
    async with unit_of_work(sessionmaker, "test") as session:
        session.add(rezeptur)
        await session.flush()
        auftrag.operations_definition_id = rezeptur.id
        session.add(auftrag)

    start = datetime.now(UTC)
    await _expect_integrity_error(
        sessionmaker,
        JobResponse(job_order_id=auftrag.id, start=start, ende=start - timedelta(minutes=1)),
    )


async def test_tag_value_needs_a_value(sessionmaker: Sessionmaker) -> None:
    werk = await _werk(sessionmaker)

    await _expect_integrity_error(
        sessionmaker,
        TagValue(equipment_id=werk.id, tag="temp", zeit=datetime.now(UTC), qualitaet="good"),
    )


async def test_optimistic_locking_detects_concurrent_update(sessionmaker: Sessionmaker) -> None:
    material = await _material(sessionmaker)

    async with sessionmaker() as terminal_a, sessionmaker() as terminal_b:
        a = await terminal_a.get_one(Material, material.id)
        b = await terminal_b.get_one(Material, material.id)

        a.bezeichnung = "Änderung A"
        await terminal_a.commit()

        b.bezeichnung = "Änderung B"
        with pytest.raises(StaleDataError):
            await terminal_b.commit()
