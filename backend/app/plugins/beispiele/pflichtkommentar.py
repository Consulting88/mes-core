# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Beispiel-Plugin „Pflichtkommentar“ – Vorstufe für Compliance-Regeln.

* ``before_write``: Ausschuss über der Schwelle ohne Kommentar wird abgelehnt.
* ``after_write``: zählt die geprüften Mengenbuchungen.
* ``on_event``: merkt sich die letzten Ausschussmeldungen samt Begründung.
* ``register_routes``: ``GET /api/v1/plugins/pflichtkommentar/ausschuss`` (Recht ``lesen``).
* Oberfläche: Seite „Ausschussbegründungen“ (``oberflaeche/pflichtkommentar.js``).

Aktivieren: ``MES_PLUGINS=["app.plugins.beispiele.pflichtkommentar:erstellen"]``,
Schwelle über ``MES_PFLICHTKOMMENTAR_SCHWELLE`` (Standard 0 = jeder Ausschuss).
Die Meldungen liegen nur im Speicher; nach einem Neustart beginnt die Liste leer.
"""

import os
import uuid
from collections import deque
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.plugins.api import (
    EventDaten,
    NachSchreibKontext,
    Permission,
    Plugin,
    PluginAbgelehnt,
    PluginSeite,
    Principal,
    SchreibKontext,
    berechtigung,
)

EVENT = "menge.gebucht"


class Ausschussmeldung(BaseModel):
    nr: int | None
    zeitpunkt: datetime | None
    auftrag_id: uuid.UUID | None
    erp_nr: str
    ausschuss: Decimal
    kommentar: str
    benutzer: str


class Bericht(BaseModel):
    schwelle: Decimal
    geprueft: int
    """Mengenbuchungen seit dem Start, die ``before_write`` durchgelassen hat."""
    meldungen: list[Ausschussmeldung]
    """Neueste zuerst."""


def _ausschuss(event: EventDaten) -> Decimal:
    return Decimal(str(event.payload.get("ausschuss", "0")))


class Pflichtkommentar(Plugin):
    name = "pflichtkommentar"
    version = "1.0"
    beschreibung = "Ausschuss muss begründet werden; zeigt die letzten Begründungen."
    event_typen = frozenset({EVENT})
    oberflaeche = str(Path(__file__).parent / "oberflaeche" / "pflichtkommentar.js")
    seiten = (PluginSeite("ausschuss", {"de": "Ausschussbegründungen", "en": "Scrap reasons"}),)

    def __init__(self, schwelle: Decimal = Decimal(0), max_meldungen: int = 50) -> None:
        self.schwelle = schwelle
        self.geprueft = 0
        self.meldungen: deque[Ausschussmeldung] = deque(maxlen=max_meldungen)

    async def before_write(self, ctx: SchreibKontext) -> None:
        for event in ctx.events:
            if event.typ != EVENT or _ausschuss(event) <= self.schwelle:
                continue
            if not str(event.payload.get("kommentar", "")).strip():
                raise PluginAbgelehnt(
                    f"Ausschuss über {self.schwelle} bitte im Kommentar begründen",
                    feld="kommentar",
                )

    async def after_write(self, ctx: NachSchreibKontext) -> None:
        self.geprueft += sum(1 for e in ctx.events if e.typ == EVENT)

    async def on_event(self, event: EventDaten) -> None:
        if _ausschuss(event) <= 0:
            return
        self.meldungen.appendleft(
            Ausschussmeldung(
                nr=event.nr,
                zeitpunkt=event.zeitstempel,
                auftrag_id=event.job_order_id,
                erp_nr=str(event.payload.get("erp_nr", "")),
                ausschuss=_ausschuss(event),
                kommentar=str(event.payload.get("kommentar", "")),
                benutzer=str(event.payload.get("benutzer", "")),
            )
        )

    def register_routes(self, router: APIRouter) -> None:
        @router.get("/ausschuss", summary="Letzte Ausschussmeldungen mit Begründung")
        async def ausschuss(
            _: Annotated[Principal, Depends(berechtigung(Permission.LESEN))],
        ) -> Bericht:
            return Bericht(
                schwelle=self.schwelle, geprueft=self.geprueft, meldungen=list(self.meldungen)
            )


def erstellen() -> Pflichtkommentar:
    return Pflichtkommentar(Decimal(os.environ.get("MES_PFLICHTKOMMENTAR_SCHWELLE", "0")))
