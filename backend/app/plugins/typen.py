# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Plugin-Basisklasse und Kontextobjekte (öffentlich über :mod:`app.plugins.api`).

Ein Plugin erbt von :class:`Plugin` und überschreibt die Hooks, die es braucht:

* ``before_write`` – in der Schreibtransaktion, vor dem Commit; :class:`PluginAbgelehnt`
  bricht die Transaktion ab (HTTP 422).
* ``after_write`` – nach dem Commit, höchstens einmal; Fehler werden nur geloggt.
* ``on_event`` – liest die Event-Tabelle mit eigenem Cursor, mindestens einmal, mit Backoff.
* ``register_routes`` – eigene Endpunkte unter ``/api/v1/plugins/<name>``.
"""

import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, ClassVar

from fastapi import APIRouter
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ChangeLog, Event
from app.domain.permissions import Principal

NAME = re.compile(r"^[a-z][a-z0-9_-]{0,47}$")


@dataclass(frozen=True, slots=True)
class EventDaten:
    """Domain-Event, wie es ein Plugin sieht. ``nr`` ist ab dem Flush gesetzt."""

    typ: str
    payload: dict[str, Any]
    equipment_id: uuid.UUID | None
    job_order_id: uuid.UUID | None
    user_id: uuid.UUID | None
    nr: int | None
    zeitstempel: datetime | None

    @classmethod
    def aus(cls, e: Event) -> "EventDaten":
        return cls(
            typ=e.typ,
            payload=dict(e.payload or {}),
            equipment_id=e.equipment_id,
            job_order_id=e.job_order_id,
            user_id=e.user_id,
            nr=e.nr,
            zeitstempel=e.zeitstempel,
        )


@dataclass(frozen=True, slots=True)
class Aenderung:
    """Eine Zeile aus dem Änderungslog dieser Transaktion (alt/neu wie im Trigger)."""

    tabelle: str
    aktion: str
    datensatz_id: uuid.UUID
    alt: dict[str, Any] | None
    neu: dict[str, Any] | None


async def aenderungen_der_transaktion(session: AsyncSession) -> tuple[Aenderung, ...]:
    zeilen = await session.scalars(
        select(ChangeLog)
        .where(ChangeLog.transaktion_id == func.txid_current())
        .order_by(ChangeLog.id)
    )
    return tuple(
        Aenderung(
            tabelle=z.tabelle, aktion=z.aktion, datensatz_id=z.datensatz_id, alt=z.alt, neu=z.neu
        )
        for z in zeilen
    )


@dataclass
class SchreibKontext:
    """Kontext für ``before_write``. ``session`` ist die laufende Transaktion – nur lesen."""

    principal: Principal
    session: AsyncSession
    events: tuple[EventDaten, ...]
    _aenderungen: tuple[Aenderung, ...] | None = field(default=None, repr=False)

    async def aenderungen(self) -> tuple[Aenderung, ...]:
        """Änderungen an Stammdaten und Aufträgen (Änderungslog), erst bei Bedarf gelesen."""
        if self._aenderungen is None:
            self._aenderungen = await aenderungen_der_transaktion(self.session)
        return self._aenderungen


@dataclass(frozen=True, slots=True)
class NachSchreibKontext:
    """Kontext für ``after_write``: was soeben festgeschrieben wurde."""

    principal: Principal
    events: tuple[EventDaten, ...]
    aenderungen: tuple[Aenderung, ...]


class Plugin:
    """Basisklasse; nicht überschriebene Hooks werden nie aufgerufen."""

    name: ClassVar[str]
    """Eindeutig, ``[a-z][a-z0-9_-]*`` – Präfix der Routen und Name des Event-Cursors."""
    version: ClassVar[str] = "0"
    beschreibung: ClassVar[str] = ""
    event_typen: ClassVar[frozenset[str] | None] = None
    """Nur diese Event-Typen erreichen ``on_event``; ``None`` = alle."""
    migrationen: ClassVar[str | None] = None
    """Ordner mit einer eigenen Alembic-Kette (siehe :mod:`app.plugins.migrationen`)."""

    async def before_write(self, ctx: SchreibKontext) -> None:
        """Vor dem Commit. :class:`PluginAbgelehnt` (oder jede andere Exception) rollt zurück."""

    async def after_write(self, ctx: NachSchreibKontext) -> None:
        """Nach dem Commit. Fehler werden geloggt, der Schreibvorgang bleibt gültig."""

    async def on_event(self, event: EventDaten) -> None:
        """Je Event in ``nr``-Reihenfolge; eine Exception wiederholt dieses Event später."""

    def register_routes(self, router: APIRouter) -> None:
        """Endpunkte an ``router`` hängen (Präfix ``/api/v1/plugins/<name>``)."""
