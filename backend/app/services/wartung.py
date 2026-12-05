# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Anwendungsfälle: Wartungspläne pflegen, Fälligkeit berechnen, Wartungen quittieren."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Equipment, Wartung, Wartungsplan
from app.domain import oee as oee_domain
from app.domain.enums import EquipmentType, Faelligkeit, IntervallArt
from app.domain.permissions import Principal
from app.domain.wartung import DRINGLICHKEIT, Stand, ensure_bezug, ensure_plan, stunden, tage
from app.services.auftraege import ZUORDENBAR
from app.services.common import Sessionmaker, check_version, record_event, write
from app.services.errors import ConflictError, InvalidReferenceError, NotFoundError
from app.services.oee import _rohdaten


@dataclass(frozen=True, slots=True)
class PlanAnsicht:
    plan: Wartungsplan
    equipment: Equipment
    stand: Stand


@dataclass(frozen=True, slots=True)
class PlanDaten:
    bezeichnung: str
    anweisung: str
    intervall_art: IntervallArt
    intervall: Decimal
    vorwarnung: Decimal


async def _jetzt(session: AsyncSession) -> datetime:
    return (await session.execute(select(func.now()))).scalar_one()


async def _zaehlbasis(
    session: AsyncSession, equipment: Sequence[Equipment]
) -> dict[uuid.UUID, list[uuid.UUID]]:
    """Wessen Aufträge, Buchungen und Stillstände zählen: die Linie selbst; bei einer Maschine
    zusätzlich ihre Linie (Aufträge und Stillstände laufen meist auf der Linie)."""
    eltern = {
        e.id: e
        for e in await session.scalars(
            select(Equipment).where(
                Equipment.id.in_([e.parent_id for e in equipment if e.parent_id]),
                Equipment.typ == EquipmentType.LINIE.value,
            )
        )
    }
    return {
        e.id: [e.id, *([e.parent_id] if e.parent_id and e.parent_id in eltern else [])]
        for e in equipment
    }


async def _staende(
    session: AsyncSession, zeilen: Sequence[tuple[Wartungsplan, Equipment]], jetzt: datetime
) -> dict[uuid.UUID, Decimal | None]:
    staende: dict[uuid.UUID, Decimal | None] = {}
    zaehler = [(p, e) for p, e in zeilen if p.intervall_art != IntervallArt.TAGE.value]
    for p, _ in zeilen:
        if p.intervall_art == IntervallArt.TAGE.value:
            staende[p.id] = tage(p.bezug, jetzt)
    if not zaehler:
        return staende
    basis = await _zaehlbasis(session, [e for _, e in zaehler])
    ids = sorted({i for liste in basis.values() for i in liste})
    roh = await _rohdaten(session, ids, min(p.bezug for p, _ in zaehler), jetzt)
    for p, e in zaehler:
        teile = [roh[i] for i in basis[e.id]]
        k = oee_domain.kennzahlen(
            p.bezug,
            jetzt,
            jetzt,
            [b for t in teile for b in t.belegungen],
            [s for t in teile for s in t.stillstaende],
            [b for t in teile for b in t.buchungen],
        )
        staende[p.id] = (
            stunden(k.laufzeit_s)
            if p.intervall_art == IntervallArt.BETRIEBSSTUNDEN.value
            else k.gutmenge + k.ausschuss
        )
    return staende


def _stand(plan: Wartungsplan, wert: Decimal | None) -> Stand:
    return Stand(
        IntervallArt(plan.intervall_art), wert, plan.intervall, plan.vorwarnung, plan.bezug
    )


async def _ansichten(
    session: AsyncSession, zeilen: Sequence[tuple[Wartungsplan, Equipment]]
) -> list[PlanAnsicht]:
    staende = await _staende(session, zeilen, await _jetzt(session))
    return [PlanAnsicht(p, e, _stand(p, staende.get(p.id))) for p, e in zeilen]


async def _ansicht(session: AsyncSession, plan_id: uuid.UUID) -> PlanAnsicht:
    row = (
        await session.execute(
            select(Wartungsplan, Equipment)
            .join(Equipment, Equipment.id == Wartungsplan.equipment_id)
            .where(Wartungsplan.id == plan_id)
        )
    ).first()
    if row is None:
        raise NotFoundError("Wartungsplan", plan_id)
    return (await _ansichten(session, [(row[0], row[1])]))[0]


def _sortierung(a: PlanAnsicht) -> tuple[int, Decimal, str, str]:
    f = a.stand.faelligkeit
    anteil = a.stand.rest / a.plan.intervall if a.stand.rest is not None else Decimal(1)
    return (
        DRINGLICHKEIT[f] if f else len(DRINGLICHKEIT),
        anteil,
        a.equipment.uns_pfad,
        a.plan.bezeichnung,
    )


async def list_plaene(
    sm: Sessionmaker,
    *,
    equipment_id: uuid.UUID | None = None,
    faelligkeit: Sequence[Faelligkeit] = (),
    nur_aktive: bool = True,
) -> list[PlanAnsicht]:
    """Fälligkeitsliste, Dringendes zuerst. ``equipment_id`` schließt Untergeordnete ein."""
    async with sm() as session:
        query = select(Wartungsplan, Equipment).join(
            Equipment, Equipment.id == Wartungsplan.equipment_id
        )
        if equipment_id:
            wurzel = await session.get(Equipment, equipment_id)
            if wurzel is None:
                raise NotFoundError("Equipment", equipment_id)
            query = query.where(
                or_(
                    Equipment.id == wurzel.id,
                    Equipment.uns_pfad.startswith(f"{wurzel.uns_pfad}/", autoescape=True),
                )
            )
        if nur_aktive:
            query = query.where(Wartungsplan.aktiv)
        zeilen = [(p, e) for p, e in await session.execute(query)]
        ansichten = await _ansichten(session, zeilen)
    if faelligkeit:
        ansichten = [a for a in ansichten if a.stand.faelligkeit in faelligkeit]
    return sorted(ansichten, key=_sortierung)


