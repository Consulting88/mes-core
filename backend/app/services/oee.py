# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Anwendungsfälle: OEE je Linie und Schicht/Tag, Stillstands-Pareto, Linienstatus."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    Equipment,
    JobOrder,
    JobResponse,
    Material,
    MengenBuchung,
    OperationsDefinition,
    Stillstand,
    Stillstandsgrund,
)
from app.domain import oee
from app.domain.enums import EquipmentType, JobOrderStatus
from app.services.common import Sessionmaker
from app.services.errors import InvalidReferenceError, NotFoundError

Gruppierung = Literal["schicht", "tag"]

AKTIV = (JobOrderStatus.LAUFEND.value, JobOrderStatus.UNTERBROCHEN.value)


@dataclass(frozen=True, slots=True)
class LinienStatus:
    auftrag_id: uuid.UUID | None = None
    erp_nr: str | None = None
    material: str | None = None
    status: str | None = None
    stillstand_grund: str | None = None
    stillstand_seit: datetime | None = None


@dataclass(frozen=True, slots=True)
class FensterKennzahlen:
    fenster: oee.Fenster
    kennzahlen: oee.Kennzahlen


@dataclass(frozen=True, slots=True)
class LinienOee:
    linie: Equipment
    status: LinienStatus
    gesamt: oee.Kennzahlen
    fenster: list[FensterKennzahlen]


@dataclass(frozen=True, slots=True)
class Auswertung:
    von: datetime
    bis: datetime
    jetzt: datetime
    linien: list[LinienOee]


@dataclass(frozen=True, slots=True)
class _Rohdaten:
    belegungen: list[oee.Belegung]
    stillstaende: list[oee.Stillstand]
    buchungen: list[oee.Buchung]


async def jetzt(sm: Sessionmaker) -> datetime:
    """Datenbankzeit – dieselbe Uhr, mit der Start, Ende und Stillstände gestempelt werden."""
    async with sm() as session:
        return (await session.execute(select(func.now()))).scalar_one()


async def _linien(session: AsyncSession, equipment_id: uuid.UUID | None) -> list[Equipment]:
    """Aktive Linien sowie Maschinen, an denen schon Aufträge liefen."""
    if equipment_id is not None:
        linie = await session.get(Equipment, equipment_id)
        if linie is None:
            raise NotFoundError("Linie", equipment_id)
        if linie.typ not in (EquipmentType.LINIE.value, EquipmentType.MASCHINE.value):
            raise InvalidReferenceError(f"{linie.uns_pfad} ist keine Linie oder Maschine")
        return [linie]
    mit_auftraegen = select(JobOrder.equipment_id).where(JobOrder.equipment_id.is_not(None))
    rows = await session.scalars(
        select(Equipment)
        .where(
            Equipment.aktiv,
            or_(Equipment.typ == EquipmentType.LINIE.value, Equipment.id.in_(mit_auftraegen)),
        )
        .order_by(Equipment.uns_pfad)
    )
    return list(rows)


async def _rohdaten(
    session: AsyncSession, ids: Sequence[uuid.UUID], von: datetime, bis: datetime
) -> dict[uuid.UUID, _Rohdaten]:
    daten = {i: _Rohdaten([], [], []) for i in ids}
    belegungen = await session.execute(
        select(JobOrder.equipment_id, JobResponse.start, JobResponse.ende)
        .join(JobOrder, JobOrder.id == JobResponse.job_order_id)
        .where(
            JobOrder.equipment_id.in_(ids),
            JobResponse.start < bis,
            or_(JobResponse.ende.is_(None), JobResponse.ende > von),
        )
    )
    for eq, start, ende in belegungen:
        if eq is not None:  # durch den Filter immer gesetzt
            daten[eq].belegungen.append(oee.Belegung(start, ende))

    stillstaende = await session.execute(
        select(Stillstand, Stillstandsgrund)
        .join(Stillstandsgrund, Stillstandsgrund.id == Stillstand.grund_id)
        .where(
            Stillstand.equipment_id.in_(ids),
            Stillstand.beginn < bis,
            or_(Stillstand.ende.is_(None), Stillstand.ende > von),
        )
    )
    for st, grund in stillstaende:
        daten[st.equipment_id].stillstaende.append(
            oee.Stillstand(st.beginn, st.ende, grund.code, grund.bezeichnung, grund.geplant)
        )

    buchungen = await session.execute(
        select(
            JobOrder.equipment_id,
            MengenBuchung.zeitpunkt,
            MengenBuchung.menge,
            MengenBuchung.ausschuss,
            OperationsDefinition.ideal_leistung_je_h,
        )
        .join(JobOrder, JobOrder.id == MengenBuchung.job_order_id)
        .join(OperationsDefinition, OperationsDefinition.id == JobOrder.operations_definition_id)
        .where(
            JobOrder.equipment_id.in_(ids),
            MengenBuchung.zeitpunkt >= von,
            MengenBuchung.zeitpunkt < bis,
        )
    )
    for eq, zeitpunkt, menge, ausschuss, ideal in buchungen:
        if eq is not None:
            daten[eq].buchungen.append(oee.Buchung(zeitpunkt, menge, ausschuss, ideal))
    return daten


