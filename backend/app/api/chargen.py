# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Chargen: Wareneingang, Sperren/Freigeben, Rückverfolgung und Rückruf."""

import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app.api.common import READ_RESPONSES, WRITE_RESPONSES, IfMatch, Menge, Page, set_etag
from app.api.deps import Sessionmaker
from app.api.security import require
from app.domain.enums import LotStatus
from app.domain.permissions import Permission, Principal
from app.services import chargen as service

router = APIRouter(prefix="/api/v1/chargen", tags=["chargen"])

Leser = Annotated[Principal, Depends(require(Permission.LESEN))]
Pfleger = Annotated[Principal, Depends(require(Permission.STAMMDATEN_PFLEGEN))]
Qualitaet = Annotated[Principal, Depends(require(Permission.CHARGE_STATUS_SETZEN))]
ChargeId = Annotated[uuid.UUID, Path(description="ID der Charge")]
Kommentar = Annotated[str, Field(max_length=2000)]


class ChargeOut(BaseModel):
    id: uuid.UUID
    chargennr: str
    material_id: uuid.UUID
    material_nummer: str
    material_bezeichnung: str
    einheit: str
    menge: Menge
    """Aktueller Bestand."""
    status: str
    verfall: date | None
    erp_nr: str | None
    """Auftrag, der die Charge erzeugt hat (bei Erzeugnis-Chargen)."""
    offene_abweichungen: int = Field(
        description="Offene Abweichungen zur Charge oder ihrem Auftrag – sperren die Freigabe"
    )
    erstellt_am: datetime
    version: int


