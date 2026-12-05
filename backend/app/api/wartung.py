# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Instandhaltung: Wartungspläne mit Fälligkeit, Wartungen quittieren."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Response, status
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from app.api.common import (
    READ_RESPONSES,
    WRITE_RESPONSES,
    IfMatch,
    Limit,
    Menge,
    Offset,
    Page,
    set_etag,
)
from app.api.deps import Sessionmaker
from app.api.security import require
from app.db.models import Wartung
from app.domain.enums import EquipmentType, Faelligkeit, IntervallArt
from app.domain.permissions import Permission, Principal
from app.domain.wartung import MAX_BEZEICHNUNG
from app.services import wartung as service

router = APIRouter(prefix="/api/v1/wartungsplaene", tags=["instandhaltung: wartung"])

Leser = Annotated[Principal, Depends(require(Permission.LESEN))]
Planer = Annotated[Principal, Depends(require(Permission.WARTUNG_PLANEN))]
Durchfuehrer = Annotated[Principal, Depends(require(Permission.WARTUNG_DURCHFUEHREN))]
PlanId = Annotated[uuid.UUID, Path(description="ID des Wartungsplans")]
Wert = Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=3)]


class WartungsplanDaten(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    bezeichnung: str = Field(min_length=1, max_length=MAX_BEZEICHNUNG, examples=["Ölwechsel"])
    anweisung: str = Field("", max_length=4000, description="Was zu tun ist (Arbeitsanweisung)")
    intervall_art: IntervallArt
    intervall: Wert = Field(description="In Tagen, Betriebsstunden bzw. Stück/kg")
    vorwarnung: Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=3)] = Field(
        Decimal(0), description="So viel vor dem Intervallende gilt der Plan als bald fällig"
    )


class WartungsplanAnlage(WartungsplanDaten):
    equipment_id: uuid.UUID = Field(description="Linie oder Maschine")
    letzte_wartung: AwareDatetime | None = Field(
        None, description="Ab hier zählt das erste Intervall (Standard: jetzt)"
    )


class WartungsplanAenderung(WartungsplanDaten):
    aktiv: bool = True


class WartungsplanOut(BaseModel):
    id: uuid.UUID
    equipment_id: uuid.UUID
    equipment: str = Field(description="Bezeichnung der Linie bzw. Maschine")
    equipment_typ: EquipmentType
    uns_pfad: str
    bezeichnung: str
    anweisung: str
    intervall_art: IntervallArt
    intervall: Menge
    vorwarnung: Menge
    aktiv: bool
    letzte_wartung: datetime = Field(description="Beginn des laufenden Intervalls")
    stand: Menge | None = Field(description="Seit der letzten Wartung (Tage, Stunden, Menge)")
    rest: Menge | None = Field(description="Bis zum Intervallende; negativ = darüber hinaus")
    faelligkeit: Faelligkeit | None
    faellig_am: datetime | None = Field(description="Nur bei Intervallen nach Tagen")
    version: int


