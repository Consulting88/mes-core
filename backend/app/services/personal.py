# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Anwendungsfälle: Personalstamm. Name und Rollen pflegt Keycloak, hier nur MES-Daten."""

import uuid
from collections.abc import Mapping
from typing import Any

from sqlalchemy import select

from app.db.models import Personnel
from app.domain.permissions import Principal
from app.services.common import Sessionmaker, check_version, record_event, write
from app.services.errors import NotFoundError

EDITABLE = frozenset({"qualifikationen", "aktiv"})


async def list_personal(sessionmaker: Sessionmaker, *, aktiv: bool | None) -> list[Personnel]:
    query = select(Personnel).order_by(Personnel.name)
    if aktiv is not None:
        query = query.where(Personnel.aktiv == aktiv)
    async with sessionmaker() as session:
        return list(await session.scalars(query))


async def update_personal(
    sessionmaker: Sessionmaker,
    principal: Principal,
    personnel_id: uuid.UUID,
    expected_version: int,
    changes: Mapping[str, Any],
) -> Personnel:
    async with write(sessionmaker, principal) as session:
        person = await session.get(Personnel, personnel_id)
        if person is None:
            raise NotFoundError("Person", personnel_id)
        check_version(person, expected_version)
        applied = {k: v for k, v in changes.items() if k in EDITABLE}
        if "qualifikationen" in applied:
            applied["qualifikationen"] = sorted(set(applied["qualifikationen"]))
        for key, value in applied.items():
            setattr(person, key, value)
        await session.flush()
        await session.refresh(person)
        await record_event(
            session, principal, "personal.geaendert", {"id": person.id, "felder": sorted(applied)}
        )
    return person
