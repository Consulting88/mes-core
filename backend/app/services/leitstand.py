# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Anwendungsfälle: Leitstand – Aufträge je Linie einplanen, umsortieren, terminieren."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Equipment, JobOrder, JobResponse
from app.domain.enums import EquipmentType, JobOrderStatus
from app.domain.feinplanung import (
    HORIZONT,
    PLANBAR,
    Arbeit,
    Plan,
    ensure_planbar,
    ensure_reihenfolge,
    terminieren,
)
from app.domain.oee import Schicht, schichtfenster
from app.domain.permissions import Principal
from app.services.auftraege import ZUORDENBAR, AuftragUebersicht, _uebersicht_query
from app.services.common import Sessionmaker, check_version, record_event, write
from app.services.errors import ConflictError, InvalidReferenceError, NotFoundError

AKTIV = frozenset({JobOrderStatus.LAUFEND, JobOrderStatus.UNTERBROCHEN})
_PLANBAR = [s.value for s in PLANBAR]
_AKTIV = [s.value for s in AKTIV]


@dataclass(frozen=True, slots=True)
class Karte:
    uebersicht: AuftragUebersicht
    istmenge: Decimal
    plan: Plan | None
    """Terminierung; ``None`` bei nicht eingeplanten Aufträgen."""


@dataclass(frozen=True, slots=True)
class LinienPlan:
    linie: Equipment
    aktiv: Karte | None
    """Laufender oder unterbrochener Auftrag – steht fest vorn."""
    warteschlange: list[Karte]


@dataclass(frozen=True, slots=True)
class Leitstand:
    jetzt: datetime
    linien: list[LinienPlan]
    nicht_eingeplant: list[Karte]


def _fenster(
    schichten: Sequence[Schicht], zone: ZoneInfo, ab: datetime
) -> list[tuple[datetime, datetime]]:
    bis = ab + HORIZONT
    if not schichten:  # ohne Schichtmodell wird rund um die Uhr produziert
        return [(ab, bis)]
    return [(f.beginn, f.ende) for f in schichtfenster(schichten, zone, ab, bis)]


def _arbeit(u: AuftragUebersicht, istmenge: Decimal) -> Arbeit:
    return Arbeit(
        id=u.auftrag.id,
        restmenge=max(u.auftrag.sollmenge - istmenge, Decimal(0)),
        leistung_je_h=u.rezeptur.ideal_leistung_je_h,
        termin=u.auftrag.termin,
    )


async def _laden(session: AsyncSession, schichten: Sequence[Schicht], zone: ZoneInfo) -> Leitstand:
    jetzt: datetime = (await session.execute(select(func.now()))).scalar_one()
    rows = [
        AuftragUebersicht(*row)
        for row in await session.execute(
            _uebersicht_query()
            .where(JobOrder.status.in_([*_PLANBAR, *_AKTIV]))
            .order_by(
                JobOrder.reihenfolge.asc().nulls_last(),
                JobOrder.termin.asc().nulls_last(),
                JobOrder.erp_nr,
            )
        )
    ]
    ist = dict(
        (
            await session.execute(
                select(JobResponse.job_order_id, JobResponse.istmenge).where(
                    JobResponse.job_order_id.in_(
                        [u.auftrag.id for u in rows if u.auftrag.status in _AKTIV]
                    )
                )
            )
        ).all()
    )
    belegt = {u.auftrag.equipment_id for u in rows if u.auftrag.equipment_id}
    linien = list(
        await session.scalars(
            select(Equipment)
            .where(
                Equipment.typ.in_(ZUORDENBAR),
                or_(
                    (Equipment.typ == EquipmentType.LINIE.value) & Equipment.aktiv,
                    Equipment.id.in_(belegt),
                ),
            )
            .order_by(Equipment.uns_pfad)
        )
    )
    fenster = _fenster(schichten, zone, jetzt)
    plaene: list[LinienPlan] = []
    for linie in linien:
        eigene = [u for u in rows if u.auftrag.equipment_id == linie.id]
        aktiv = next((u for u in eigene if u.auftrag.status in _AKTIV), None)
        wartend = [u for u in eigene if u.auftrag.status in _PLANBAR]
        folge = ([aktiv] if aktiv else []) + wartend
        terminiert = terminieren(
            [_arbeit(u, ist.get(u.auftrag.id, Decimal(0))) for u in folge], fenster, jetzt
        )
        karten = [
            Karte(u, ist.get(u.auftrag.id, Decimal(0)), p)
            for u, p in zip(folge, terminiert, strict=True)
        ]
        plaene.append(
            LinienPlan(linie, karten[0] if aktiv else None, karten[1:] if aktiv else karten)
        )
    offen = [
        Karte(u, Decimal(0), None)
        for u in rows
        if u.auftrag.equipment_id is None and u.auftrag.status in _PLANBAR
    ]
    return Leitstand(jetzt, plaene, offen)


