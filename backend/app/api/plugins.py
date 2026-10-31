# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Einsicht in die geladenen Plugins und den Stand ihrer Event-Cursor."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.api.common import READ_RESPONSES
from app.api.deps import Sessionmaker
from app.api.errors import ProblemError
from app.api.security import require
from app.domain.permissions import Permission, Principal
from app.plugins.registry import PluginRegistry, hooks_von, routen_praefix
from app.plugins.zustellung import cursor_stand

router = APIRouter(prefix="/api/v1/plugins", tags=["plugins"])

Leser = Annotated[Principal, Depends(require(Permission.LESEN))]


class CursorOut(BaseModel):
    nr: int
    rueckstand: int
    """Events nach dem Cursor, die noch nicht verarbeitet sind (vor dem Typ-Filter)."""
    versuche: int
    naechster_versuch: datetime
    letzter_fehler: str | None
    aktualisiert_am: datetime


class SeiteOut(BaseModel):
    pfad: str
    titel: dict[str, str]


class PluginOut(BaseModel):
    name: str
    version: str
    beschreibung: str
    hooks: list[str]
    event_typen: list[str] | None
    routen: str | None
    cursor: CursorOut | None
    """Nur bei ``on_event``; ``None``, solange der erste Durchgang aussteht."""
    skript: str | None = None
    """URL des ES-Moduls für die Seiten des Plugins."""
    seiten: list[SeiteOut] = []
    """Seiten, die der angemeldete Benutzer sehen darf."""


@router.get("", responses=READ_RESPONSES, summary="Geladene Plugins")
async def list_plugins(
    request: Request, benutzer: Leser, sessionmaker: Sessionmaker
) -> list[PluginOut]:
    registry: PluginRegistry = request.app.state.plugins
    stand = await cursor_stand(sessionmaker, [p.name for p in registry.mit_hook("on_event")])
    result = []
    for p in registry.plugins:
        hooks = hooks_von(p)
        cursor = stand.get(p.name)
        result.append(
            PluginOut(
                name=p.name,
                version=p.version,
                beschreibung=p.beschreibung,
                hooks=list(hooks),
                event_typen=sorted(p.event_typen) if p.event_typen is not None else None,
                routen=routen_praefix(p) if "register_routes" in hooks else None,
                cursor=CursorOut.model_validate(cursor, from_attributes=True) if cursor else None,
                skript=f"{routen_praefix(p)}/oberflaeche.js" if p.oberflaeche else None,
                seiten=[
                    SeiteOut(pfad=s.pfad, titel=s.titel)
                    for s in p.seiten
                    if s.recht in benutzer.permissions
                ],
            )
        )
    return result


@router.get(
    "/{name}/oberflaeche.js",
    summary="ES-Modul mit den Seiten eines Plugins",
    response_class=FileResponse,
    responses={404: {"description": "Plugin ohne Oberfläche"}},
)
async def oberflaeche(name: str, request: Request) -> FileResponse:
    # Ohne Anmeldung: Programmcode, keine Daten – die Seiten holen ihre Daten über die API.
    registry: PluginRegistry = request.app.state.plugins
    plugin = next((p for p in registry.plugins if p.name == name), None)
    if plugin is None or not plugin.oberflaeche:
        raise ProblemError(404, "Nicht gefunden", f"Plugin {name} hat keine Oberfläche")
    return FileResponse(
        plugin.oberflaeche, media_type="text/javascript", headers={"Cache-Control": "no-cache"}
    )
