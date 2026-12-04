# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Leitstand (Feinplanung): Warteschlangen je Linie, Reihenfolge, Vorwärtsterminierung."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Path
from pydantic import BaseModel, ConfigDict, Field

from app.api.auftraege import AuftragOut, _auftrag, get_settings
from app.api.common import READ_RESPONSES, WRITE_RESPONSES, IfMatch, Menge
from app.api.deps import Sessionmaker
from app.api.security import require
from app.config import Settings
from app.domain.enums import EquipmentType
from app.domain.permissions import Permission, Principal
from app.services import leitstand as service

router = APIRouter(prefix="/api/v1/leitstand", tags=["leitstand"])

Leser = Annotated[Principal, Depends(require(Permission.LESEN))]
Planer = Annotated[Principal, Depends(require(Permission.AUFTRAG_PLANEN))]
Einstellungen = Annotated[Settings, Depends(get_settings)]


class LeitstandKarteOut(BaseModel):
    auftrag: AuftragOut
    istmenge: Menge = Field(description="Bisher gebuchte Gutmenge (laufender Auftrag)")
    plan_start: datetime | None = Field(description="Geplanter Start (Vorwärtsterminierung)")
    plan_ende: datetime | None
    terminiert: bool = Field(
        description="Falsch, wenn die Dauer unbekannt ist (Ideal-Leistung der Rezeptur fehlt, "
        "auch bei einem Vorgänger) oder jenseits des Planungshorizonts liegt"
    )
    gefaehrdet: bool = Field(description="Geplantes Ende liegt nach dem Termin")


class LeitstandLinieOut(BaseModel):
    equipment_id: uuid.UUID
    typ: EquipmentType
    bezeichnung: str
    uns_pfad: str
    aktiv: LeitstandKarteOut | None = Field(description="Laufender/unterbrochener Auftrag")
    warteschlange: list[LeitstandKarteOut]


class LeitstandOut(BaseModel):
    jetzt: datetime
    linien: list[LeitstandLinieOut]
    nicht_eingeplant: list[LeitstandKarteOut] = Field(
        description="Angelegte und freigegebene Aufträge ohne Linie"
    )


class Position(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    version: int = Field(description="Version aus dem Leitstand (Optimistic Locking)")


class ReihenfolgeAnfrage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    auftraege: list[Position] = Field(
        max_length=500,
        description="Komplette Warteschlange der Linie in der gewünschten Reihenfolge",
    )


def _karte(k: service.Karte) -> LeitstandKarteOut:
    return LeitstandKarteOut(
        auftrag=_auftrag(k.uebersicht),
        istmenge=k.istmenge,
        plan_start=k.plan.start if k.plan else None,
        plan_ende=k.plan.ende if k.plan else None,
        terminiert=bool(k.plan and k.plan.ende),
        gefaehrdet=bool(k.plan and k.plan.gefaehrdet),
    )


def _out(s: service.Leitstand) -> LeitstandOut:
    return LeitstandOut(
        jetzt=s.jetzt,
        linien=[
            LeitstandLinieOut(
                equipment_id=lp.linie.id,
                typ=EquipmentType(lp.linie.typ),
                bezeichnung=lp.linie.bezeichnung,
                uns_pfad=lp.linie.uns_pfad,
                aktiv=_karte(lp.aktiv) if lp.aktiv else None,
                warteschlange=[_karte(k) for k in lp.warteschlange],
            )
            for lp in s.linien
        ],
        nicht_eingeplant=[_karte(k) for k in s.nicht_eingeplant],
    )


async def _laden(sm: Sessionmaker, settings: Settings) -> LeitstandOut:
    return _out(
        await service.leitstand(sm, schichten=settings.schichtmodell, zone=settings.werkszone)
    )


@router.get(
    "",
    summary="Leitstand: Warteschlangen je Linie mit Plan-Zeiten",
    description="Je Linie der laufende Auftrag und die eingeplanten Aufträge in Reihenfolge, "
    "vorwärts terminiert in Schichtzeiten (Restmenge ÷ Ideal-Leistung der Rezeptur), dazu die "
    "angelegten und freigegebenen Aufträge ohne Linie.",
    responses=READ_RESPONSES,
)
async def leitstand(_: Leser, sessionmaker: Sessionmaker, settings: Einstellungen) -> LeitstandOut:
    return await _laden(sessionmaker, settings)


@router.post(
    "/linien/{linie_id}/reihenfolge",
    summary="Reihenfolge einer Linie festlegen",
    description="Komplette Warteschlange der Linie; Aufträge anderer Linien oder ohne Linie "
    "werden dabei hierher verschoben. Nur angelegte und freigegebene Aufträge. Fehlt ein "
    "eingeplanter Auftrag der Linie, war die Ansicht veraltet (409).",
    responses=WRITE_RESPONSES,
)
async def reihenfolge(
    linie_id: Annotated[uuid.UUID, Path(description="ID der Linie bzw. Maschine")],
    body: ReihenfolgeAnfrage,
    principal: Planer,
    sessionmaker: Sessionmaker,
    settings: Einstellungen,
) -> LeitstandOut:
    await service.reihenfolge_setzen(
        sessionmaker, principal, linie_id, [(p.id, p.version) for p in body.auftraege]
    )
    return await _laden(sessionmaker, settings)


@router.post(
    "/auftraege/{auftrag_id}/ausplanen",
    summary="Auftrag ausplanen",
    description="Nimmt einen angelegten oder freigegebenen Auftrag von seiner Linie.",
    responses=WRITE_RESPONSES,
)
async def ausplanen(
    auftrag_id: Annotated[uuid.UUID, Path(description="ID des Auftrags")],
    version: IfMatch,
    principal: Planer,
    sessionmaker: Sessionmaker,
    settings: Einstellungen,
) -> LeitstandOut:
    await service.ausplanen(sessionmaker, principal, auftrag_id, version)
    return await _laden(sessionmaker, settings)