async def leitstand(sm: Sessionmaker, *, schichten: Sequence[Schicht], zone: ZoneInfo) -> Leitstand:
    async with sm() as session:
        return await _laden(session, schichten, zone)


async def reihenfolge_setzen(
    sm: Sessionmaker,
    principal: Principal,
    linie_id: uuid.UUID,
    auftraege: Sequence[tuple[uuid.UUID, int]],
) -> None:
    """Komplette Warteschlange einer Linie festlegen (Auftrag-ID, gelesene Version).

    Aufträge anderer Linien oder ohne Linie werden dabei auf diese Linie verschoben. Fehlt ein
    eingeplanter Auftrag der Linie in der Liste, war die Ansicht veraltet (409).
    """
    ids = [i for i, _ in auftraege]
    ensure_reihenfolge(ids)
    async with write(sm, principal) as session:
        linie = await session.get(Equipment, linie_id)
        if linie is None or linie.typ not in ZUORDENBAR:
            raise InvalidReferenceError("Eingeplant wird nur auf Linien oder Maschinen")
        gefunden = {
            jo.id: jo
            for jo in await session.scalars(
                select(JobOrder)
                .where(
                    or_(
                        JobOrder.id.in_(ids),
                        (JobOrder.equipment_id == linie.id) & JobOrder.status.in_(_PLANBAR),
                    )
                )
                .with_for_update()
            )
        }
        if fehlend := [jo.erp_nr for jo in gefunden.values() if jo.id not in ids]:
            raise ConflictError(
                f"Auftrag {', '.join(sorted(fehlend))} fehlt in der Reihenfolge – "
                "Leitstand neu laden"
            )
        for nr, (auftrag_id, version) in enumerate(auftraege, 1):
            auftrag = gefunden.get(auftrag_id)
            if auftrag is None:
                raise NotFoundError("Auftrag", auftrag_id)
            check_version(auftrag, version)
            ensure_planbar(auftrag.erp_nr, JobOrderStatus(auftrag.status))
            if auftrag.equipment_id == linie.id and auftrag.reihenfolge == nr:
                continue
            vorher = auftrag.equipment_id
            auftrag.equipment_id, auftrag.reihenfolge = linie.id, nr
            await session.flush()
            await record_event(
                session,
                principal,
                "auftrag.eingeplant",
                {
                    "erp_nr": auftrag.erp_nr,
                    "linie": linie.uns_pfad,
                    "reihenfolge": nr,
                    "verschoben": vorher != linie.id,
                },
                job_order_id=auftrag.id,
                equipment_id=linie.id,
            )


async def ausplanen(
    sm: Sessionmaker, principal: Principal, auftrag_id: uuid.UUID, expected_version: int
) -> None:
    """Auftrag aus der Warteschlange seiner Linie nehmen (wieder „nicht eingeplant“)."""
    async with write(sm, principal) as session:
        auftrag = await session.get(JobOrder, auftrag_id, with_for_update=True)
        if auftrag is None:
            raise NotFoundError("Auftrag", auftrag_id)
        check_version(auftrag, expected_version)
        ensure_planbar(auftrag.erp_nr, JobOrderStatus(auftrag.status))
        if auftrag.equipment_id is None and auftrag.reihenfolge is None:
            return
        vorher = auftrag.equipment_id
        auftrag.equipment_id, auftrag.reihenfolge = None, None
        await session.flush()
        await record_event(
            session,
            principal,
            "auftrag.ausgeplant",
            {"erp_nr": auftrag.erp_nr},
            job_order_id=auftrag.id,
            equipment_id=vorher,
        )
