# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Anwendungsfälle: Rezepturen (Arbeitsplan + Stückliste), versioniert mit Freigabe."""

import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Material, MaterialSpec, OperationsDefinition, Segment
from app.domain.enums import MaterialRole, OperationsDefinitionStatus
from app.domain.permissions import Principal
from app.domain.rezeptur import (
    Arbeitsschritt,
    RezepturInhalt,
    Sollparameter,
    Stuecklistenposition,
)
from app.domain.rules import (
    ensure_operations_definition_editable,
    ensure_operations_definition_transition,
)
from app.services.common import Sessionmaker, check_version, record_event, write
from app.services.errors import InvalidReferenceError, NotFoundError

Status = OperationsDefinitionStatus


@dataclass(frozen=True)
class RezepturUebersicht:
    rezeptur: OperationsDefinition
    material: Material


@dataclass(frozen=True)
class RezepturDetail:
    rezeptur: OperationsDefinition
    material: Material
    inhalt: RezepturInhalt


# ---------- Abbildung Domäne <-> Tabellen ----------


def _param_to_json(p: Sollparameter) -> dict[str, Any]:
    return {
        "name": p.name,
        "sollwert": str(p.sollwert),
        "einheit": p.einheit,
        "toleranz_min": None if p.toleranz_min is None else str(p.toleranz_min),
        "toleranz_max": None if p.toleranz_max is None else str(p.toleranz_max),
        **({"quelle": p.quelle} if p.quelle else {}),
    }


def _param_from_json(raw: dict[str, Any]) -> Sollparameter:
    def dec(value: Any) -> Decimal | None:
        return None if value is None else Decimal(str(value))

    return Sollparameter(
        name=str(raw["name"]),
        sollwert=Decimal(str(raw["sollwert"])),
        einheit=str(raw["einheit"]),
        toleranz_min=dec(raw.get("toleranz_min")),
        toleranz_max=dec(raw.get("toleranz_max")),
        quelle=raw.get("quelle"),
    )


async def _load_inhalt(session: AsyncSession, rezeptur_id: uuid.UUID) -> RezepturInhalt:
    segments = list(
        await session.scalars(
            select(Segment)
            .where(Segment.operations_definition_id == rezeptur_id)
            .order_by(Segment.reihenfolge)
        )
    )
    specs = list(
        await session.scalars(
            select(MaterialSpec)
            .where(MaterialSpec.operations_definition_id == rezeptur_id)
            .order_by(MaterialSpec.position)
        )
    )
    step_no = {s.id: s.reihenfolge for s in segments}
    return RezepturInhalt(
        schritte=tuple(
            Arbeitsschritt(
                bezeichnung=s.bezeichnung,
                anweisung=s.anweisung,
                quittierpflicht=s.quittierpflicht,
                sollparameter=tuple(_param_from_json(p) for p in s.sollparameter),
            )
            for s in segments
        ),
        stueckliste=tuple(
            Stuecklistenposition(
                material_id=m.material_id,
                rolle=MaterialRole(m.rolle),
                menge=m.menge,
                schritt=step_no.get(m.segment_id) if m.segment_id else None,
            )
            for m in specs
        ),
    )


async def _write_inhalt(
    session: AsyncSession, rezeptur_id: uuid.UUID, inhalt: RezepturInhalt
) -> None:
    await session.execute(
        delete(MaterialSpec).where(MaterialSpec.operations_definition_id == rezeptur_id)
    )
    await session.execute(delete(Segment).where(Segment.operations_definition_id == rezeptur_id))
    segments = [
        Segment(
            operations_definition_id=rezeptur_id,
            reihenfolge=nr,
            bezeichnung=schritt.bezeichnung,
            anweisung=schritt.anweisung,
            quittierpflicht=schritt.quittierpflicht,
            sollparameter=[_param_to_json(p) for p in schritt.sollparameter],
        )
        for nr, schritt in enumerate(inhalt.schritte, start=1)
    ]
    session.add_all(segments)
    await session.flush()
    session.add_all(
        MaterialSpec(
            operations_definition_id=rezeptur_id,
            segment_id=segments[p.schritt - 1].id if p.schritt else None,
            material_id=p.material_id,
            rolle=p.rolle.value,
            menge=p.menge,
            position=pos,
        )
        for pos, p in enumerate(inhalt.stueckliste, start=1)
    )


