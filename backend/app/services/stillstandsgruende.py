# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Anwendungsfälle: Stillstandsgründe (Stammdaten)."""

import uuid
from collections.abc import Mapping
from typing import Any

from sqlalchemy import select

from app.db.models import Stillstandsgrund
from app.domain.permissions import Principal
from app.services.common import Sessionmaker, check_version, record_event, write
from app.services.errors import NotFoundError

EDITABLE = frozenset({"bezeichnung", "geplant", "aktiv"})
"""Der Code bleibt fest – Auswertungen (OEE, Pareto) beziehen sich darauf."""


async def list_gruende(sessionmaker: Sessionmaker, *, aktiv: bool | None) -> list[Stillstandsgrund]:
    query = select(Stillstandsgrund).order_by(
        Stillstandsgrund.geplant, Stillstandsgrund.bezeichnung
    )
    if aktiv is not None:
        query = query.where(Stillstandsgrund.aktiv == aktiv)
    async with sessionmaker() as session:
        return list(await session.scalars(query))


async def create_grund(
    sessionmaker: Sessionmaker, principal: Principal, *, code: str, bezeichnung: str, geplant: bool
) -> Stillstandsgrund:
    grund = Stillstandsgrund(code=code, bezeichnung=bezeichnung, geplant=geplant)
    async with write(sessionmaker, principal) as session:
        session.add(grund)
        await session.flush()
        await session.refresh(grund)
        await record_event(session, principal, "stillstandsgrund.angelegt", {"code": code})
    return grund


async def update_grund(
    sessionmaker: Sessionmaker,
    principal: Principal,
    grund_id: uuid.UUID,
    expected_version: int,
    changes: Mapping[str, Any],
) -> Stillstandsgrund:
    async with write(sessionmaker, principal) as session:
        grund = await session.get(Stillstandsgrund, grund_id)
        if grund is None:
            raise NotFoundError("Stillstandsgrund", grund_id)
        check_version(grund, expected_version)
        applied = {k: v for k, v in changes.items() if k in EDITABLE}
        for key, value in applied.items():
            setattr(grund, key, value)
        await session.flush()
        await session.refresh(grund)
        await record_event(
            session,
            principal,
            "stillstandsgrund.geaendert",
            {"code": grund.code, "felder": sorted(applied)},
        )
    return grund
