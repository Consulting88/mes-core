# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Stillstandsgründe (Stammdaten). ``geplant`` steuert die OEE-Verfügbarkeit."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app.api.common import READ_RESPONSES, WRITE_RESPONSES, IfMatch, set_etag
from app.api.deps import Sessionmaker
from app.api.security import require
from app.domain.permissions import Permission, Principal
from app.services import stillstandsgruende as service

router = APIRouter(prefix="/api/v1/stillstandsgruende", tags=["stammdaten: stillstandsgründe"])

Leser = Annotated[Principal, Depends(require(Permission.LESEN))]
Pfleger = Annotated[Principal, Depends(require(Permission.STAMMDATEN_PFLEGEN))]


class GrundCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    code: str = Field(min_length=1, max_length=32, pattern=r"^[A-Z0-9_]+$", examples=["MATERIAL"])
    bezeichnung: str = Field(min_length=1, max_length=255, examples=["Materialmangel"])
    geplant: bool = Field(False, description="Geplant (z. B. Pause) zählt nicht gegen die OEE")


class GrundUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    bezeichnung: str | None = Field(None, min_length=1, max_length=255)
    geplant: bool | None = None
    aktiv: bool | None = None


class GrundOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    code: str
    bezeichnung: str
    geplant: bool
    aktiv: bool
    version: int


@router.get("", summary="Stillstandsgründe", responses=READ_RESPONSES)
async def list_gruende(
    _: Leser, sessionmaker: Sessionmaker, aktiv: bool | None = None
) -> list[GrundOut]:
    gruende = await service.list_gruende(sessionmaker, aktiv=aktiv)
    return [GrundOut.model_validate(g) for g in gruende]


@router.post(
    "",
    summary="Stillstandsgrund anlegen",
    status_code=status.HTTP_201_CREATED,
    responses=WRITE_RESPONSES,
)
async def create_grund(
    body: GrundCreate, principal: Pfleger, sessionmaker: Sessionmaker, response: Response
) -> GrundOut:
    grund = await service.create_grund(sessionmaker, principal, **body.model_dump())
    set_etag(response, grund.version)
    return GrundOut.model_validate(grund)


@router.patch(
    "/{grund_id}", summary="Stillstandsgrund ändern oder deaktivieren", responses=WRITE_RESPONSES
)
async def update_grund(
    grund_id: uuid.UUID,
    body: GrundUpdate,
    principal: Pfleger,
    version: IfMatch,
    sessionmaker: Sessionmaker,
    response: Response,
) -> GrundOut:
    grund = await service.update_grund(
        sessionmaker, principal, grund_id, version, body.model_dump(exclude_unset=True)
    )
    set_etag(response, grund.version)
    return GrundOut.model_validate(grund)
