# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Qualitätsmanagement: Abweichungen melden, bewerten, abschließen."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app.api.common import READ_RESPONSES, WRITE_RESPONSES, IfMatch, Limit, Offset, Page, set_etag
from app.api.deps import Sessionmaker
from app.api.security import require
from app.domain.abweichung import MAX_TITEL
from app.domain.enums import AbweichungsKlasse, AbweichungsQuelle, AbweichungsStatus
from app.domain.permissions import Permission, Principal
from app.services import abweichungen as service

router = APIRouter(prefix="/api/v1/abweichungen", tags=["qualität: abweichungen"])

Leser = Annotated[Principal, Depends(require(Permission.LESEN))]
Melder = Annotated[Principal, Depends(require(Permission.ABWEICHUNG_MELDEN))]
Bearbeiter = Annotated[Principal, Depends(require(Permission.ABWEICHUNG_BEARBEITEN))]
AbweichungId = Annotated[uuid.UUID, Path(description="ID der Abweichung")]
Text = Annotated[str, Field(max_length=4000)]


class AbweichungMeldung(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: uuid.UUID = Field(description="Vom Client erzeugt – Wiederholungen melden nicht doppelt")
    titel: str = Field(min_length=1, max_length=MAX_TITEL, examples=["Mischer 2 verliert Öl"])
    beschreibung: Text = Field(min_length=1, examples=["Tropfen an der Wellendichtung"])
    job_order_id: uuid.UUID | None = Field(None, description="Betroffener Auftrag")
    lot_id: uuid.UUID | None = Field(None, description="Betroffene Charge")
    equipment_id: uuid.UUID | None = Field(
        None, description="Betroffene Linie/Maschine (Standard: Linie des Auftrags)"
    )


class AbweichungBewertung(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    klasse: AbweichungsKlasse | None = None
    ursache: Text | None = None
    massnahme: Text | None = None


class AbweichungAbschluss(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    klasse: AbweichungsKlasse
    ursache: Text = Field(min_length=1)
    massnahme: Text = Field(min_length=1)


class AbweichungOut(BaseModel):
    id: uuid.UUID
    nummer: str = Field(examples=["ABW-2026-0007"])
    titel: str
    beschreibung: str
    quelle: AbweichungsQuelle
    status: AbweichungsStatus
    klasse: AbweichungsKlasse | None
    job_order_id: uuid.UUID | None
    erp_nr: str | None
    lot_id: uuid.UUID | None
    chargennr: str | None
    equipment_id: uuid.UUID | None
    equipment: str | None = Field(description="Bezeichnung der Linie bzw. Maschine")
    pruefung_id: uuid.UUID | None
    schritt: int | None = Field(description="Quittierter Schritt (Quelle Sollwert)")
    gemeldet_von: str
    erstellt_am: datetime
    ursache: str
    massnahme: str
    abgeschlossen_von: str | None
    abgeschlossen_am: datetime | None
    version: int


def _out(v: service.AbweichungAnsicht) -> AbweichungOut:
    a = v.abweichung
    return AbweichungOut(
        id=a.id,
        nummer=v.nummer,
        titel=a.titel,
        beschreibung=a.beschreibung,
        quelle=AbweichungsQuelle(a.quelle),
        status=AbweichungsStatus(a.status),
        klasse=AbweichungsKlasse(a.klasse) if a.klasse else None,
        job_order_id=a.job_order_id,
        erp_nr=v.erp_nr,
        lot_id=a.lot_id,
        chargennr=v.chargennr,
        equipment_id=a.equipment_id,
        equipment=v.equipment,
        pruefung_id=a.pruefung_id,
        schritt=v.schritt,
        gemeldet_von=a.gemeldet_von,
        erstellt_am=a.erstellt_am,
        ursache=a.ursache,
        massnahme=a.massnahme,
        abgeschlossen_von=a.abgeschlossen_von,
        abgeschlossen_am=a.abgeschlossen_am,
        version=a.version,
    )


@router.get("", summary="Abweichungen (neueste zuerst)", responses=READ_RESPONSES)
async def list_abweichungen(
    _: Leser,
    sessionmaker: Sessionmaker,
    status: Annotated[
        list[AbweichungsStatus] | None, Query(description="Einer oder mehrere Status")
    ] = None,
    offen: Annotated[bool, Query(description="Nur offene und in Bearbeitung")] = False,
    klasse: AbweichungsKlasse | None = None,
    auftrag_id: uuid.UUID | None = None,
    charge_id: Annotated[
        uuid.UUID | None,
        Query(description="Charge – auch Abweichungen zum Auftrag einer Erzeugnis-Charge"),
    ] = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> Page[AbweichungOut]:
    items, total = await service.list_abweichungen(
        sessionmaker,
        status=[AbweichungsStatus.OFFEN, AbweichungsStatus.IN_BEARBEITUNG]
        if offen
        else status or (),
        klasse=klasse,
        job_order_id=auftrag_id,
        lot_id=charge_id,
        limit=limit,
        offset=offset,
    )
    return Page(items=[_out(v) for v in items], total=total, limit=limit, offset=offset)


@router.get("/{abweichung_id}", summary="Abweichung lesen", responses=READ_RESPONSES)
async def get_abweichung(
    abweichung_id: AbweichungId, _: Leser, sessionmaker: Sessionmaker, response: Response
) -> AbweichungOut:
    v = await service.get_abweichung(sessionmaker, abweichung_id)
    set_etag(response, v.abweichung.version)
    return _out(v)


@router.post(
    "",
    summary="Abweichung melden",
    description="Idempotent über die ID. Eine offene Abweichung zu einer Charge oder zum "
    "Auftrag einer Erzeugnis-Charge sperrt deren Freigabe.",
    status_code=status.HTTP_201_CREATED,
    responses=WRITE_RESPONSES,
)
async def melden(
    body: AbweichungMeldung, principal: Melder, sessionmaker: Sessionmaker, response: Response
) -> AbweichungOut:
    v = await service.melden(
        sessionmaker,
        principal,
        abweichung_id=body.id,
        titel=body.titel,
        beschreibung=body.beschreibung,
        job_order_id=body.job_order_id,
        lot_id=body.lot_id,
        equipment_id=body.equipment_id,
    )
    set_etag(response, v.abweichung.version)
    return _out(v)


@router.patch(
    "/{abweichung_id}",
    summary="Abweichung bewerten",
    description="Klasse, Ursache und Maßnahme festhalten; nimmt eine offene Abweichung in "
    "Bearbeitung. Nur angegebene Felder werden geändert.",
    responses=WRITE_RESPONSES,
)
async def bewerten(
    abweichung_id: AbweichungId,
    body: AbweichungBewertung,
    version: IfMatch,
    principal: Bearbeiter,
    sessionmaker: Sessionmaker,
    response: Response,
) -> AbweichungOut:
    v = await service.bewerten(
        sessionmaker,
        principal,
        abweichung_id,
        version,
        klasse=body.klasse,
        ursache=body.ursache,
        massnahme=body.massnahme,
    )
    set_etag(response, v.abweichung.version)
    return _out(v)


@router.post(
    "/{abweichung_id}/abschluss",
    summary="Abweichung abschließen",
    description="Mit Klasse, Ursache und Maßnahme; danach unveränderlich. Gibt die Freigabe "
    "betroffener Chargen frei (sofern keine weitere Abweichung offen ist).",
    responses=WRITE_RESPONSES,
)
async def abschliessen(
    abweichung_id: AbweichungId,
    body: AbweichungAbschluss,
    version: IfMatch,
    principal: Bearbeiter,
    sessionmaker: Sessionmaker,
    response: Response,
) -> AbweichungOut:
    v = await service.abschliessen(
        sessionmaker,
        principal,
        abweichung_id,
        version,
        klasse=body.klasse,
        ursache=body.ursache,
        massnahme=body.massnahme,
    )
    set_etag(response, v.abweichung.version)
    return _out(v)
