# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Equipment-Hierarchie. Der UNS-Pfad ist zugleich die MQTT-Topic-Wurzel."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app.api.common import READ_RESPONSES, WRITE_RESPONSES, IfMatch, set_etag
from app.api.deps import Sessionmaker
from app.api.security import require
from app.domain.enums import EquipmentType
from app.domain.permissions import Permission, Principal
from app.services import equipment as service

router = APIRouter(prefix="/api/v1/equipment", tags=["stammdaten: equipment"])

Leser = Annotated[Principal, Depends(require(Permission.LESEN))]
Pfleger = Annotated[Principal, Depends(require(Permission.STAMMDATEN_PFLEGEN))]


class EquipmentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    parent_id: uuid.UUID | None = Field(None, description="Leer nur für ein Werk")
    typ: EquipmentType
    kennung: str = Field(
        min_length=1,
        max_length=64,
        pattern=r"^[a-z0-9][a-z0-9_-]*$",
        description="Pfadsegment im UNS/MQTT, nach dem Anlegen unveränderlich",
        examples=["mischer1"],
    )
    bezeichnung: str = Field(min_length=1, max_length=255, examples=["Mischer 1"])


class EquipmentUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    bezeichnung: str | None = Field(None, min_length=1, max_length=255)
    aktiv: bool | None = None


class EquipmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    parent_id: uuid.UUID | None
    typ: EquipmentType
    kennung: str
    bezeichnung: str
    uns_pfad: str
    aktiv: bool
    version: int
    erstellt_am: datetime
    geaendert_am: datetime


@router.get(
    "",
    summary="Alle Equipments (flach, nach UNS-Pfad sortiert)",
    description="Der Baum ergibt sich über parent_id.",
    responses=READ_RESPONSES,
)
async def list_equipment(
    _: Leser, sessionmaker: Sessionmaker, aktiv: bool | None = None
) -> list[EquipmentOut]:
    rows = await service.list_equipment(sessionmaker, aktiv=aktiv)
    return [EquipmentOut.model_validate(r) for r in rows]


@router.get("/{equipment_id}", summary="Equipment lesen", responses=READ_RESPONSES)
async def get_equipment(
    equipment_id: uuid.UUID, _: Leser, sessionmaker: Sessionmaker, response: Response
) -> EquipmentOut:
    equipment = await service.get_equipment(sessionmaker, equipment_id)
    set_etag(response, equipment.version)
    return EquipmentOut.model_validate(equipment)


@router.post(
    "", summary="Equipment anlegen", status_code=status.HTTP_201_CREATED, responses=WRITE_RESPONSES
)
async def create_equipment(
    body: EquipmentCreate, principal: Pfleger, sessionmaker: Sessionmaker, response: Response
) -> EquipmentOut:
    equipment = await service.create_equipment(
        sessionmaker,
        principal,
        parent_id=body.parent_id,
        typ=body.typ,
        kennung=body.kennung,
        bezeichnung=body.bezeichnung,
    )
    set_etag(response, equipment.version)
    response.headers["Location"] = f"{router.prefix}/{equipment.id}"
    return EquipmentOut.model_validate(equipment)


@router.patch(
    "/{equipment_id}", summary="Equipment umbenennen oder deaktivieren", responses=WRITE_RESPONSES
)
async def update_equipment(
    equipment_id: uuid.UUID,
    body: EquipmentUpdate,
    version: IfMatch,
    principal: Pfleger,
    sessionmaker: Sessionmaker,
    response: Response,
) -> EquipmentOut:
    equipment = await service.update_equipment(
        sessionmaker, principal, equipment_id, version, body.model_dump(exclude_unset=True)
    )
    set_etag(response, equipment.version)
    return EquipmentOut.model_validate(equipment)
