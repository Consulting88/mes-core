# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Instandhaltung: Störmeldungen melden, annehmen, als behoben melden."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app.api.common import READ_RESPONSES, WRITE_RESPONSES, IfMatch, Limit, Offset, Page, set_etag
from app.api.deps import Sessionmaker
from app.api.security import require
from app.domain.enums import EquipmentType, StoerungStatus
from app.domain.permissions import Permission, Principal
from app.domain.stoerung import MAX_TITEL
from app.services import stoerungen as service

router = APIRouter(prefix="/api/v1/stoermeldungen", tags=["instandhaltung: störmeldungen"])

Leser = Annotated[Principal, Depends(require(Permission.LESEN))]
Melder = Annotated[Principal, Depends(require(Permission.STOERUNG_MELDEN))]
Bearbeiter = Annotated[Principal, Depends(require(Permission.STOERUNG_BEARBEITEN))]
MeldungId = Annotated[uuid.UUID, Path(description="ID der Störmeldung")]


class StoermeldungIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: uuid.UUID = Field(description="Vom Client erzeugt – Wiederholungen melden nicht doppelt")
    equipment_id: uuid.UUID = Field(description="Linie oder Maschine")
    titel: str = Field(min_length=1, max_length=MAX_TITEL, examples=["Förderband steht"])
    beschreibung: str = Field("", max_length=4000)


class Behebung(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    massnahme: str = Field(min_length=1, max_length=4000, examples=["Sicherung getauscht"])


class StoermeldungOut(BaseModel):
    id: uuid.UUID
    nummer: str = Field(examples=["STM-2026-0012"])
    equipment_id: uuid.UUID
    equipment: str
    equipment_typ: EquipmentType
    uns_pfad: str
    titel: str
    beschreibung: str
    status: StoerungStatus
    job_order_id: uuid.UUID | None
    erp_nr: str | None
    stillstand_id: uuid.UUID | None
    stillstand_grund: str | None = Field(description="Grund des verknüpften Stillstands")
    stillstand_beginn: datetime | None
    stillstand_ende: datetime | None
    gemeldet_von: str
    erstellt_am: datetime
    angenommen_von: str | None
    angenommen_am: datetime | None
    behoben_von: str | None
    behoben_am: datetime | None
    massnahme: str
    version: int


def _out(v: service.StoerungAnsicht) -> StoermeldungOut:
    m, e, st = v.meldung, v.equipment, v.stillstand
    return StoermeldungOut(
        id=m.id,
        nummer=v.nummer,
        equipment_id=e.id,
        equipment=e.bezeichnung,
        equipment_typ=EquipmentType(e.typ),
        uns_pfad=e.uns_pfad,
        titel=m.titel,
        beschreibung=m.beschreibung,
        status=StoerungStatus(m.status),
        job_order_id=m.job_order_id,
        erp_nr=v.erp_nr,
        stillstand_id=m.stillstand_id,
        stillstand_grund=v.grund.bezeichnung if v.grund else None,
        stillstand_beginn=st.beginn if st else None,
        stillstand_ende=st.ende if st else None,
        gemeldet_von=m.gemeldet_von,
        erstellt_am=m.erstellt_am,
        angenommen_von=m.angenommen_von,
        angenommen_am=m.angenommen_am,
        behoben_von=m.behoben_von,
        behoben_am=m.behoben_am,
        massnahme=m.massnahme,
        version=m.version,
    )


@router.get("", summary="Störmeldungen (neueste zuerst)", responses=READ_RESPONSES)
async def list_meldungen(
    _: Leser,
    sessionmaker: Sessionmaker,
    offen: Annotated[bool, Query(description="Nur offene und in Arbeit")] = False,
    equipment_id: Annotated[
        uuid.UUID | None, Query(description="Linie/Maschine einschließlich Untergeordneter")
    ] = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> Page[StoermeldungOut]:
    items, total = await service.list_meldungen(
        sessionmaker, offen=offen, equipment_id=equipment_id, limit=limit, offset=offset
    )
    return Page(items=[_out(v) for v in items], total=total, limit=limit, offset=offset)


@router.get("/{meldung_id}", summary="Störmeldung lesen", responses=READ_RESPONSES)
async def get_meldung(
    meldung_id: MeldungId, _: Leser, sessionmaker: Sessionmaker, response: Response
) -> StoermeldungOut:
    v = await service.get_meldung(sessionmaker, meldung_id)
    set_etag(response, v.meldung.version)
    return _out(v)


@router.post(
    "",
    summary="Störung melden",
    description="Idempotent über die ID. Verknüpft den offenen Stillstand und den aktiven "
    "Auftrag der Linie (bei einer Maschine: ihrer Linie).",
    status_code=status.HTTP_201_CREATED,
    responses=WRITE_RESPONSES,
)
async def melden(
    body: StoermeldungIn, principal: Melder, sessionmaker: Sessionmaker, response: Response
) -> StoermeldungOut:
    v = await service.melden(
        sessionmaker,
        principal,
        meldung_id=body.id,
        equipment_id=body.equipment_id,
        titel=body.titel,
        beschreibung=body.beschreibung,
    )
    set_etag(response, v.meldung.version)
    return _out(v)


@router.post(
    "/{meldung_id}/annahme",
    summary="Störung annehmen (in Arbeit)",
    responses=WRITE_RESPONSES,
)
async def annehmen(
    meldung_id: MeldungId,
    version: IfMatch,
    principal: Bearbeiter,
    sessionmaker: Sessionmaker,
    response: Response,
) -> StoermeldungOut:
    v = await service.annehmen(sessionmaker, principal, meldung_id, version)
    set_etag(response, v.meldung.version)
    return _out(v)


@router.post(
    "/{meldung_id}/behebung",
    summary="Störung als behoben melden",
    description="Mit der Maßnahme; danach unveränderlich. Den Stillstand beendet der Werker am "
    "Terminal.",
    responses=WRITE_RESPONSES,
)
async def beheben(
    meldung_id: MeldungId,
    body: Behebung,
    version: IfMatch,
    principal: Bearbeiter,
    sessionmaker: Sessionmaker,
    response: Response,
) -> StoermeldungOut:
    v = await service.beheben(
        sessionmaker, principal, meldung_id, version, massnahme=body.massnahme
    )
    set_etag(response, v.meldung.version)
    return _out(v)
