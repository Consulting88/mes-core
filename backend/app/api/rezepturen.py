# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rezepturen bzw. Arbeitspläne: versioniert, nur Entwürfe sind bearbeitbar."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app.api.common import (
    READ_RESPONSES,
    WRITE_RESPONSES,
    IfMatch,
    Limit,
    Menge,
    Offset,
    Page,
    set_etag,
)
from app.api.deps import Sessionmaker
from app.api.security import require
from app.domain.enums import MaterialRole, OperationsDefinitionStatus
from app.domain.permissions import Permission, Principal
from app.domain.rezeptur import (
    Arbeitsschritt,
    RezepturInhalt,
    Sollparameter,
    Stuecklistenposition,
)
from app.services import rezepturen as service

router = APIRouter(prefix="/api/v1/rezepturen", tags=["stammdaten: rezepturen"])

Leser = Annotated[Principal, Depends(require(Permission.LESEN))]
Pfleger = Annotated[Principal, Depends(require(Permission.STAMMDATEN_PFLEGEN))]
Freigeber = Annotated[Principal, Depends(require(Permission.REZEPTUR_FREIGEBEN))]

_STRICT = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SollparameterSchema(BaseModel):
    model_config = _STRICT

    name: str = Field(min_length=1, max_length=64, examples=["Dauer"])
    sollwert: Menge = Field(examples=["12"])
    einheit: str = Field(min_length=1, max_length=16, examples=["min"])
    toleranz_min: Menge | None = Field(None, examples=["11"])
    toleranz_max: Menge | None = Field(None, examples=["13"])
    quelle: str | None = Field(
        None,
        max_length=255,
        pattern=r"^[a-z0-9][a-z0-9_-]*(/[a-z0-9][a-z0-9_-]*)+$",
        description="Messwert, aus dem der Werker den Istwert übernehmen kann",
        examples=["werk1/mischerei/linie1/waage1/gewicht"],
    )


class SchrittSchema(BaseModel):
    model_config = _STRICT

    bezeichnung: str = Field(min_length=1, max_length=255, examples=["Mischen"])
    anweisung: str = Field("", max_length=4000)
    quittierpflicht: bool = False
    sollparameter: list[SollparameterSchema] = Field(default_factory=list, max_length=50)


class PositionSchema(BaseModel):
    model_config = _STRICT

    material_id: uuid.UUID
    rolle: MaterialRole
    menge: Menge = Field(ge=Decimal(0), examples=["50"])
    schritt: int | None = Field(None, ge=1, description="1-basierte Schrittnummer, optional")


class InhaltSchema(BaseModel):
    model_config = _STRICT

    schritte: list[SchrittSchema] = Field(default_factory=list, max_length=100)
    stueckliste: list[PositionSchema] = Field(default_factory=list, max_length=500)

    def to_domain(self) -> RezepturInhalt:
        return RezepturInhalt(
            schritte=tuple(
                Arbeitsschritt(
                    bezeichnung=s.bezeichnung,
                    anweisung=s.anweisung,
                    quittierpflicht=s.quittierpflicht,
                    sollparameter=tuple(Sollparameter(**p.model_dump()) for p in s.sollparameter),
                )
                for s in self.schritte
            ),
            stueckliste=tuple(Stuecklistenposition(**p.model_dump()) for p in self.stueckliste),
        )

    @classmethod
    def from_domain(cls, inhalt: RezepturInhalt) -> "InhaltSchema":
        return cls(
            schritte=[
                SchrittSchema(
                    bezeichnung=s.bezeichnung,
                    anweisung=s.anweisung,
                    quittierpflicht=s.quittierpflicht,
                    sollparameter=[
                        SollparameterSchema(
                            name=p.name,
                            sollwert=p.sollwert,
                            einheit=p.einheit,
                            toleranz_min=p.toleranz_min,
                            toleranz_max=p.toleranz_max,
                            quelle=p.quelle,
                        )
                        for p in s.sollparameter
                    ],
                )
                for s in inhalt.schritte
            ],
            stueckliste=[
                PositionSchema(
                    material_id=p.material_id, rolle=p.rolle, menge=p.menge, schritt=p.schritt
                )
                for p in inhalt.stueckliste
            ],
        )


_IDEAL_LEISTUNG = Field(
    None,
    gt=0,
    description="Menge (Einheit des Materials) je Stunde bei Idealtakt; Grundlage der OEE-Leistung",
    examples=["600"],
)


class RezepturCreate(BaseModel):
    model_config = _STRICT

    material_id: uuid.UUID
    bezeichnung: str = Field(min_length=1, max_length=255)
    ideal_leistung_je_h: Menge | None = _IDEAL_LEISTUNG


class RezepturUpdate(BaseModel):
    """Kopfdaten vollständig: ein fehlendes ``ideal_leistung_je_h`` löscht den Wert."""

    model_config = _STRICT

    bezeichnung: str = Field(min_length=1, max_length=255)
    ideal_leistung_je_h: Menge | None = _IDEAL_LEISTUNG


class RezepturSummary(BaseModel):
    id: uuid.UUID
    material_id: uuid.UUID
    material_nummer: str
    material_bezeichnung: str
    version_nr: int
    bezeichnung: str
    ideal_leistung_je_h: Menge | None
    status: OperationsDefinitionStatus
    freigegeben_am: datetime | None
    version: int = Field(description="Für If-Match beim Ändern")
    geaendert_am: datetime