async def _status(session: AsyncSession, ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, LinienStatus]:
    auftraege = await session.execute(
        select(JobOrder, Material.bezeichnung)
        .join(OperationsDefinition, OperationsDefinition.id == JobOrder.operations_definition_id)
        .join(Material, Material.id == OperationsDefinition.material_id)
        .where(JobOrder.equipment_id.in_(ids), JobOrder.status.in_(AKTIV))
    )
    offen = {
        st.equipment_id: (st, grund)
        for st, grund in await session.execute(
            select(Stillstand, Stillstandsgrund)
            .join(Stillstandsgrund, Stillstandsgrund.id == Stillstand.grund_id)
            .where(Stillstand.equipment_id.in_(ids), Stillstand.ende.is_(None))
        )
    }
    status: dict[uuid.UUID, LinienStatus] = {}
    for auftrag, material in auftraege:
        if auftrag.equipment_id is None:  # pragma: no cover – aktive Aufträge haben eine Linie
            continue
        st, grund = offen.get(auftrag.equipment_id, (None, None))
        status[auftrag.equipment_id] = LinienStatus(
            auftrag_id=auftrag.id,
            erp_nr=auftrag.erp_nr,
            material=material,
            status=auftrag.status,
            stillstand_grund=grund.bezeichnung if grund else None,
            stillstand_seit=st.beginn if st else None,
        )
    return status


async def auswertung(
    sm: Sessionmaker,
    *,
    von: datetime,
    bis: datetime,
    jetzt: datetime,
    equipment_id: uuid.UUID | None,
    gruppierung: Gruppierung,
    schichten: Sequence[oee.Schicht],
    zone: ZoneInfo,
) -> Auswertung:
    oee.pruefe_zeitraum(von, bis)
    if gruppierung == "schicht":
        fenster = oee.schichtfenster(schichten, zone, von, bis)
    else:
        fenster = oee.tagesfenster(zone, von, bis)
    async with sm() as session:
        linien = await _linien(session, equipment_id)
        ids = [li.id for li in linien]
        daten = await _rohdaten(session, ids, von, bis)
        status = await _status(session, ids)

    def rechne(beginn: datetime, ende: datetime, d: _Rohdaten) -> oee.Kennzahlen:
        return oee.kennzahlen(beginn, ende, jetzt, d.belegungen, d.stillstaende, d.buchungen)

    return Auswertung(
        von=von,
        bis=bis,
        jetzt=jetzt,
        linien=[
            LinienOee(
                linie=li,
                status=status.get(li.id, LinienStatus()),
                gesamt=rechne(von, bis, daten[li.id]),
                fenster=[
                    FensterKennzahlen(f, rechne(f.beginn, f.ende, daten[li.id]))
                    for f in fenster
                    if f.beginn < jetzt
                ],
            )
            for li in linien
        ],
    )


async def pareto(
    sm: Sessionmaker,
    *,
    von: datetime,
    bis: datetime,
    jetzt: datetime,
    equipment_id: uuid.UUID | None,
) -> list[oee.ParetoEintrag]:
    oee.pruefe_zeitraum(von, bis)
    async with sm() as session:
        ids = [li.id for li in await _linien(session, equipment_id)]
        daten = await _rohdaten(session, ids, von, bis)
    return oee.pareto((s for d in daten.values() for s in d.stillstaende), von, bis, jetzt)
