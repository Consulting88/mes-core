# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Anwendungsfälle: Qualitätsmanagement (Prüfpläne)."""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Material, Pruefmerkmal, Pruefplan
from app.domain.enums import MerkmalArt, PruefAnlass
from app.domain.permissions import Principal
from app.domain.qm import Merkmal, ensure_pruefplan
from app.services.common import Sessionmaker, check_version, record_event, write
from app.services.errors import ConflictError, InvalidReferenceError, NotFoundError


@dataclass(frozen=True, slots=True)
class PlanMitMerkmalen:
    plan: Pruefplan
    material: Material
    merkmale: list[Pruefmerkmal]


def merkmal_von(m: Pruefmerkmal) -> Merkmal:
    return Merkmal(
        name=m.name,
        art=MerkmalArt(m.art),
        einheit=m.einheit,
        sollwert=m.sollwert,
        toleranz_min=m.toleranz_min,
        toleranz_max=m.toleranz_max,
        stichprobe=m.stichprobe,
    )


async def _laden(
    session: AsyncSession, plaene: Sequence[tuple[Pruefplan, Material]]
) -> list[PlanMitMerkmalen]:
    ids = [p.id for p, _ in plaene]
    merkmale: dict[uuid.UUID, list[Pruefmerkmal]] = {i: [] for i in ids}
    if ids:
        for m in await session.scalars(
            select(Pruefmerkmal)
            .where(Pruefmerkmal.pruefplan_id.in_(ids))
            .order_by(Pruefmerkmal.reihenfolge)
        ):
            merkmale[m.pruefplan_id].append(m)
    return [PlanMitMerkmalen(p, mat, merkmale[p.id]) for p, mat in plaene]


async def list_pruefplaene(
    sm: Sessionmaker,
    *,
    material_id: uuid.UUID | None = None,
    anlass: PruefAnlass | None = None,
    aktiv: bool | None = None,
) -> list[PlanMitMerkmalen]:
    query = select(Pruefplan, Material).join(Material, Material.id == Pruefplan.material_id)
    if material_id:
        query = query.where(Pruefplan.material_id == material_id)
    if anlass:
        query = query.where(Pruefplan.anlass == anlass.value)
    if aktiv is not None:
        query = query.where(Pruefplan.aktiv == aktiv)
    async with sm() as session:
        rows = (await session.execute(query.order_by(Material.nummer, Pruefplan.anlass))).all()
        return await _laden(session, [(p, m) for p, m in rows])


async def _plan(session: AsyncSession, plan_id: uuid.UUID) -> PlanMitMerkmalen:
    row = (
        await session.execute(
            select(Pruefplan, Material)
            .join(Material, Material.id == Pruefplan.material_id)
            .where(Pruefplan.id == plan_id)
        )
    ).first()
    if row is None:
        raise NotFoundError("Prüfplan", plan_id)
    [plan] = await _laden(session, [(row[0], row[1])])
    return plan


async def get_pruefplan(sm: Sessionmaker, plan_id: uuid.UUID) -> PlanMitMerkmalen:
    async with sm() as session:
        return await _plan(session, plan_id)


async def aktiver_plan(
    session: AsyncSession, material_id: uuid.UUID, anlass: PruefAnlass
) -> PlanMitMerkmalen | None:
    plan_id = await session.scalar(
        select(Pruefplan.id).where(
            Pruefplan.material_id == material_id,
            Pruefplan.anlass == anlass.value,
            Pruefplan.aktiv,
        )
    )
    return await _plan(session, plan_id) if plan_id else None


async def _ensure_einziger_aktiver(
    session: AsyncSession, material: Material, anlass: str, ausser: uuid.UUID | None = None
) -> None:
    query = select(func.count()).where(
        Pruefplan.material_id == material.id, Pruefplan.anlass == anlass, Pruefplan.aktiv
    )
    if ausser:
        query = query.where(Pruefplan.id != ausser)
    if await session.scalar(query):
        raise ConflictError(
            f"Für {material.nummer} gibt es schon einen aktiven Prüfplan ({anlass})"
        )


