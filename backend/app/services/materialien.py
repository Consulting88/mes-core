# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Anwendungsfälle: Materialstamm."""

import uuid
from collections.abc import Mapping
from typing import Any

from sqlalchemy import func, or_, select

from app.db.models import Material
from app.domain.permissions import Principal
from app.services.common import Sessionmaker, check_version, record_event, write
from app.services.errors import NotFoundError

EDITABLE = frozenset({"bezeichnung", "einheit", "chargenpflichtig", "aktiv"})
"""Die Materialnummer ist der fachliche Schlüssel (auch im ERP) und bleibt unverändert."""


async def list_materialien(
    sessionmaker: Sessionmaker,
    *,
    suche: str | None,
    aktiv: bool | None,
    limit: int,
    offset: int,
) -> tuple[list[Material], int]:
    query = select(Material)
    if suche:
        pattern = f"%{suche}%"
        query = query.where(
            or_(Material.nummer.ilike(pattern), Material.bezeichnung.ilike(pattern))
        )
    if aktiv is not None:
        query = query.where(Material.aktiv == aktiv)
    async with sessionmaker() as session:
        total = await session.scalar(select(func.count()).select_from(query.subquery())) or 0
        rows = await session.scalars(query.order_by(Material.nummer).limit(limit).offset(offset))
        return list(rows), total


async def get_material(sessionmaker: Sessionmaker, material_id: uuid.UUID) -> Material:
    async with sessionmaker() as session:
        material = await session.get(Material, material_id)
    if material is None:
        raise NotFoundError("Material", material_id)
    return material


async def create_material(
    sessionmaker: Sessionmaker,
    principal: Principal,
    *,
    nummer: str,
    bezeichnung: str,
    einheit: str,
    chargenpflichtig: bool,
) -> Material:
    material = Material(
        nummer=nummer, bezeichnung=bezeichnung, einheit=einheit, chargenpflichtig=chargenpflichtig
    )
    async with write(sessionmaker, principal) as session:
        session.add(material)
        await session.flush()
        await session.refresh(material)
        await record_event(
            session, principal, "material.angelegt", {"id": material.id, "nummer": nummer}
        )
    return material


async def update_material(
    sessionmaker: Sessionmaker,
    principal: Principal,
    material_id: uuid.UUID,
    expected_version: int,
    changes: Mapping[str, Any],
) -> Material:
    async with write(sessionmaker, principal) as session:
        material = await session.get(Material, material_id)
        if material is None:
            raise NotFoundError("Material", material_id)
        check_version(material, expected_version)
        applied = {k: v for k, v in changes.items() if k in EDITABLE}
        for key, value in applied.items():
            setattr(material, key, value)
        await session.flush()
        await session.refresh(material)
        await record_event(
            session,
            principal,
            "material.geaendert",
            {"id": material.id, "nummer": material.nummer, "felder": sorted(applied)},
        )
    return material