class WareneingangAnfrage(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    material_id: uuid.UUID
    chargennr: str = Field(min_length=1, max_length=64, examples=["CH-2026-10-0417"])
    menge: Menge = Field(examples=["250"])
    verfall: date | None = None


class StatusAnfrage(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    status: Literal["gesperrt", "frei"]
    kommentar: Kommentar = Field(description="Begründung – Pflicht")
    sonderfreigabe: bool = Field(
        False,
        description="Freigabe trotz n. i. O.-Prüfung oder gesperrter Vorstufe; nur beim "
        "Freigeben und nur in diesen Fällen",
    )


class RueckrufAnfrage(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    kommentar: Kommentar = Field(min_length=1, description="Begründung, z. B. Lieferantenmeldung")


class KnotenOut(BaseModel):
    charge: ChargeOut
    ueber: uuid.UUID | None
    """Nachbar eine Ebene näher an der Ausgangscharge; ``None`` = Ausgangscharge."""
    ebene: int
    menge: Menge | None
    """Menge auf der Verbindung zum Nachbarn."""
    erp_nr: str | None
    """Auftrag, in dem die Verbindung entstand."""
    zeit: datetime | None


def _out(c: service.Charge) -> ChargeOut:
    return ChargeOut(
        id=c.lot.id,
        chargennr=c.lot.chargennr,
        material_id=c.material.id,
        material_nummer=c.material.nummer,
        material_bezeichnung=c.material.bezeichnung,
        einheit=c.material.einheit,
        menge=c.lot.menge,
        status=c.lot.status,
        verfall=c.lot.verfall,
        erp_nr=c.erp_nr,
        offene_abweichungen=c.offene_abweichungen,
        erstellt_am=c.lot.erstellt_am,
        version=c.lot.version,
    )


@router.get("", summary="Chargen suchen", responses=READ_RESPONSES)
async def list_chargen(
    _: Leser,
    sessionmaker: Sessionmaker,
    suche: Annotated[str | None, Query(max_length=100)] = None,
    nummer: Annotated[
        str | None, Query(max_length=64, description="Exakte Chargennummer (Scanner)")
    ] = None,
    status_: Annotated[LotStatus | None, Query(alias="status")] = None,
    material_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[ChargeOut]:
    if nummer:
        treffer = await service.charge_per_nummer(sessionmaker, nummer, material_id)
        return Page(items=[_out(c) for c in treffer], total=len(treffer), limit=limit, offset=0)
    chargen, total = await service.list_chargen(
        sessionmaker,
        suche=suche,
        status=status_.value if status_ else None,
        material_id=material_id,
        limit=limit,
        offset=offset,
    )
    return Page(items=[_out(c) for c in chargen], total=total, limit=limit, offset=offset)


@router.get("/{charge_id}", summary="Charge", responses=READ_RESPONSES)
async def get_charge(
    charge_id: ChargeId, _: Leser, sessionmaker: Sessionmaker, response: Response
) -> ChargeOut:
    charge = await service.get_charge(sessionmaker, charge_id)
    set_etag(response, charge.lot.version)
    return _out(charge)


@router.post(
    "",
    summary="Wareneingang (neue Charge)",
    description="Neue Chargen sind gesperrt, bis die Qualität sie freigibt.",
    status_code=status.HTTP_201_CREATED,
    responses=WRITE_RESPONSES,
)
async def wareneingang(
    body: WareneingangAnfrage, principal: Pfleger, sessionmaker: Sessionmaker, response: Response
) -> ChargeOut:
    charge = await service.wareneingang(
        sessionmaker,
        principal,
        material_id=body.material_id,
        chargennr=body.chargennr,
        menge=body.menge,
        verfall=body.verfall,
    )
    set_etag(response, charge.lot.version)
    return _out(charge)


@router.post(
    "/{charge_id}/status",
    summary="Charge sperren oder freigeben",
    description="Freigabe nur ohne offene Abweichung und erst nach Ende des erzeugenden "
    "Auftrags; mit aktivem Prüfplan erst nach der Prüfung. Nach n. i. O. oder wenn eine "
    "verarbeitete Charge gesperrt ist bzw. offene Abweichungen hat, nur als Sonderfreigabe "
    "(409 sonst).",
    responses=WRITE_RESPONSES,
)
async def status_setzen(
    charge_id: ChargeId,
    body: StatusAnfrage,
    principal: Qualitaet,
    version: IfMatch,
    sessionmaker: Sessionmaker,
    response: Response,
) -> ChargeOut:
    charge = await service.status_setzen(
        sessionmaker,
        principal,
        charge_id,
        version,
        body.status,
        body.kommentar,
        sonderfreigabe=body.sonderfreigabe,
    )
    set_etag(response, charge.lot.version)
    return _out(charge)


@router.get(
    "/{charge_id}/rueckwaerts",
    summary="Rückverfolgung: woraus besteht die Charge?",
    description="Alle Rohstoff-Chargen über beliebig viele Stufen (flach, mit ``ueber``).",
    responses=READ_RESPONSES,
)
async def rueckwaerts(charge_id: ChargeId, _: Leser, sessionmaker: Sessionmaker) -> list[KnotenOut]:
    return _baum(await service.baum(sessionmaker, charge_id, "rueckwaerts"))


@router.get(
    "/{charge_id}/vorwaerts",
    summary="Vorwärtsverfolgung: worin steckt die Charge?",
    responses=READ_RESPONSES,
)
async def vorwaerts(charge_id: ChargeId, _: Leser, sessionmaker: Sessionmaker) -> list[KnotenOut]:
    return _baum(await service.baum(sessionmaker, charge_id, "vorwaerts"))


def _baum(knoten: list[service.Knoten]) -> list[KnotenOut]:
    return [
        KnotenOut(
            charge=_out(k.charge),
            ueber=k.ueber,
            ebene=k.ebene,
            menge=k.menge,
            erp_nr=k.erp_nr,
            zeit=k.zeit,
        )
        for k in knoten
    ]


@router.post(
    "/{charge_id}/rueckruf",
    summary="Rückruf: alle betroffenen Chargen sperren",
    description="Sperrt die Charge und alle freien Chargen, in denen sie (über alle Stufen) "
    "steckt. Gibt die neu gesperrten Chargen zurück.",
    responses=WRITE_RESPONSES,
)
async def rueckruf(
    charge_id: ChargeId, body: RueckrufAnfrage, principal: Qualitaet, sessionmaker: Sessionmaker
) -> list[ChargeOut]:
    return [
        _out(c) for c in await service.rueckruf(sessionmaker, principal, charge_id, body.kommentar)
    ]