def _merkmale_setzen(
    session: AsyncSession, plan_id: uuid.UUID, merkmale: Sequence[Merkmal]
) -> None:
    for nr, m in enumerate(merkmale, 1):
        session.add(
            Pruefmerkmal(
                pruefplan_id=plan_id,
                reihenfolge=nr,
                name=m.name.strip(),
                art=m.art.value,
                einheit=m.einheit,
                sollwert=m.sollwert,
                toleranz_min=m.toleranz_min,
                toleranz_max=m.toleranz_max,
                stichprobe=m.stichprobe,
            )
        )


async def create_pruefplan(
    sm: Sessionmaker,
    principal: Principal,
    *,
    material_id: uuid.UUID,
    anlass: PruefAnlass,
    bezeichnung: str,
    intervall_menge: Decimal | None,
    merkmale: Sequence[Merkmal],
) -> PlanMitMerkmalen:
    ensure_pruefplan(anlass, intervall_menge, merkmale)
    async with write(sm, principal) as session:
        material = await session.get(Material, material_id)
        if material is None:
            raise InvalidReferenceError("Material existiert nicht")
        await _ensure_einziger_aktiver(session, material, anlass.value)
        plan = Pruefplan(
            material_id=material.id,
            anlass=anlass.value,
            bezeichnung=bezeichnung,
            intervall_menge=intervall_menge,
        )
        session.add(plan)
        await session.flush()
        _merkmale_setzen(session, plan.id, merkmale)
        await session.flush()
        await record_event(
            session,
            principal,
            "pruefplan.angelegt",
            {"id": plan.id, "material": material.nummer, "anlass": anlass.value},
        )
        return await _plan(session, plan.id)


EDITABLE = frozenset({"bezeichnung", "intervall_menge", "aktiv"})


async def update_pruefplan(
    sm: Sessionmaker,
    principal: Principal,
    plan_id: uuid.UUID,
    expected_version: int,
    changes: Mapping[str, Any],
    merkmale: Sequence[Merkmal] | None,
) -> PlanMitMerkmalen:
    """Ändert Kopf und, falls angegeben, ersetzt die Merkmale (für künftige Prüflose)."""
    async with write(sm, principal) as session:
        plan = await session.get(Pruefplan, plan_id, with_for_update=True)
        if plan is None:
            raise NotFoundError("Prüfplan", plan_id)
        check_version(plan, expected_version)
        applied = {k: v for k, v in changes.items() if k in EDITABLE}
        alt = await _plan(session, plan_id)
        neue_merkmale = merkmale if merkmale is not None else [merkmal_von(m) for m in alt.merkmale]
        ensure_pruefplan(
            PruefAnlass(plan.anlass),
            applied.get("intervall_menge", plan.intervall_menge),
            neue_merkmale,
        )
        if applied.get("aktiv") and not plan.aktiv:
            await _ensure_einziger_aktiver(session, alt.material, plan.anlass, ausser=plan.id)
        for key, value in applied.items():
            setattr(plan, key, value)
        if merkmale is not None:
            await session.execute(delete(Pruefmerkmal).where(Pruefmerkmal.pruefplan_id == plan.id))
            await session.flush()
            _merkmale_setzen(session, plan.id, merkmale)
        # Merkmale gehören zum Plan: auch eine reine Merkmaländerung erhöht seine Version.
        # Danach ist ``plan`` abgelaufen (SQL-Ausdruck); nur noch über plan_id zugreifen.
        plan.geaendert_am = func.now()
        await session.flush()
        await record_event(
            session,
            principal,
            "pruefplan.geaendert",
            {
                "id": plan_id,
                "felder": sorted(applied) + (["merkmale"] if merkmale is not None else []),
            },
        )
        session.expire(plan)
        return await _plan(session, plan_id)
