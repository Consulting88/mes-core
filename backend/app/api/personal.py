# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Personalstamm. Benutzer und Rollen werden in Keycloak verwaltet."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict, Field

from app.api.common import READ_RESPONSES, WRITE_RESPONSES, IfMatch, set_etag
from app.api.deps import Sessionmaker
from app.api.security import require
from app.domain.enums import Role
from app.domain.permissions import Permission, Principal
from app.services import personal as service

router = APIRouter(prefix="/api/v1/personal", tags=["stammdaten: personal"])

Leser = Annotated[Principal, Depends(require(Permission.LESEN))]
Verwalter = Annotated[Principal, Depends(require(Permission.BENUTZER_VERWALTEN))]

Qualifikation = Annotated[str, Field(min_length=1, max_length=64)]


class PersonalUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    qualifikationen: list[Qualifikation] | None = Field(
        None, max_length=50, examples=[["Staplerschein", "Waage kalibrieren"]]
    )
    aktiv: bool | None = None


class PersonalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    rollen: list[Role] = Field(description="Aus Keycloak, hier nur lesbar")
    qualifikationen: list[str]
    aktiv: bool
    version: int
    geaendert_am: datetime


@router.get("", summary="Personal auflisten", responses=READ_RESPONSES)
async def list_personal(
    _: Leser, sessionmaker: Sessionmaker, aktiv: bool | None = None
) -> list[PersonalOut]:
    return [
        PersonalOut.model_validate(p)
        for p in await service.list_personal(sessionmaker, aktiv=aktiv)
    ]


@router.patch(
    "/{personnel_id}", summary="Qualifikationen pflegen, deaktivieren", responses=WRITE_RESPONSES
)
async def update_personal(
    personnel_id: uuid.UUID,
    body: PersonalUpdate,
    version: IfMatch,
    principal: Verwalter,
    sessionmaker: Sessionmaker,
    response: Response,
) -> PersonalOut:
    person = await service.update_personal(
        sessionmaker, principal, personnel_id, version, body.model_dump(exclude_unset=True)
    )
    set_etag(response, person.version)
    return PersonalOut.model_validate(person)
