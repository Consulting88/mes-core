# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ERP-Rückmeldungen (Outbox): Einsicht, Zähler und erneutes Senden."""

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel

from app.api.common import READ_RESPONSES, WRITE_RESPONSES, Limit, Offset, Page
from app.api.deps import Sessionmaker
from app.api.security import require
from app.domain.enums import RueckmeldeArt, RueckmeldeStatus
from app.domain.permissions import Permission, Principal
from app.services import erp_rueckmeldung as service

router = APIRouter(prefix="/api/v1/erp-rueckmeldungen", tags=["erp-rückmeldung"])

Leser = Annotated[Principal, Depends(require(Permission.LESEN))]
Sender = Annotated[Principal, Depends(require(Permission.ERP_RUECKMELDUNG_SENDEN))]


class RueckmeldungOut(BaseModel):
    id: uuid.UUID
    nr: int
    schluessel: str
    auftrag_id: uuid.UUID
    erp_nr: str
    art: RueckmeldeArt
    status: RueckmeldeStatus
    versuche: int
    naechster_versuch: datetime
    letzter_fehler: str | None
    erp_beleg: str | None
    angelegt_am: datetime
    gesendet_am: datetime | None
    wartet: bool
    """Ein älterer Eintrag desselben Auftrags ist noch nicht gesendet."""
    payload: dict[str, Any]


class Zusammenfassung(BaseModel):
    ziel: str | None
    """Konfiguriertes ERP-Ziel; ``None`` = keine Zustellung (Einträge bleiben offen)."""
    offen: int
    gesendet: int
    fehler: int
    aufgegeben: int


def _out(e: service.Eintrag) -> RueckmeldungOut:
    r = e.rueckmeldung
    return RueckmeldungOut(
        id=r.id,
        nr=r.nr,
        schluessel=r.schluessel,
        auftrag_id=r.job_order_id,
        erp_nr=e.erp_nr,
        art=RueckmeldeArt(r.art),
        status=RueckmeldeStatus(r.status),
        versuche=r.versuche,
        naechster_versuch=r.naechster_versuch,
        letzter_fehler=r.letzter_fehler,
        erp_beleg=r.erp_beleg,
        angelegt_am=r.angelegt_am,
        gesendet_am=r.gesendet_am,
        wartet=e.wartet,
        payload=r.payload,
    )


@router.get("", summary="Rückmeldungen auflisten (neueste zuerst)", responses=READ_RESPONSES)
async def list_rueckmeldungen(
    _: Leser,
    sessionmaker: Sessionmaker,
    status: RueckmeldeStatus | None = None,
    art: RueckmeldeArt | None = None,
    suche: Annotated[str | None, Query(max_length=100, description="ERP-Auftragsnr.")] = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> Page[RueckmeldungOut]:
    eintraege, total = await service.liste(
        sessionmaker, status=status, art=art, suche=suche, limit=limit, offset=offset
    )
    return Page(items=[_out(e) for e in eintraege], total=total, limit=limit, offset=offset)


@router.get("/zusammenfassung", summary="Anzahl je Status", responses=READ_RESPONSES)
async def get_zusammenfassung(
    _: Leser, sessionmaker: Sessionmaker, request: Request
) -> Zusammenfassung:
    ziel = request.app.state.erp_ziel
    return Zusammenfassung(
        ziel=ziel.name if ziel else None, **await service.zusammenfassung(sessionmaker)
    )


@router.post(
    "/{rueckmeldung_id}/erneut-senden",
    summary="Fehlgeschlagene Rückmeldung erneut senden",
    responses=WRITE_RESPONSES,
)
async def erneut_senden(
    rueckmeldung_id: uuid.UUID, principal: Sender, sessionmaker: Sessionmaker
) -> RueckmeldungOut:
    return _out(await service.erneut_senden(sessionmaker, principal, rueckmeldung_id))