async def _get_for_update(
    session: AsyncSession, rezeptur_id: uuid.UUID, expected_version: int
) -> OperationsDefinition:
    rezeptur = await session.get(OperationsDefinition, rezeptur_id, with_for_update=True)
    if rezeptur is None:
        raise NotFoundError("Rezeptur", rezeptur_id)
    check_version(rezeptur, expected_version)
    return rezeptur


async def _next_version_nr(session: AsyncSession, material_id: uuid.UUID) -> int:
    current = await session.scalar(
        select(func.max(OperationsDefinition.version_nr)).where(
            OperationsDefinition.material_id == material_id
        )
    )
    return (current or 0) + 1


async def _touch(session: AsyncSession, rezeptur: OperationsDefinition) -> None:
    """Kopf als geändert markieren – erhöht die Version (ETag) auch bei reinen Inhaltsänderungen."""
    rezeptur.geaendert_am = func.now()
    await session.flush()
    await session.refresh(rezeptur)


# ---------- Lesen ----------


async def list_rezepturen(
    sessionmaker: Sessionmaker,
    *,
    material_id: uuid.UUID | None,
    status: Status | None,
    limit: int,
    offset: int,
) -> tuple[list[RezepturUebersicht], int]:
    query = select(OperationsDefinition, Material).join(
        Material, Material.id == OperationsDefinition.material_id
    )
    if material_id is not None:
        query = query.where(OperationsDefinition.material_id == material_id)
    if status is not None:
        query = query.where(OperationsDefinition.status == status.value)
    async with sessionmaker() as session:
        total = await session.scalar(select(func.count()).select_from(query.subquery())) or 0
        rows = await session.execute(
            query.order_by(Material.nummer, OperationsDefinition.version_nr.desc())
            .limit(limit)
            .offset(offset)
        )
        return [RezepturUebersicht(od, m) for od, m in rows], total


async def get_rezeptur(sessionmaker: Sessionmaker, rezeptur_id: uuid.UUID) -> RezepturDetail:
    async with sessionmaker() as session:
        rezeptur = await session.get(OperationsDefinition, rezeptur_id)
        if rezeptur is None:
            raise NotFoundError("Rezeptur", rezeptur_id)
        material = await session.get_one(Material, rezeptur.material_id)
        return RezepturDetail(rezeptur, material, await _load_inhalt(session, rezeptur_id))


# ---------- Schreiben ----------


async def create_rezeptur(
    sessionmaker: Sessionmaker,
    principal: Principal,
    *,
    material_id: uuid.UUID,
    bezeichnung: str,
    ideal_leistung_je_h: Decimal | None = None,
) -> RezepturDetail:
    async with write(sessionmaker, principal) as session:
        material = await session.get(Material, material_id)
        if material is None:
            raise InvalidReferenceError(f"Material {material_id} existiert nicht")
        if not material.aktiv:
            raise InvalidReferenceError(f"Material {material.nummer} ist deaktiviert")
        rezeptur = OperationsDefinition(
            material_id=material_id,
            version_nr=await _next_version_nr(session, material_id),
            bezeichnung=bezeichnung,
            ideal_leistung_je_h=ideal_leistung_je_h,
            status=Status.ENTWURF.value,
        )
        session.add(rezeptur)
        await session.flush()
        await session.refresh(rezeptur)
        await record_event(
            session,
            principal,
            "rezeptur.angelegt",
            {"id": rezeptur.id, "material": material.nummer, "version_nr": rezeptur.version_nr},
        )
        return RezepturDetail(rezeptur, material, RezepturInhalt())


async def update_kopf(
    sessionmaker: Sessionmaker,
    principal: Principal,
    rezeptur_id: uuid.UUID,
    expected_version: int,
    bezeichnung: str,
    ideal_leistung_je_h: Decimal | None,
) -> RezepturDetail:
    async with write(sessionmaker, principal) as session:
        rezeptur = await _get_for_update(session, rezeptur_id, expected_version)
        ensure_operations_definition_editable(Status(rezeptur.status))
        rezeptur.bezeichnung = bezeichnung
        rezeptur.ideal_leistung_je_h = ideal_leistung_je_h
        await session.flush()
        await session.refresh(rezeptur)
        await record_event(session, principal, "rezeptur.geaendert", {"id": rezeptur.id})
        material = await session.get_one(Material, rezeptur.material_id)
        return RezepturDetail(rezeptur, material, await _load_inhalt(session, rezeptur_id))


