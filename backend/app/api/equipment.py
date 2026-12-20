# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Equipment-Hierarchie. Der UNS-Pfad ist zugleich die MQTT-Topic-Wurzel."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Response, UploadFile, status
from pydantic import BaseModel, ConfigDict, Field

from app.api.auftraege import (
    IMPORT_RESPONSES,
    Probelauf,
    SettingsDep,
    lies_upload,
    nicht_lesbar,
)
from app.api.common import READ_RESPONSES, WRITE_RESPONSES, IfMatch, set_etag
from app.api.deps import Sessionmaker
from app.api.security import require
from app.domain.anlagenimport import BEZEICHNUNG_MAX, KENNUNG_MAX
from app.domain.enums import EquipmentType, ImportErgebnis
from app.domain.permissions import Permission, Principal
from app.integrations.csv_anlagen import VORLAGE, parse_anlagen
from app.integrations.csv_datei import CsvDateiFehler
from app.services import equipment as service

router = APIRouter(prefix="/api/v1/equipment", tags=["stammdaten: equipment"])

Leser = Annotated[Principal, Depends(require(Permission.LESEN))]
Pfleger = Annotated[Principal, Depends(require(Permission.STAMMDATEN_PFLEGEN))]


class EquipmentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    parent_id: uuid.UUID | None = Field(None, description="Leer nur für ein Werk")
    typ: EquipmentType
    kennung: str = Field(
        min_length=1,
        max_length=KENNUNG_MAX,
        pattern=r"^[a-z0-9][a-z0-9_-]*$",
        description="Pfadsegment im UNS/MQTT, nach dem Anlegen unveränderlich",
        examples=["mischer1"],
    )
    bezeichnung: str = Field(min_length=1, max_length=BEZEICHNUNG_MAX, examples=["Mischer 1"])


class EquipmentUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    bezeichnung: str | None = Field(None, min_length=1, max_length=BEZEICHNUNG_MAX)
    aktiv: bool | None = None


class EquipmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    parent_id: uuid.UUID | None
    typ: EquipmentType
    kennung: str
    bezeichnung: str
    uns_pfad: str
    aktiv: bool
    version: int
    erstellt_am: datetime
    geaendert_am: datetime


@router.get(
    "",
    summary="Alle Equipments (flach, nach UNS-Pfad sortiert)",
    description="Der Baum ergibt sich über parent_id.",
    responses=READ_RESPONSES,
)
async def list_equipment(
    _: Leser, sessionmaker: Sessionmaker, aktiv: bool | None = None
) -> list[EquipmentOut]:
    rows = await service.list_equipment(sessionmaker, aktiv=aktiv)
    return [EquipmentOut.model_validate(r) for r in rows]


class AnlagenImportZeile(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    zeile: int = Field(description="Zeilennummer der Datei, die Kopfzeile ist Zeile 1")
    kennung: str
    uns_pfad: str | None = Field(description="Leer bei fehlerhaften Zeilen")
    ergebnis: ImportErgebnis
    meldung: str


class AnlagenImportBericht(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    probelauf: bool
    zaehler: dict[str, int]
    zeilen: list[AnlagenImportZeile]


@router.post(
    "/import/csv",
    summary="Equipment aus CSV importieren",
    description=(
        "Spalten: Ebene;Kennung;Bezeichnung;Übergeordnet (Kennung oder Pfad, auch aus derselben "
        "Datei). Semikolon oder Komma, UTF-8 oder Windows-1252. Fehlerfreie Zeilen werden "
        "angelegt, Vorhandenes wird nicht geändert."
    ),
    responses=IMPORT_RESPONSES,
)
async def import_csv(
    datei: UploadFile,
    principal: Pfleger,
    sessionmaker: Sessionmaker,
    settings: SettingsDep,
    probelauf: Probelauf = False,
) -> AnlagenImportBericht:
    data = await lies_upload(datei, settings)
    try:
        zeilen = parse_anlagen(data, max_zeilen=settings.import_max_zeilen)
    except CsvDateiFehler as exc:
        raise nicht_lesbar(exc) from exc
    bericht = await service.import_equipment(sessionmaker, principal, zeilen, probelauf=probelauf)
    return AnlagenImportBericht.model_validate(bericht)


@router.get(
    "/import/vorlage",
    summary="CSV-Vorlage für den Import",
    response_class=Response,
    responses={
        **READ_RESPONSES,
        status.HTTP_200_OK: {"content": {"text/csv": {}}, "description": "CSV mit Beispielzeilen"},
    },
)
async def import_vorlage(_: Pfleger) -> Response:
    return Response(VORLAGE, media_type="text/csv; charset=utf-8")


@router.get("/{equipment_id}", summary="Equipment lesen", responses=READ_RESPONSES)
async def get_equipment(
    equipment_id: uuid.UUID, _: Leser, sessionmaker: Sessionmaker, response: Response
) -> EquipmentOut:
    equipment = await service.get_equipment(sessionmaker, equipment_id)
    set_etag(response, equipment.version)
    return EquipmentOut.model_validate(equipment)


@router.post(
    "", summary="Equipment anlegen", status_code=status.HTTP_201_CREATED, responses=WRITE_RESPONSES
)
async def create_equipment(
    body: EquipmentCreate, principal: Pfleger, sessionmaker: Sessionmaker, response: Response
) -> EquipmentOut:
    equipment = await service.create_equipment(
        sessionmaker,
        principal,
        parent_id=body.parent_id,
        typ=body.typ,
        kennung=body.kennung,
        bezeichnung=body.bezeichnung,
    )
    set_etag(response, equipment.version)
    response.headers["Location"] = f"{router.prefix}/{equipment.id}"
    return EquipmentOut.model_validate(equipment)


@router.patch(
    "/{equipment_id}", summary="Equipment umbenennen oder deaktivieren", responses=WRITE_RESPONSES
)
async def update_equipment(
    equipment_id: uuid.UUID,
    body: EquipmentUpdate,
    principal: Pfleger,
    version: IfMatch,
    sessionmaker: Sessionmaker,
    response: Response,
) -> EquipmentOut:
    equipment = await service.update_equipment(
        sessionmaker, principal, equipment_id, version, body.model_dump(exclude_unset=True)
    )
    set_etag(response, equipment.version)
    return EquipmentOut.model_validate(equipment)
