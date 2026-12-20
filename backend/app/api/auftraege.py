# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fertigungsaufträge: Import (CSV, REST, ERP), Liste, Freigabe."""

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response, UploadFile, status
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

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
from app.api.errors import ProblemError
from app.api.security import require
from app.config import Settings
from app.domain.auftrag import AuftragsZeile, ZeilenErgebnis
from app.domain.enums import ImportErgebnis, ImportQuelle, JobOrderStatus
from app.domain.permissions import Permission, Principal
from app.integrations.csv_auftraege import parse_csv
from app.integrations.csv_datei import CsvDateiFehler
from app.integrations.erp import AuftragsQuelle
from app.services import auftraege as service

router = APIRouter(prefix="/api/v1/auftraege", tags=["aufträge"])

Leser = Annotated[Principal, Depends(require(Permission.LESEN))]
Planer = Annotated[Principal, Depends(require(Permission.AUFTRAG_PLANEN))]
Importeur = Annotated[Principal, Depends(require(Permission.AUFTRAG_IMPORTIEREN))]
Probelauf = Annotated[
    bool, Query(description="Nur prüfen und Ergebnis je Zeile zeigen, nichts speichern")
]

IMPORT_RESPONSES: dict[int | str, dict[str, object]] = {
    **WRITE_RESPONSES,
    status.HTTP_413_CONTENT_TOO_LARGE: {"description": "Datei bzw. Liste zu groß"},
}


def get_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_erp_quelle(request: Request) -> AuftragsQuelle | None:
    quelle: AuftragsQuelle | None = request.app.state.erp_quelle
    return quelle


SettingsDep = Annotated[Settings, Depends(get_settings)]
ErpQuelle = Annotated[AuftragsQuelle | None, Depends(get_erp_quelle)]


# ---------- Schemas ----------