class WartungDurchfuehrung(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: uuid.UUID = Field(description="Vom Client erzeugt – Wiederholungen zählen nicht doppelt")
    kommentar: str = Field("", max_length=4000)


class WartungOut(BaseModel):
    id: uuid.UUID
    wartungsplan_id: uuid.UUID
    zeitpunkt: datetime
    benutzer: str
    kommentar: str
    stand: Menge | None
    faelligkeit: Faelligkeit | None


class DurchfuehrungOut(BaseModel):
    wartung: WartungOut
    plan: WartungsplanOut


def _plan(a: service.PlanAnsicht) -> WartungsplanOut:
    p, e, s = a.plan, a.equipment, a.stand
    return WartungsplanOut(
        id=p.id,
        equipment_id=e.id,
        equipment=e.bezeichnung,
        equipment_typ=EquipmentType(e.typ),
        uns_pfad=e.uns_pfad,
        bezeichnung=p.bezeichnung,
        anweisung=p.anweisung,
        intervall_art=IntervallArt(p.intervall_art),
        intervall=p.intervall,
        vorwarnung=p.vorwarnung,
        aktiv=p.aktiv,
        letzte_wartung=p.bezug,
        stand=s.stand,
        rest=s.rest,
        faelligkeit=s.faelligkeit,
        faellig_am=s.faellig_am,
        version=p.version,
    )


def _wartung(w: Wartung) -> WartungOut:
    return WartungOut(
        id=w.id,
        wartungsplan_id=w.wartungsplan_id,
        zeitpunkt=w.zeitpunkt,
        benutzer=w.benutzer,
        kommentar=w.kommentar,
        stand=w.stand,
        faelligkeit=Faelligkeit(w.faelligkeit) if w.faelligkeit else None,
    )


def _daten(body: WartungsplanDaten) -> service.PlanDaten:
    return service.PlanDaten(
        bezeichnung=body.bezeichnung,
        anweisung=body.anweisung,
        intervall_art=body.intervall_art,
        intervall=body.intervall,
        vorwarnung=body.vorwarnung,
    )


@router.get(
    "",
    summary="Wartungspläne mit Fälligkeit (Dringendes zuerst)",
    description="Stand seit der letzten Wartung: Tage, Betriebsstunden (Laufzeit wie in der OEE) "
    "oder gebuchte Menge. Bei einer Maschine zählen auch Aufträge und Stillstände ihrer Linie.",
    responses=READ_RESPONSES,
)
async def list_plaene(
    _: Leser,
    sessionmaker: Sessionmaker,
    equipment_id: Annotated[
        uuid.UUID | None, Query(description="Linie/Maschine einschließlich Untergeordneter")
    ] = None,
    faelligkeit: Annotated[list[Faelligkeit] | None, Query()] = None,
    faellig: Annotated[bool, Query(description="Nur bald fällige, fällige, überfällige")] = False,
    inaktive: Annotated[bool, Query(description="Auch deaktivierte Pläne")] = False,
) -> list[WartungsplanOut]:
    filter_ = faelligkeit or []
    if faellig:
        filter_ = [Faelligkeit.BALD, Faelligkeit.FAELLIG, Faelligkeit.UEBERFAELLIG]
    plaene = await service.list_plaene(
        sessionmaker, equipment_id=equipment_id, faelligkeit=filter_, nur_aktive=not inaktive
    )
    return [_plan(a) for a in plaene]


@router.get("/{plan_id}", summary="Wartungsplan lesen", responses=READ_RESPONSES)
async def get_plan(
    plan_id: PlanId, _: Leser, sessionmaker: Sessionmaker, response: Response
) -> WartungsplanOut:
    a = await service.get_plan(sessionmaker, plan_id)
    set_etag(response, a.plan.version)
    return _plan(a)


@router.post(
    "",
    summary="Wartungsplan anlegen",
    status_code=status.HTTP_201_CREATED,
    responses=WRITE_RESPONSES,
)
async def anlegen(
    body: WartungsplanAnlage, principal: Planer, sessionmaker: Sessionmaker, response: Response
) -> WartungsplanOut:
    a = await service.anlegen(
        sessionmaker,
        principal,
        equipment_id=body.equipment_id,
        daten=_daten(body),
        letzte_wartung=body.letzte_wartung,
    )
    set_etag(response, a.plan.version)
    return _plan(a)


@router.put(
    "/{plan_id}",
    summary="Wartungsplan ändern",
    description="Die letzte Wartung (Beginn des Intervalls) bleibt unverändert.",
    responses=WRITE_RESPONSES,
)
async def aendern(
    plan_id: PlanId,
    body: WartungsplanAenderung,
    version: IfMatch,
    principal: Planer,
    sessionmaker: Sessionmaker,
    response: Response,
) -> WartungsplanOut:
    a = await service.aendern(
        sessionmaker, principal, plan_id, version, daten=_daten(body), aktiv=body.aktiv
    )
    set_etag(response, a.plan.version)
    return _plan(a)


@router.post(
    "/{plan_id}/durchfuehrungen",
    summary="Wartung quittieren",
    description="Hält Zeitpunkt, Benutzer, Stand und Fälligkeit fest; das Intervall beginnt neu. "
    "Idempotent über die ID.",
    status_code=status.HTTP_201_CREATED,
    responses=WRITE_RESPONSES,
)
async def durchfuehren(
    plan_id: PlanId,
    body: WartungDurchfuehrung,
    principal: Durchfuehrer,
    sessionmaker: Sessionmaker,
) -> DurchfuehrungOut:
    wartung, plan = await service.durchfuehren(
        sessionmaker, principal, plan_id, wartung_id=body.id, kommentar=body.kommentar
    )
    return DurchfuehrungOut(wartung=_wartung(wartung), plan=_plan(plan))


@router.get(
    "/{plan_id}/durchfuehrungen",
    summary="Durchgeführte Wartungen (neueste zuerst)",
    responses=READ_RESPONSES,
)
async def historie(
    plan_id: PlanId,
    _: Leser,
    sessionmaker: Sessionmaker,
    limit: Limit = 50,
    offset: Offset = 0,
) -> Page[WartungOut]:
    items, total = await service.historie(sessionmaker, plan_id, limit=limit, offset=offset)
    return Page(items=[_wartung(w) for w in items], total=total, limit=limit, offset=offset)
