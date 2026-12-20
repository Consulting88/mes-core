# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Anwendungsfälle: Equipment-Hierarchie (Werk > Bereich > Linie > Maschine)."""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import exists, select

from app.db.models import Equipment
from app.domain.anlagenimport import Anlage, AnlagenErgebnis, AnlagenZeile, plane_anlagen
from app.domain.auftrag import zaehle
from app.domain.enums import EquipmentType
from app.domain.permissions import Principal
from app.domain.rules import build_uns_pfad, ensure_parent_type
from app.services.common import (
    Sessionmaker,
    check_version,
    make_event,
    record_event,
    resolve_user_id,
    write,
)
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


def _neues_equipment(
    parent: Equipment | None, typ: EquipmentType, kennung: str, bezeichnung: str
) -> Equipment:
    """Gemeinsame Regeln von Einzelanlage und Import."""
    if parent is not None and not parent.aktiv:
        raise ConflictError("Unter deaktiviertem Equipment kann nichts angelegt werden")
    ensure_parent_type(typ, EquipmentType(parent.typ) if parent else None)
    return Equipment(
        id=uuid.uuid4(),
        parent_id=parent.id if parent else None,
        typ=typ.value,
        kennung=kennung,
        bezeichnung=bezeichnung,
        uns_pfad=build_uns_pfad(parent.uns_pfad if parent else None, kennung),
        aktiv=True,
    )


def _angelegt(equipment: Equipment) -> dict[str, Any]:
    """Payload des Events ``equipment.angelegt``."""
    return {"id": equipment.id, "uns_pfad": equipment.uns_pfad, "typ": equipment.typ}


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
        equipment = _neues_equipment(parent, typ, kennung, bezeichnung)
        session.add(equipment)
        await session.flush()
        await session.refresh(equipment)
        await record_event(
            session,
            principal,
            "equipment.angelegt",
            _angelegt(equipment),
            equipment_id=equipment.id,
        )
    return equipment


@dataclass(frozen=True)
class AnlagenBericht:
    probelauf: bool
    zaehler: dict[str, int]
    zeilen: list[AnlagenErgebnis]


async def import_equipment(
    sessionmaker: Sessionmaker,
    principal: Principal,
    zeilen: Sequence[AnlagenZeile],
    *,
    probelauf: bool = False,
) -> AnlagenBericht:
    """Legt fehlende Anlagen an; Vorhandenes bleibt, wie es ist.

    Wie beim Auftragsimport werden die fehlerfreien Zeilen übernommen und die übrigen gemeldet.
    Alles läuft in einer Transaktion: Lehnt ein Plugin ab oder kommt ein anderer Benutzer
    zuvor, wird nichts angelegt. Geprüft wird bei der Übernahme neu, nicht nach der Vorschau.
    """
    async with write(sessionmaker, principal) as session:
        anlagen = {e.uns_pfad: e for e in await session.scalars(select(Equipment))}
        plan = plane_anlagen(
            zeilen,
            [
                Anlage(e.uns_pfad, EquipmentType(e.typ), e.kennung, e.bezeichnung, e.aktiv)
                for e in anlagen.values()
            ],
        )
        if plan.neu and not probelauf:
            neu = []
            for n in plan.neu:
                parent = anlagen[n.parent_pfad] if n.parent_pfad else None
                equipment = _neues_equipment(parent, n.typ, n.kennung, n.bezeichnung)
                anlagen[equipment.uns_pfad] = equipment
                neu.append(equipment)
            session.add_all(neu)
            await session.flush()
            user_id = await resolve_user_id(session, principal)
            session.add_all(
                make_event(
                    principal,
                    "equipment.angelegt",
                    _angelegt(equipment),
                    user_id=user_id,
                    equipment_id=equipment.id,
                )
                for equipment in neu
            )
    return AnlagenBericht(probelauf, zaehle(e.ergebnis for e in plan.ergebnisse), plan.ergebnisse)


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