class RezepturOut(RezepturSummary):
    inhalt: InhaltSchema


def _summary(item: service.RezepturUebersicht | service.RezepturDetail) -> RezepturSummary:
    r, m = item.rezeptur, item.material
    return RezepturSummary(
        id=r.id,
        material_id=m.id,
        material_nummer=m.nummer,
        material_bezeichnung=m.bezeichnung,
        version_nr=r.version_nr,
        bezeichnung=r.bezeichnung,
        ideal_leistung_je_h=r.ideal_leistung_je_h,
        status=OperationsDefinitionStatus(r.status),
        freigegeben_am=r.freigegeben_am,
        version=r.version,
        geaendert_am=r.geaendert_am,
    )


def _detail(detail: service.RezepturDetail, response: Response) -> RezepturOut:
    set_etag(response, detail.rezeptur.version)
    return RezepturOut(
        **_summary(detail).model_dump(), inhalt=InhaltSchema.from_domain(detail.inhalt)
    )


@router.get("", summary="Rezepturen auflisten", responses=READ_RESPONSES)
async def list_rezepturen(
    _: Leser,
    sessionmaker: Sessionmaker,
    material_id: uuid.UUID | None = None,
    status: OperationsDefinitionStatus | None = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> Page[RezepturSummary]:
    rows, total = await service.list_rezepturen(
        sessionmaker, material_id=material_id, status=status, limit=limit, offset=offset
    )
    return Page(items=[_summary(r) for r in rows], total=total, limit=limit, offset=offset)


@router.get("/{rezeptur_id}", summary="Rezeptur mit Inhalt lesen", responses=READ_RESPONSES)
async def get_rezeptur(
    rezeptur_id: uuid.UUID, _: Leser, sessionmaker: Sessionmaker, response: Response
) -> RezepturOut:
    return _detail(await service.get_rezeptur(sessionmaker, rezeptur_id), response)


@router.post(
    "",
    summary="Rezeptur anlegen (nächste Version als Entwurf)",
    status_code=status.HTTP_201_CREATED,
    responses=WRITE_RESPONSES,
)
async def create_rezeptur(
    body: RezepturCreate, principal: Pfleger, sessionmaker: Sessionmaker, response: Response
) -> RezepturOut:
    detail = await service.create_rezeptur(
        sessionmaker,
        principal,
        material_id=body.material_id,
        bezeichnung=body.bezeichnung,
        ideal_leistung_je_h=body.ideal_leistung_je_h,
    )
    response.headers["Location"] = f"{router.prefix}/{detail.rezeptur.id}"
    return _detail(detail, response)


@router.patch(
    "/{rezeptur_id}",
    summary="Kopfdaten ändern: Bezeichnung, Idealleistung (nur Entwurf)",
    responses=WRITE_RESPONSES,
)
async def update_rezeptur(
    rezeptur_id: uuid.UUID,
    body: RezepturUpdate,
    principal: Pfleger,
    version: IfMatch,
    sessionmaker: Sessionmaker,
    response: Response,
) -> RezepturOut:
    detail = await service.update_kopf(
        sessionmaker, principal, rezeptur_id, version, body.bezeichnung, body.ideal_leistung_je_h
    )
    return _detail(detail, response)


@router.put(
    "/{rezeptur_id}/inhalt",
    summary="Arbeitsschritte und Stückliste ersetzen (nur Entwurf)",
    description="Schritte und Stückliste werden gemeinsam und vollständig gespeichert.",
    responses=WRITE_RESPONSES,
)
async def replace_inhalt(
    rezeptur_id: uuid.UUID,
    body: InhaltSchema,
    principal: Pfleger,
    version: IfMatch,
    sessionmaker: Sessionmaker,
    response: Response,
) -> RezepturOut:
    detail = await service.replace_inhalt(
        sessionmaker, principal, rezeptur_id, version, body.to_domain()
    )
    return _detail(detail, response)


@router.post(
    "/{rezeptur_id}/freigeben",
    summary="Entwurf freigeben",
    description="Prüft die Freigabefähigkeit; die bisher freigegebene Version wird archiviert.",
    responses=WRITE_RESPONSES,
)
async def release(
    rezeptur_id: uuid.UUID,
    principal: Freigeber,
    version: IfMatch,
    sessionmaker: Sessionmaker,
    response: Response,
) -> RezepturOut:
    return _detail(await service.release(sessionmaker, principal, rezeptur_id, version), response)


@router.post(
    "/{rezeptur_id}/archivieren",
    summary="Freigegebene Version archivieren",
    responses=WRITE_RESPONSES,
)
async def archive(
    rezeptur_id: uuid.UUID,
    principal: Freigeber,
    version: IfMatch,
    sessionmaker: Sessionmaker,
    response: Response,
) -> RezepturOut:
    return _detail(await service.archive(sessionmaker, principal, rezeptur_id, version), response)


@router.post(
    "/{rezeptur_id}/neue-version",
    summary="Neue Version als Entwurf aus dieser Version ableiten",
    status_code=status.HTTP_201_CREATED,
    responses=WRITE_RESPONSES,
)
async def new_version(
    rezeptur_id: uuid.UUID, principal: Pfleger, sessionmaker: Sessionmaker, response: Response
) -> RezepturOut:
    detail = await service.new_version(sessionmaker, principal, rezeptur_id)
    response.headers["Location"] = f"{router.prefix}/{detail.rezeptur.id}"
    return _detail(detail, response)
