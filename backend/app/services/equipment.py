# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Anwendungsfälle: Equipment-Hierarchie (Werk > Bereich > Linie > Maschine)."""

import uuid
from collections.abc import Mapping
from typing import Any

from sqlalchemy import exists, select

from app.db.models import Equipment
from app.domain.enums import EquipmentType
from app.domain.permissions import Principal
from app.domain.rules import build_uns_pfad, ensure_parent_type
from app.services.common import Sessionmaker, check_version, record_event, write
from app.services.errors import ConflictError, InvalidReferenceError, NotFoundError

EDITABLE = frozenset({"bezeichnung", "aktiv"})
"""Kennung und Elternelement bestimmen den UNS-Pfad (= MQTT-Topics) und bleiben fest."""


async def list_equipment(sessionmaker: Sessionmaker, *, aktiv: bool | None) -> list[Equipment]:
    query = select(Equipment).order_by(Equipment.uns_pfad)
    if aktiv is not None:
        query = query.where(Equipment.aktiv == aktiv)
    async with sessionmaker() as session:
        return list(await session.scalars(query))


async def get_equipment(sessionmaker: Sessionmaker, equipment_id: uuid.UUID) -> Equipment:
    async with sessionmaker() as session:
        equipment = await session.get(Equipment, equipment_id)
    if equipment is None:
        raise NotFoundError("Equipment", equipment_id)
    return equipment


async def create_equipment(
    sessionmaker: Sessionmaker,
    principal: Principal,
    *,
    parent_id: uuid.UUID | None,
    typ: EquipmentType,
    kennung: str,
    bezeichnung: str,
) -> Equipment:
    async with write(sessionmaker, principal) as session:
        parent = None
        if parent_id is not None:
            parent = await session.get(Equipment, parent_id)
            if parent is None:
                raise InvalidReferenceError(f"Übergeordnetes Equipment {parent_id} existiert nicht")
            if not parent.aktiv:
                raise ConflictError("Unter deaktiviertem Equipment kann nichts angelegt werden")
        ensure_parent_type(typ, EquipmentType(parent.typ) if parent else None)
        equipment = Equipment(
            parent_id=parent_id,
            typ=typ.value,
            kennung=kennung,
            bezeichnung=bezeichnung,
            uns_pfad=build_uns_pfad(parent.uns_pfad if parent else None, kennung),
        )
        session.add(equipment)
        await session.flush()
        await session.refresh(equipment)
        await record_event(
            session,
            principal,
            "equipment.angelegt",
            {"id": equipment.id, "uns_pfad": equipment.uns_pfad, "typ": typ},
            equipment_id=equipment.id,
        )
    return equipment


async def update_equipment(
    sessionmaker: Sessionmaker,
    principal: Principal,
    equipment_id: uuid.UUID,
    expected_version: int,
    changes: Mapping[str, Any],
) -> Equipment:
    async with write(sessionmaker, principal) as session:
        equipment = await session.get(Equipment, equipment_id)
        if equipment is None:
            raise NotFoundError("Equipment", equipment_id)
        check_version(equipment, expected_version)
        applied = {k: v for k, v in changes.items() if k in EDITABLE}
        if applied.get("aktiv") is False:
            has_active_children = await session.scalar(
                select(
                    exists().where(Equipment.parent_id == equipment_id, Equipment.aktiv.is_(True))
                )
            )
            if has_active_children:
                raise ConflictError("Erst die untergeordneten Elemente deaktivieren")
        for key, value in applied.items():
            setattr(equipment, key, value)
        await session.flush()
        await session.refresh(equipment)
        await record_event(
            session,
            principal,
            "equipment.geaendert",
            {"id": equipment.id, "uns_pfad": equipment.uns_pfad, "felder": sorted(applied)},
            equipment_id=equipment.id,
        )
    return equipment
