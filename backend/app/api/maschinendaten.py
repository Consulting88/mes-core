# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Maschinendaten vom Edge-Konnektor (über MQTT empfangen): Live-Werte, Verlauf, Edge-Status."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime, BaseModel

from app.api.common import READ_RESPONSES
from app.api.deps import Sessionmaker
from app.api.security import require
from app.domain.permissions import Permission, Principal
from app.services import maschinendaten as service

router = APIRouter(prefix="/api/v1", tags=["maschinendaten"])

Leser = Annotated[Principal, Depends(require(Permission.LESEN))]

EDGE_VERALTET = timedelta(seconds=60)


class TagWertOut(BaseModel):
    equipment_id: uuid.UUID
    uns_pfad: str
    equipment_bezeichnung: str
    tag: str
    einheit: str | None
    zeit: datetime
    wert: float | None
    wert_text: str | None
    qualitaet: str


class VerlaufspunktOut(BaseModel):
    zeit: datetime
    mittel: float | None
    min: float | None
    max: float | None


class EdgeOut(BaseModel):
    edge_id: str
    status: str
    zeit: datetime
    puffer: int | None
    empfangen_am: datetime
    veraltet: bool
    """Seit über 60 s kein Heartbeat – Netz oder Dienst weg, auch ohne Last Will."""


@router.get(
    "/equipment/{equipment_id}/tags",
    summary="Aktuelle Messwerte einer Anlage",
    description="Letzter Wert je Tag; mit ``unteranlagen`` auch die Maschinen einer Linie.",
    responses=READ_RESPONSES,
)
async def aktuelle_werte(
    equipment_id: uuid.UUID, _: Leser, sessionmaker: Sessionmaker, unteranlagen: bool = True
) -> list[TagWertOut]:
    werte = await service.aktuelle_werte(sessionmaker, equipment_id, unteranlagen=unteranlagen)
    return [TagWertOut.model_validate(w, from_attributes=True) for w in werte]


@router.get(
    "/tags/aktuell",
    summary="Aktueller Messwert per Pfad",
    description="Pfad wie im Sollparameter (``quelle``): ``<uns_pfad>/<tag>``.",
    responses=READ_RESPONSES,
)
async def wert_per_pfad(
    _: Leser,
    sessionmaker: Sessionmaker,
    pfad: Annotated[
        str,
        Query(
            max_length=255,
            pattern=r"^[a-z0-9][a-z0-9_-]*(/[a-z0-9][a-z0-9_-]*)+$",
            examples=["werk1/mischerei/linie1/waage1/gewicht"],
        ),
    ],
) -> TagWertOut:
    wert = await service.wert_per_pfad(sessionmaker, pfad)
    return TagWertOut.model_validate(wert, from_attributes=True)


@router.get(
    "/equipment/{equipment_id}/tags/{tag}/verlauf",
    summary="Verlauf eines Messwerts",
    description="Verdichtet auf höchstens ``punkte`` Intervalle (Mittel, Min, Max). "
    "Standard: letzte Stunde.",
    responses=READ_RESPONSES,
)
async def verlauf(
    equipment_id: uuid.UUID,
    tag: str,
    _: Leser,
    sessionmaker: Sessionmaker,
    von: AwareDatetime | None = None,
    bis: AwareDatetime | None = None,
    punkte: Annotated[int, Query(ge=2, le=1000)] = 120,
) -> list[VerlaufspunktOut]:
    ende = bis or datetime.now(UTC)
    beginn = von or ende - timedelta(hours=1)
    punkte_ = await service.verlauf(
        sessionmaker, equipment_id, tag, von=beginn, bis=ende, punkte=punkte
    )
    return [VerlaufspunktOut.model_validate(p, from_attributes=True) for p in punkte_]


@router.get("/edge", summary="Status der Edge-Konnektoren", responses=READ_RESPONSES)
async def edge_status(_: Leser, sessionmaker: Sessionmaker) -> list[EdgeOut]:
    return [
        EdgeOut(
            edge_id=e.edge_id,
            status=e.status,
            zeit=e.zeit,
            puffer=e.puffer,
            empfangen_am=e.empfangen_am,
            veraltet=jetzt - e.empfangen_am > EDGE_VERALTET,
        )
        for e, jetzt in await service.edge_status(sessionmaker)
    ]
