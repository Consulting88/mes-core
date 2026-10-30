# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Materialstamm."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app.api.common import (
    READ_RESPONSES,
    WRITE_RESPONSES,
    IfMatch,
    Limit,
    Offset,
    Page,
    set_etag,
)
from app.api.deps import Sessionmaker
from app.api.security import require
from app.domain.permissions import Permission, Principal
from app.services import materialien as service

router = APIRouter(prefix="/api/v1/materialien", tags=["stammdaten: materialien"])

Leser = Annotated[Principal, Depends(require(Permission.LESEN))]
Pfleger = Annotated[Principal, Depends(require(Permission.STAMMDATEN_PFLEGEN))]


class MaterialCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    nummer: str = Field(min_length=1, max_length=64, examples=["200-1001"])
    bezeichnung: str = Field(min_length=1, max_length=255, examples=["Paprika edelsüß gemahlen"])
    einheit: str = Field(min_length=1, max_length=16, examples=["kg"])
    chargenpflichtig: bool = False


class MaterialUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    bezeichnung: str | None = Field(None, min_length=1, max_length=255)
    einheit: str | None = Field(None, min_length=1, max_length=16)
    chargenpflichtig: bool | None = None
    aktiv: bool | None = Field(None, description="false = deaktivieren (statt löschen)")


class MaterialOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    nummer: str
    bezeichnung: str
    einheit: str
    chargenpflichtig: bool
    aktiv: bool
    version: int = Field(description="Für If-Match beim Ändern")
    erstellt_am: datetime
    geaendert_am: datetime


@router.get("", summary="Materialien suchen", responses=READ_RESPONSES)
async def list_materialien(
    _: Leser,
    sessionmaker: Sessionmaker,
    suche: Annotated[str | None, Query(max_length=100, description="in Nummer/Bezeichnung")] = None,
    aktiv: bool | None = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> Page[MaterialOut]:
    rows, total = await service.list_materialien(
        sessionmaker, suche=suche, aktiv=aktiv, limit=limit, offset=offset
    )
    return Page(
        items=[MaterialOut.model_validate(r) for r in rows], total=total, limit=limit, offset=offset
    )


@router.get("/{material_id}", summary="Material lesen", responses=READ_RESPONSES)
async def get_material(
    material_id: uuid.UUID, _: Leser, sessionmaker: Sessionmaker, response: Response
) -> MaterialOut:
    material = await service.get_material(sessionmaker, material_id)
    set_etag(response, material.version)
    return MaterialOut.model_validate(material)


@router.post(
    "",
    summary="Material anlegen",
    status_code=status.HTTP_201_CREATED,
    responses=WRITE_RESPONSES,
)
async def create_material(
    body: MaterialCreate, principal: Pfleger, sessionmaker: Sessionmaker, response: Response
) -> MaterialOut:
    material = await service.create_material(sessionmaker, principal, **body.model_dump())
    set_etag(response, material.version)
    response.headers["Location"] = f"{router.prefix}/{material.id}"
    return MaterialOut.model_validate(material)


@router.patch(
    "/{material_id}",
    summary="Material ändern oder deaktivieren",
    responses=WRITE_RESPONSES,
)
async def update_material(
    material_id: uuid.UUID,
    body: MaterialUpdate,
    principal: Pfleger,
    version: IfMatch,
    sessionmaker: Sessionmaker,
    response: Response,
) -> MaterialOut:
    material = await service.update_material(
        sessionmaker, principal, material_id, version, body.model_dump(exclude_unset=True)
    )
    set_etag(response, material.version)
    return MaterialOut.model_validate(material)