async def replace_inhalt(
    sessionmaker: Sessionmaker,
    principal: Principal,
    rezeptur_id: uuid.UUID,
    expected_version: int,
    inhalt: RezepturInhalt,
) -> RezepturDetail:
    async with write(sessionmaker, principal) as session:
        rezeptur = await _get_for_update(session, rezeptur_id, expected_version)
        ensure_operations_definition_editable(Status(rezeptur.status))
        material_ids = {p.material_id for p in inhalt.stueckliste}
        found = set(await session.scalars(select(Material.id).where(Material.id.in_(material_ids))))
        if missing := material_ids - found:
            raise InvalidReferenceError(f"Unbekannte Materialien: {sorted(map(str, missing))}")
        await _write_inhalt(session, rezeptur_id, inhalt)
        await _touch(session, rezeptur)
        await record_event(
            session,
            principal,
            "rezeptur.inhalt_geaendert",
            {
                "id": rezeptur.id,
                "schritte": len(inhalt.schritte),
                "positionen": len(inhalt.stueckliste),
            },
        )
        material = await session.get_one(Material, rezeptur.material_id)
        return RezepturDetail(rezeptur, material, inhalt)


async def release(
    sessionmaker: Sessionmaker, principal: Principal, rezeptur_id: uuid.UUID, expected_version: int
) -> RezepturDetail:
    async with write(sessionmaker, principal) as session:
        rezeptur = await _get_for_update(session, rezeptur_id, expected_version)
        ensure_operations_definition_transition(Status(rezeptur.status), Status.FREIGEGEBEN)
        inhalt = await _load_inhalt(session, rezeptur_id)
        inhalt.ensure_releasable(rezeptur.material_id)

        previous = await session.scalar(
            select(OperationsDefinition)
            .where(
                OperationsDefinition.material_id == rezeptur.material_id,
                OperationsDefinition.status == Status.FREIGEGEBEN.value,
            )
            .with_for_update()
        )
        if previous is not None:
            previous.status = Status.ARCHIVIERT.value
            await session.flush()  # erst archivieren, dann freigeben (Unique-Index)

        rezeptur.status = Status.FREIGEGEBEN.value
        rezeptur.freigegeben_am = func.now()
        await session.flush()
        await session.refresh(rezeptur)
        material = await session.get_one(Material, rezeptur.material_id)
        await record_event(
            session,
            principal,
            "rezeptur.freigegeben",
            {
                "id": rezeptur.id,
                "material": material.nummer,
                "version_nr": rezeptur.version_nr,
                "archiviert": previous.id if previous else None,
            },
        )
        return RezepturDetail(rezeptur, material, inhalt)


async def archive(
    sessionmaker: Sessionmaker, principal: Principal, rezeptur_id: uuid.UUID, expected_version: int
) -> RezepturDetail:
    async with write(sessionmaker, principal) as session:
        rezeptur = await _get_for_update(session, rezeptur_id, expected_version)
        ensure_operations_definition_transition(Status(rezeptur.status), Status.ARCHIVIERT)
        rezeptur.status = Status.ARCHIVIERT.value
        await session.flush()
        await session.refresh(rezeptur)
        await record_event(session, principal, "rezeptur.archiviert", {"id": rezeptur.id})
        material = await session.get_one(Material, rezeptur.material_id)
        return RezepturDetail(rezeptur, material, await _load_inhalt(session, rezeptur_id))


async def new_version(
    sessionmaker: Sessionmaker, principal: Principal, rezeptur_id: uuid.UUID
) -> RezepturDetail:
    """Neuer Entwurf als Kopie (Kopf, Schritte, Stückliste) einer bestehenden Version."""
    async with write(sessionmaker, principal) as session:
        source = await session.get(OperationsDefinition, rezeptur_id)
        if source is None:
            raise NotFoundError("Rezeptur", rezeptur_id)
        inhalt = await _load_inhalt(session, rezeptur_id)
        draft = OperationsDefinition(
            material_id=source.material_id,
            version_nr=await _next_version_nr(session, source.material_id),
            bezeichnung=source.bezeichnung,
            ideal_leistung_je_h=source.ideal_leistung_je_h,
            status=Status.ENTWURF.value,
        )
        session.add(draft)
        await session.flush()
        await _write_inhalt(session, draft.id, inhalt)
        await session.flush()
        await session.refresh(draft)
        await record_event(
            session,
            principal,
            "rezeptur.neue_version",
            {"id": draft.id, "quelle": source.id, "version_nr": draft.version_nr},
        )
        material = await session.get_one(Material, draft.material_id)
        return RezepturDetail(draft, material, inhalt)
