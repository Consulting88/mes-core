# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Abgleich angemeldeter Benutzer mit der Personal-Tabelle (Just-in-time-Provisioning)."""

import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import Personnel
from app.db.session import unit_of_work
from app.domain.permissions import Principal


async def sync_personnel(
    sessionmaker: async_sessionmaker[AsyncSession], principal: Principal
) -> uuid.UUID:
    """Legt die Person an bzw. aktualisiert Name und Rollen; gibt die Personal-ID zurück.

    Ohne Änderung wird nichts geschrieben – das Änderungslog bleibt frei von Rauschen.
    """
    rollen = sorted(r.value for r in principal.roles)
    insert_stmt = insert(Personnel).values(
        id=uuid.uuid4(), keycloak_sub=principal.subject, name=principal.name, rollen=rollen
    )
    excluded = insert_stmt.excluded
    stmt = insert_stmt.on_conflict_do_update(
        index_elements=[Personnel.keycloak_sub],
        set_={
            "name": excluded.name,
            "rollen": excluded.rollen,
            "version": Personnel.version + 1,
            "geaendert_am": func.now(),
        },
        where=or_(
            Personnel.name.is_distinct_from(excluded.name),
            Personnel.rollen.is_distinct_from(excluded.rollen),
        ),
    ).returning(Personnel.id)

    async with unit_of_work(sessionmaker, principal.username) as session:
        personnel_id = (await session.execute(stmt)).scalar_one_or_none()
        if personnel_id is None:
            personnel_id = (
                await session.execute(
                    select(Personnel.id).where(Personnel.keycloak_sub == principal.subject)
                )
            ).scalar_one()
    return personnel_id
