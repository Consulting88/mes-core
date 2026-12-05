# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Anwendungsfälle: Störmeldungen melden, annehmen, als behoben melden."""

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Equipment, JobOrder, Stillstand, Stillstandsgrund, Stoermeldung
from app.domain.enums import EquipmentType, JobOrderStatus, StoerungStatus
from app.domain.permissions import Principal
from app.domain.stoerung import ensure_behebung, ensure_meldung, ensure_uebergang, nummer
from app.services.auftraege import ZUORDENBAR
from app.services.common import (
    Sessionmaker,
    check_version,
    naechste_nummer,
    record_event,
    write,
)
from app.services.errors import ConflictError, InvalidReferenceError, NotFoundError

_NUMMERN_SPERRE = "mes.stoermeldung.nummer"
_AKTIV = [JobOrderStatus.LAUFEND.value, JobOrderStatus.UNTERBROCHEN.value]


@dataclass(frozen=True, slots=True)
class StoerungAnsicht:
    meldung: Stoermeldung
    equipment: Equipment
    erp_nr: str | None
    stillstand: Stillstand | None
    grund: Stillstandsgrund | None

    @property
    def nummer(self) -> str:
        return nummer(self.meldung.jahr, self.meldung.lfd)


def _query() -> Any:
    return (
        select(Stoermeldung, Equipment, JobOrder.erp_nr, Stillstand, Stillstandsgrund)
        .join(Equipment, Equipment.id == Stoermeldung.equipment_id)
        .outerjoin(JobOrder, JobOrder.id == Stoermeldung.job_order_id)
        .outerjoin(Stillstand, Stillstand.id == Stoermeldung.stillstand_id)
        .outerjoin(Stillstandsgrund, Stillstandsgrund.id == Stillstand.grund_id)
    )


async def _ansicht(session: AsyncSession, meldung_id: uuid.UUID) -> StoerungAnsicht:
    row = (await session.execute(_query().where(Stoermeldung.id == meldung_id))).first()
    if row is None:
        raise NotFoundError("Störmeldung", meldung_id)
    return StoerungAnsicht(*row)


async def _linie(session: AsyncSession, equipment: Equipment) -> Equipment:
    """Stillstände und Aufträge laufen auf der Linie – bei einer Maschine auf ihrer Linie."""
    if equipment.typ == EquipmentType.MASCHINE.value and equipment.parent_id:
        eltern = await session.get(Equipment, equipment.parent_id)
        if eltern is not None and eltern.typ == EquipmentType.LINIE.value:
            return eltern
    return equipment


async def melden(
    sm: Sessionmaker,
    principal: Principal,
    *,
    meldung_id: uuid.UUID,
    equipment_id: uuid.UUID,
    titel: str,
    beschreibung: str,
) -> StoerungAnsicht:
    """Störung melden (idempotent über ``meldung_id``); verknüpft offenen Stillstand und
    aktiven Auftrag der Linie."""
    ensure_meldung(titel)
    async with write(sm, principal) as session:
        vorhanden = await session.get(Stoermeldung, meldung_id)
        if vorhanden is not None:
            if vorhanden.equipment_id != equipment_id or vorhanden.titel != titel.strip():
                raise ConflictError(
                    "Diese Meldungs-ID wurde bereits für eine andere Störung verwendet"
                )
            return await _ansicht(session, meldung_id)
        equipment = await session.get(Equipment, equipment_id)
        if equipment is None or equipment.typ not in ZUORDENBAR:
            raise InvalidReferenceError("Störungen werden an Linien oder Maschinen gemeldet")
        linie = await _linie(session, equipment)
        stillstand = await session.scalar(
            select(Stillstand).where(Stillstand.equipment_id == linie.id, Stillstand.ende.is_(None))
        )
        auftrag = await session.scalar(
            select(JobOrder).where(
                or_(JobOrder.equipment_id == linie.id, JobOrder.equipment_id == equipment.id),
                JobOrder.status.in_(_AKTIV),
            )
        )
        jahr, lfd = await naechste_nummer(session, Stoermeldung, _NUMMERN_SPERRE)
        meldung = Stoermeldung(
            id=meldung_id,
            jahr=jahr,
            lfd=lfd,
            equipment_id=equipment.id,
            stillstand_id=stillstand.id if stillstand else None,
            job_order_id=auftrag.id if auftrag else None,
            titel=titel.strip(),
            beschreibung=beschreibung.strip(),
            status=StoerungStatus.OFFEN.value,
            gemeldet_von=principal.username,
        )
        session.add(meldung)
        await session.flush()
        await record_event(
            session,
            principal,
            "stoerung.gemeldet",
            {
                "id": meldung.id,
                "nummer": nummer(jahr, lfd),
                "titel": meldung.titel,
                "equipment": equipment.uns_pfad,
                "stillstand": meldung.stillstand_id,
            },
            equipment_id=equipment.id,
            job_order_id=meldung.job_order_id,
        )
        return await _ansicht(session, meldung.id)