async def get_plan(sm: Sessionmaker, plan_id: uuid.UUID) -> PlanAnsicht:
    async with sm() as session:
        return await _ansicht(session, plan_id)


async def _equipment(session: AsyncSession, equipment_id: uuid.UUID) -> Equipment:
    equipment = await session.get(Equipment, equipment_id)
    if equipment is None or equipment.typ not in ZUORDENBAR:
        raise InvalidReferenceError("Wartungspläne gibt es nur für Linien und Maschinen")
    return equipment


async def anlegen(
    sm: Sessionmaker,
    principal: Principal,
    *,
    equipment_id: uuid.UUID,
    daten: PlanDaten,
    letzte_wartung: datetime | None,
) -> PlanAnsicht:
    ensure_plan(daten.bezeichnung, daten.intervall, daten.vorwarnung)
    async with write(sm, principal) as session:
        await _equipment(session, equipment_id)
        jetzt = await _jetzt(session)
        if letzte_wartung is not None:
            ensure_bezug(letzte_wartung, jetzt)
        plan = Wartungsplan(
            equipment_id=equipment_id,
            bezeichnung=daten.bezeichnung.strip(),
            anweisung=daten.anweisung.strip(),
            intervall_art=daten.intervall_art.value,
            intervall=daten.intervall,
            vorwarnung=daten.vorwarnung,
            bezug=letzte_wartung or jetzt,
        )
        session.add(plan)
        await session.flush()
        return await _ansicht(session, plan.id)


async def aendern(
    sm: Sessionmaker,
    principal: Principal,
    plan_id: uuid.UUID,
    expected_version: int,
    *,
    daten: PlanDaten,
    aktiv: bool,
) -> PlanAnsicht:
    """Plan ändern; der Bezugszeitpunkt (letzte Wartung) bleibt."""
    ensure_plan(daten.bezeichnung, daten.intervall, daten.vorwarnung)
    async with write(sm, principal) as session:
        plan = await session.get(Wartungsplan, plan_id, with_for_update=True)
        if plan is None:
            raise NotFoundError("Wartungsplan", plan_id)
        check_version(plan, expected_version)
        plan.bezeichnung = daten.bezeichnung.strip()
        plan.anweisung = daten.anweisung.strip()
        plan.intervall_art = daten.intervall_art.value
        plan.intervall = daten.intervall
        plan.vorwarnung = daten.vorwarnung
        plan.aktiv = aktiv
        await session.flush()
        return await _ansicht(session, plan.id)


async def durchfuehren(
    sm: Sessionmaker,
    principal: Principal,
    plan_id: uuid.UUID,
    *,
    wartung_id: uuid.UUID,
    kommentar: str,
) -> tuple[Wartung, PlanAnsicht]:
    """Wartung quittieren (idempotent über ``wartung_id``); das Intervall beginnt neu."""
    async with write(sm, principal) as session:
        vorhanden = await session.get(Wartung, wartung_id)
        if vorhanden is not None:
            if vorhanden.wartungsplan_id != plan_id:
                raise ConflictError("Diese Wartungs-ID gehört zu einem anderen Plan")
            return vorhanden, await _ansicht(session, plan_id)
        row = (
            await session.execute(
                select(Wartungsplan, Equipment)
                .join(Equipment, Equipment.id == Wartungsplan.equipment_id)
                .where(Wartungsplan.id == plan_id)
                .with_for_update(of=Wartungsplan)
            )
        ).first()
        if row is None:
            raise NotFoundError("Wartungsplan", plan_id)
        plan, equipment = row
        jetzt = await _jetzt(session)
        stand = _stand(plan, (await _staende(session, [(plan, equipment)], jetzt))[plan.id])
        wartung = Wartung(
            id=wartung_id,
            wartungsplan_id=plan.id,
            zeitpunkt=jetzt,
            benutzer=principal.username,
            kommentar=kommentar.strip(),
            stand=stand.stand,
            faelligkeit=stand.faelligkeit.value if stand.faelligkeit else None,
        )
        session.add(wartung)
        plan.bezug = jetzt
        await session.flush()
        await record_event(
            session,
            principal,
            "wartung.durchgefuehrt",
            {
                "wartungsplan_id": plan.id,
                "bezeichnung": plan.bezeichnung,
                "equipment": equipment.uns_pfad,
                "intervall_art": plan.intervall_art,
                "stand": stand.stand,
                "faelligkeit": wartung.faelligkeit,
            },
            equipment_id=equipment.id,
        )
        return wartung, await _ansicht(session, plan.id)


async def historie(
    sm: Sessionmaker, plan_id: uuid.UUID, *, limit: int, offset: int
) -> tuple[list[Wartung], int]:
    async with sm() as session:
        if await session.get(Wartungsplan, plan_id) is None:
            raise NotFoundError("Wartungsplan", plan_id)
        bedingung = Wartung.wartungsplan_id == plan_id
        total = await session.scalar(select(func.count()).select_from(Wartung).where(bedingung))
        rows = await session.scalars(
            select(Wartung)
            .where(bedingung)
            .order_by(Wartung.zeitpunkt.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(rows), int(total or 0)
