# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ERP-Rückmeldungen (Outbox): Einsicht, Zähler, erneutes Senden, Entscheidung bei Unklarheit."""

import uuid
from datetime import datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, StringConstraints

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
    buchung_begonnen_am: datetime | None
    """Beginn einer Buchung, deren Ausgang (noch) nicht feststeht."""
    nachbuchen_ab: datetime | None
    """Ausgang unklar: ab wann „nicht gebucht, erneut senden“ erlaubt ist."""
    payload: dict[str, Any]


class Zusammenfassung(BaseModel):
    ziel: str | None
    """Konfiguriertes ERP-Ziel; ``None`` = keine Zustellung (Einträge bleiben offen)."""
    offen: int
    gesendet: int
    fehler: int
    aufgegeben: int
    unklar: int


class Gebucht(BaseModel):
    beleg: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=64, pattern=r"^[^\x00-\x1f\x7f]+$"
        ),
    ]
    """Belegnummer aus dem ERP."""


def _wartezeit(request: Request) -> timedelta:
    return timedelta(seconds=request.app.state.settings.erp_unklar_wartezeit_s)


Wartezeit = Annotated[timedelta, Depends(_wartezeit)]


def _out(e: service.Eintrag, wartezeit: timedelta) -> RueckmeldungOut:
    r = e.rueckmeldung
    unklar = r.status == RueckmeldeStatus.UNKLAR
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
        buchung_begonnen_am=r.buchung_begonnen_am,
        nachbuchen_ab=(
            r.buchung_begonnen_am + wartezeit if unklar and r.buchung_begonnen_am else None
        ),
        payload=r.payload,
    )


@router.get("", summary="Rückmeldungen auflisten (neueste zuerst)", responses=READ_RESPONSES)
async def list_rueckmeldungen(
    _: Leser,
    sessionmaker: Sessionmaker,
    wartezeit: Wartezeit,
    status: RueckmeldeStatus | None = None,
    art: RueckmeldeArt | None = None,
    suche: Annotated[str | None, Query(max_length=100, description="ERP-Auftragsnr.")] = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> Page[RueckmeldungOut]:
    eintraege, total = await service.liste(
        sessionmaker, status=status, art=art, suche=suche, limit=limit, offset=offset
    )
    return Page(
        items=[_out(e, wartezeit) for e in eintraege], total=total, limit=limit, offset=offset
    )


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
    rueckmeldung_id: uuid.UUID,
    principal: Sender,
    sessionmaker: Sessionmaker,
    wartezeit: Wartezeit,
) -> RueckmeldungOut:
    e = await service.erneut_senden(sessionmaker, principal, rueckmeldung_id)
    return _out(e, wartezeit)


@router.post(
    "/{rueckmeldung_id}/gebucht",
    summary="Unklarer Ausgang: ist im ERP gebucht",
    responses=WRITE_RESPONSES,
)
async def als_gebucht_melden(
    rueckmeldung_id: uuid.UUID,
    daten: Gebucht,
    principal: Sender,
    sessionmaker: Sessionmaker,
    wartezeit: Wartezeit,
) -> RueckmeldungOut:
    e = await service.als_gebucht_melden(sessionmaker, principal, rueckmeldung_id, daten.beleg)
    return _out(e, wartezeit)


@router.post(
    "/{rueckmeldung_id}/nicht-gebucht",
    summary="Unklarer Ausgang: ist im ERP nicht gebucht, erneut senden",
    responses=WRITE_RESPONSES,
)
async def als_nicht_gebucht_melden(
    rueckmeldung_id: uuid.UUID,
    principal: Sender,
    sessionmaker: Sessionmaker,
    wartezeit: Wartezeit,
) -> RueckmeldungOut:
    e = await service.als_nicht_gebucht_melden(
        sessionmaker, principal, rueckmeldung_id, wartezeit=wartezeit
    )
    return _out(e, wartezeit)
