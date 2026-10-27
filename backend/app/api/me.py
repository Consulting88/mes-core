# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Der angemeldete Benutzer und seine Berechtigungen."""

import uuid

from fastapi import APIRouter, status
from pydantic import BaseModel

from app.api.deps import Sessionmaker
from app.api.errors import problem_response
from app.api.security import CurrentPrincipal
from app.domain.enums import Role
from app.domain.permissions import Permission
from app.services.personnel import sync_personnel

router = APIRouter(prefix="/api/v1", tags=["benutzer"])


class Me(BaseModel):
    username: str
    name: str
    roles: list[Role]
    permissions: list[Permission]
    personnel_id: uuid.UUID


@router.get(
    "/me",
    summary="Angemeldeter Benutzer",
    description="Legt die Person beim ersten Aufruf im Personalstamm an bzw. gleicht sie ab.",
    responses=problem_response(status.HTTP_401_UNAUTHORIZED, "Nicht angemeldet"),
)
async def me(principal: CurrentPrincipal, sessionmaker: Sessionmaker) -> Me:
    personnel_id = await sync_personnel(sessionmaker, principal)
    return Me(
        username=principal.username,
        name=principal.name,
        roles=sorted(principal.roles),
        permissions=sorted(principal.permissions),
        personnel_id=personnel_id,
    )