class ImportZeile(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    erp_nr: str = Field(min_length=1, max_length=64, examples=["1000123"])
    material: str = Field(min_length=1, max_length=64, examples=["100-4711"])
    menge: Menge = Field(examples=["1200"])
    einheit: str = Field(min_length=1, max_length=16, examples=["kg"])
    termin: AwareDatetime | None = Field(None, examples=["2026-11-02T06:00:00+01:00"])
    linie: str | None = Field(None, max_length=512, examples=["werk1/mischerei/linie1"])


class ImportAnfrage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    zeilen: list[ImportZeile] = Field(min_length=1)


class ZeilenErgebnisOut(BaseModel):
    zeile: int
    erp_nr: str
    ergebnis: ImportErgebnis
    meldung: str = ""


class ImportBerichtOut(BaseModel):
    lauf_id: uuid.UUID | None = Field(description="Leer im Probelauf")
    probelauf: bool
    zaehler: dict[str, int]
    zeilen: list[ZeilenErgebnisOut]


class AuftragOut(BaseModel):
    id: uuid.UUID
    erp_nr: str
    status: JobOrderStatus
    sollmenge: Menge
    einheit: str
    termin: datetime | None
    material_id: uuid.UUID
    material_nummer: str
    material_bezeichnung: str
    rezeptur_id: uuid.UUID
    rezeptur_version_nr: int
    equipment_id: uuid.UUID | None
    linie: str | None = Field(description="UNS-Pfad der zugeordneten Linie/Maschine")
    version: int = Field(description="Für If-Match bei Freigabe/Abbruch")
    geaendert_am: datetime


class ImportLaufOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    zeitpunkt: datetime
    quelle: ImportQuelle
    benutzer: str
    dateiname: str | None
    zaehler: dict[str, int]
    meldungen: list[dict[str, Any]]


class ErpInfo(BaseModel):
    adapter: str
    name: str | None
    automatischer_abruf_s: float | None


def _bericht(bericht: service.ImportBericht) -> ImportBerichtOut:
    return ImportBerichtOut(
        lauf_id=bericht.lauf_id,
        probelauf=bericht.probelauf,
        zaehler=bericht.zaehler,
        zeilen=[ZeilenErgebnisOut(**_ergebnis(e)) for e in bericht.zeilen],
    )


def _ergebnis(e: ZeilenErgebnis) -> dict[str, Any]:
    return {"zeile": e.zeile, "erp_nr": e.erp_nr, "ergebnis": e.ergebnis, "meldung": e.meldung}


def _auftrag(u: service.AuftragUebersicht) -> AuftragOut:
    a = u.auftrag
    return AuftragOut(
        id=a.id,
        erp_nr=a.erp_nr,
        status=JobOrderStatus(a.status),
        sollmenge=a.sollmenge,
        einheit=u.material.einheit,
        termin=a.termin,
        material_id=u.material.id,
        material_nummer=u.material.nummer,
        material_bezeichnung=u.material.bezeichnung,
        rezeptur_id=u.rezeptur.id,
        rezeptur_version_nr=u.rezeptur.version_nr,
        equipment_id=a.equipment_id,
        linie=u.equipment.uns_pfad if u.equipment else None,
        version=a.version,
        geaendert_am=a.geaendert_am,
    )


def _zu_gross(was: str) -> ProblemError:
    return ProblemError(status.HTTP_413_CONTENT_TOO_LARGE, "Zu groß", was)


async def lies_upload(datei: UploadFile, settings: Settings) -> bytes:
    data = await datei.read(settings.import_max_bytes + 1)
    if len(data) > settings.import_max_bytes:
        raise _zu_gross(f"Höchstens {settings.import_max_bytes // (1024 * 1024)} MB je Datei")
    return data


def nicht_lesbar(exc: CsvDateiFehler) -> ProblemError:
    return ProblemError(status.HTTP_422_UNPROCESSABLE_CONTENT, "Datei nicht lesbar", str(exc))


# ---------- Import ----------


@router.post(
    "/import",
    summary="Aufträge importieren (JSON, z. B. aus ERP-Middleware)",
    description="Ergebnis je Zeile; vorhandene Aufträge werden aktualisiert, nicht dupliziert.",
    responses=IMPORT_RESPONSES,
)
async def import_json(
    body: ImportAnfrage,
    principal: Importeur,
    sessionmaker: Sessionmaker,
    settings: SettingsDep,
    probelauf: Probelauf = False,
) -> ImportBerichtOut:
    if len(body.zeilen) > settings.import_max_zeilen:
        raise _zu_gross(f"Höchstens {settings.import_max_zeilen} Zeilen je Anfrage")
    zeilen = [
        AuftragsZeile(
            zeile=i,
            erp_nr=z.erp_nr,
            material_nummer=z.material,
            sollmenge=z.menge,
            einheit=z.einheit,
            termin=z.termin,
            linie=z.linie,
        )
        for i, z in enumerate(body.zeilen, start=1)
    ]
    bericht = await service.import_zeilen(
        sessionmaker, principal, quelle=ImportQuelle.REST, zeilen=zeilen, probelauf=probelauf
    )
    return _bericht(bericht)


@router.post(
    "/import/csv",
    summary="Aufträge aus CSV importieren",
    description=(
        "Semikolon, Dezimalkomma, Datum TT.MM.JJJJ [HH:MM], UTF-8 oder Windows-1252. "
        "Spalten standardmäßig: Auftrag;Material;Menge;Einheit;Termin;Linie."
    ),
    responses=IMPORT_RESPONSES,
)
async def import_csv(
    datei: UploadFile,
    principal: Importeur,
    sessionmaker: Sessionmaker,
    settings: SettingsDep,
    probelauf: Probelauf = False,
) -> ImportBerichtOut:
    data = await lies_upload(datei, settings)
    try:
        zeilen, fehler = parse_csv(
            data,
            spalten=settings.csv_spalten,
            trennzeichen=settings.csv_trennzeichen,
            zeitzone=settings.zeitzone,
            max_zeilen=settings.import_max_zeilen,
        )
    except CsvDateiFehler as exc:
        raise nicht_lesbar(exc) from exc
    bericht = await service.import_zeilen(
        sessionmaker,
        principal,
        quelle=ImportQuelle.CSV,
        zeilen=zeilen,
        vorab=fehler,
        probelauf=probelauf,
        dateiname=datei.filename,
    )
    return _bericht(bericht)


@router.get("/erp", summary="Konfigurierte ERP-Anbindung", responses=READ_RESPONSES)
async def erp_info(_: Importeur, settings: SettingsDep, quelle: ErpQuelle) -> ErpInfo:
    return ErpInfo(
        adapter=settings.erp_adapter,
        name=quelle.name if quelle else None,
        automatischer_abruf_s=settings.erp_abruf_intervall_s if quelle else None,
    )


@router.post("/abruf", summary="Offene Aufträge aus dem ERP abrufen", responses=IMPORT_RESPONSES)
async def erp_abruf(
    principal: Importeur,
    sessionmaker: Sessionmaker,
    quelle: ErpQuelle,
    probelauf: Probelauf = False,
) -> ImportBerichtOut:
    if quelle is None:
        raise ProblemError(
            status.HTTP_409_CONFLICT,
            "Keine ERP-Anbindung",
            "MES_ERP_ADAPTER ist nicht konfiguriert",
        )
    return _bericht(await service.abrufen(sessionmaker, principal, quelle, probelauf=probelauf))


@router.get("/importe", summary="Letzte Importläufe", responses=READ_RESPONSES)
async def importe(
    _: Planer,
    sessionmaker: Sessionmaker,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[ImportLaufOut]:
    return [
        ImportLaufOut.model_validate(lauf)
        for lauf in await service.list_importe(sessionmaker, limit=limit)
    ]


# ---------- Liste und Status ----------


@router.get("", summary="Aufträge auflisten", responses=READ_RESPONSES)
async def list_auftraege(
    _: Leser,
    sessionmaker: Sessionmaker,
    status: JobOrderStatus | None = None,
    equipment_id: uuid.UUID | None = None,
    suche: Annotated[str | None, Query(max_length=100, description="ERP- oder Materialnr.")] = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> Page[AuftragOut]:
    rows, total = await service.list_auftraege(
        sessionmaker,
        status=status,
        equipment_id=equipment_id,
        suche=suche,
        limit=limit,
        offset=offset,
    )
    return Page(items=[_auftrag(r) for r in rows], total=total, limit=limit, offset=offset)


@router.get("/{auftrag_id}", summary="Auftrag lesen", responses=READ_RESPONSES)
async def get_auftrag(
    auftrag_id: uuid.UUID, _: Leser, sessionmaker: Sessionmaker, response: Response
) -> AuftragOut:
    u = await service.get_auftrag(sessionmaker, auftrag_id)
    set_etag(response, u.auftrag.version)
    return _auftrag(u)


async def _wechsel(
    auftrag_id: uuid.UUID,
    version: int,
    principal: Principal,
    sessionmaker: Sessionmaker,
    response: Response,
    ziel: JobOrderStatus,
) -> AuftragOut:
    u = await service.statuswechsel(sessionmaker, principal, auftrag_id, version, ziel)
    set_etag(response, u.auftrag.version)
    return _auftrag(u)


@router.post(
    "/{auftrag_id}/freigeben", summary="Für die Fertigung freigeben", responses=WRITE_RESPONSES
)
async def freigeben(
    auftrag_id: uuid.UUID,
    principal: Planer,
    version: IfMatch,
    sessionmaker: Sessionmaker,
    response: Response,
) -> AuftragOut:
    return await _wechsel(
        auftrag_id, version, principal, sessionmaker, response, JobOrderStatus.FREIGEGEBEN
    )


@router.post("/{auftrag_id}/abbrechen", summary="Auftrag abbrechen", responses=WRITE_RESPONSES)
async def abbrechen(
    auftrag_id: uuid.UUID,
    principal: Planer,
    version: IfMatch,
    sessionmaker: Sessionmaker,
    response: Response,
) -> AuftragOut:
    return await _wechsel(
        auftrag_id, version, principal, sessionmaker, response, JobOrderStatus.ABGEBROCHEN
    )
