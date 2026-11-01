# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Qualitätsmanagement: Prüfpläne mit Prüfmerkmalen."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app.api.common import READ_RESPONSES, WRITE_RESPONSES, IfMatch, Menge, set_etag
from app.api.deps import Sessionmaker
from app.api.security import require
from app.domain.enums import MerkmalArt, PruefAnlass
from app.domain.permissions import Permission, Principal
from app.domain.qm import MAX_STICHPROBE, Merkmal
from app.services import qm as service

router = APIRouter(prefix="/api/v1/pruefplaene", tags=["qualität: prüfpläne"])

Leser = Annotated[Principal, Depends(require(Permission.LESEN))]
Pfleger = Annotated[Principal, Depends(require(Permission.PRUEFPLAN_PFLEGEN))]
PlanId = Annotated[uuid.UUID, Path(description="ID des Prüfplans")]


class MerkmalSchema(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=255, examples=["Feuchte"])
    art: MerkmalArt
    einheit: str = Field("", max_length=16, examples=["%"])
    sollwert: Menge | None = None
    toleranz_min: Menge | None = None
    toleranz_max: Menge | None = None
    stichprobe: int = Field(1, ge=1, le=MAX_STICHPROBE, description="Einzelwerte bzw. Teile")

    def domain(self) -> Merkmal:
        return Merkmal(**self.model_dump())


class PruefplanCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    material_id: uuid.UUID
    anlass: PruefAnlass
    bezeichnung: str = Field(min_length=1, max_length=255, examples=["Wareneingang Zucker"])
    intervall_menge: Menge | None = Field(
        None, description="Fertigung: alle n Einheiten Gutmenge; leer = einmal je Auftrag"
    )
    merkmale: list[MerkmalSchema] = Field(min_length=1, max_length=50)


class PruefplanUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    bezeichnung: str | None = Field(None, min_length=1, max_length=255)
    intervall_menge: Menge | None = None
    aktiv: bool | None = None
    merkmale: list[MerkmalSchema] | None = Field(None, min_length=1, max_length=50)


class MerkmalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    art: MerkmalArt
    einheit: str
    sollwert: Menge | None
    toleranz_min: Menge | None
    toleranz_max: Menge | None
    stichprobe: int


class PruefplanOut(BaseModel):
    id: uuid.UUID
    material_id: uuid.UUID
    material_nummer: str
    material_bezeichnung: str
    anlass: PruefAnlass
    bezeichnung: str
    intervall_menge: Menge | None
    aktiv: bool
    merkmale: list[MerkmalOut]
    version: int


def _out(p: service.PlanMitMerkmalen) -> PruefplanOut:
    return PruefplanOut(
        id=p.plan.id,
        material_id=p.material.id,
        material_nummer=p.material.nummer,
        material_bezeichnung=p.material.bezeichnung,
        anlass=PruefAnlass(p.plan.anlass),
        bezeichnung=p.plan.bezeichnung,
        intervall_menge=p.plan.intervall_menge,
        aktiv=p.plan.aktiv,
        merkmale=[MerkmalOut.model_validate(m) for m in p.merkmale],
        version=p.plan.version,
    )


@router.get("", summary="Prüfpläne", responses=READ_RESPONSES)
async def list_pruefplaene(
    _: Leser,
    sessionmaker: Sessionmaker,
    material_id: uuid.UUID | None = None,
    anlass: PruefAnlass | None = None,
    aktiv: bool | None = None,
) -> list[PruefplanOut]:
    plaene = await service.list_pruefplaene(
        sessionmaker, material_id=material_id, anlass=anlass, aktiv=aktiv
    )
    return [_out(p) for p in plaene]


@router.get("/{plan_id}", summary="Prüfplan", responses=READ_RESPONSES)
async def get_pruefplan(
    plan_id: PlanId, _: Leser, sessionmaker: Sessionmaker, response: Response
) -> PruefplanOut:
    plan = await service.get_pruefplan(sessionmaker, plan_id)
    set_etag(response, plan.plan.version)
    return _out(plan)


@router.post(
    "",
    summary="Prüfplan anlegen",
    description="Je Material und Anlass ist höchstens ein Prüfplan aktiv.",
    status_code=status.HTTP_201_CREATED,
    responses=WRITE_RESPONSES,
)
async def create_pruefplan(
    body: PruefplanCreate, principal: Pfleger, sessionmaker: Sessionmaker, response: Response
) -> PruefplanOut:
    plan = await service.create_pruefplan(
        sessionmaker,
        principal,
        material_id=body.material_id,
        anlass=body.anlass,
        bezeichnung=body.bezeichnung,
        intervall_menge=body.intervall_menge,
        merkmale=[m.domain() for m in body.merkmale],
    )
    set_etag(response, plan.plan.version)
    return _out(plan)


@router.patch(
    "/{plan_id}",
    summary="Prüfplan ändern, Merkmale ersetzen oder deaktivieren",
    description="Änderungen gelten für künftige Prüflose; bestehende behalten ihre Merkmale.",
    responses=WRITE_RESPONSES,
)
async def update_pruefplan(
    plan_id: PlanId,
    body: PruefplanUpdate,
    principal: Pfleger,
    version: IfMatch,
    sessionmaker: Sessionmaker,
    response: Response,
) -> PruefplanOut:
    changes = body.model_dump(exclude_unset=True, exclude={"merkmale"})
    plan = await service.update_pruefplan(
        sessionmaker,
        principal,
        plan_id,
        version,
        changes,
        [m.domain() for m in body.merkmale] if body.merkmale is not None else None,
    )
    set_etag(response, plan.plan.version)
    return _out(plan)