async def _gesperrt(session: AsyncSession, meldung_id: uuid.UUID, version: int) -> Stoermeldung:
    meldung = await session.get(Stoermeldung, meldung_id, with_for_update=True)
    if meldung is None:
        raise NotFoundError("Störmeldung", meldung_id)
    check_version(meldung, version)
    return meldung


async def annehmen(
    sm: Sessionmaker, principal: Principal, meldung_id: uuid.UUID, version: int
) -> StoerungAnsicht:
    async with write(sm, principal) as session:
        m = await _gesperrt(session, meldung_id, version)
        ensure_uebergang(StoerungStatus(m.status), StoerungStatus.IN_ARBEIT)
        m.status = StoerungStatus.IN_ARBEIT.value
        m.angenommen_von = principal.username
        m.angenommen_am = func.now()
        await session.flush()
        await session.refresh(m)
        await record_event(
            session,
            principal,
            "stoerung.angenommen",
            {"id": m.id, "nummer": nummer(m.jahr, m.lfd)},
            equipment_id=m.equipment_id,
            job_order_id=m.job_order_id,
        )
        return await _ansicht(session, m.id)


async def beheben(
    sm: Sessionmaker, principal: Principal, meldung_id: uuid.UUID, version: int, *, massnahme: str
) -> StoerungAnsicht:
    async with write(sm, principal) as session:
        m = await _gesperrt(session, meldung_id, version)
        ensure_behebung(StoerungStatus(m.status), massnahme)
        m.status = StoerungStatus.BEHOBEN.value
        m.massnahme = massnahme.strip()
        m.behoben_von = principal.username
        m.behoben_am = func.now()
        await session.flush()
        await session.refresh(m)
        await record_event(
            session,
            principal,
            "stoerung.behoben",
            {"id": m.id, "nummer": nummer(m.jahr, m.lfd), "massnahme": m.massnahme},
            equipment_id=m.equipment_id,
            job_order_id=m.job_order_id,
        )
        return await _ansicht(session, m.id)


async def get_meldung(sm: Sessionmaker, meldung_id: uuid.UUID) -> StoerungAnsicht:
    async with sm() as session:
        return await _ansicht(session, meldung_id)


async def list_meldungen(
    sm: Sessionmaker,
    *,
    offen: bool = False,
    equipment_id: uuid.UUID | None = None,
    limit: int,
    offset: int,
) -> tuple[list[StoerungAnsicht], int]:
    """Neueste zuerst; ``offen`` = offen und in Arbeit, ``equipment_id`` mit Untergeordneten."""
    async with sm() as session:
        bedingungen: list[Any] = []
        if offen:
            bedingungen.append(Stoermeldung.status != StoerungStatus.BEHOBEN.value)
        if equipment_id:
            wurzel = await session.get(Equipment, equipment_id)
            if wurzel is None:
                raise NotFoundError("Equipment", equipment_id)
            bedingungen.append(
                or_(
                    Equipment.id == wurzel.id,
                    Equipment.uns_pfad.startswith(f"{wurzel.uns_pfad}/", autoescape=True),
                )
            )
        total = await session.scalar(
            select(func.count())
            .select_from(Stoermeldung)
            .join(Equipment, Equipment.id == Stoermeldung.equipment_id)
            .where(*bedingungen)
        )
        rows = await session.execute(
            _query()
            .where(*bedingungen)
            .order_by(
                Stoermeldung.erstellt_am.desc(), Stoermeldung.jahr.desc(), Stoermeldung.lfd.desc()
            )
            .limit(limit)
            .offset(offset)
        )
        return [StoerungAnsicht(*r) for r in rows], int(total or 0)
