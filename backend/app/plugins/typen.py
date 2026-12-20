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
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, ClassVar

from fastapi import APIRouter
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import ChangeLog, Event
from app.domain.permissions import Permission, Principal

NAME = re.compile(r"^[a-z][a-z0-9_-]{0,47}$")
SEITEN_PFAD = re.compile(r"^[a-z][a-z0-9-]{0,47}$")


@dataclass(frozen=True, slots=True)
class PluginSeite:
    """Eigene Seite eines Plugins in der Oberfläche (``/plugins/<name>/<pfad>``).

    Das Skript des Plugins (``Plugin.oberflaeche``) ist ein ES-Modul mit
    ``mount(element, kontext)``; ``kontext.seite`` nennt den Pfad der angezeigten Seite.
    """

    pfad: str
    titel: dict[str, str]
    """Menütitel je Sprache, mindestens ``de``."""
    recht: Permission = Permission.LESEN
    """Nur wer dieses Recht hat, sieht die Seite im Menü."""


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


@dataclass(frozen=True, slots=True)
class Signatur:
    """Elektronische Signatur zur laufenden Anfrage, vom Core geprüft.

    Der Unterzeichner hat sich für genau diese Anfrage neu angemeldet; die Signatur ist mit ihr
    verbraucht.
    Der Unterzeichner kann ein anderer Benutzer sein als der Angemeldete (Vier-Augen-Prinzip);
    ob das zulässig ist, entscheidet das Plugin.
    """

    unterzeichner: Principal
    bedeutung: str
    kommentar: str
    angemeldet_um: datetime
    zeitpunkt: datetime
    anforderung_id: uuid.UUID | None = None
    """Eingelöste Signaturanforderung des Cores (``nonce`` der Anmeldung)."""


AKTUELLE_SIGNATUR: ContextVar[Signatur | None] = ContextVar("mes_signatur", default=None)
"""Von der API je Anfrage gesetzt (``app.api.signatur``), beim Commit an die Plugins gereicht."""


def aktuelle_signatur() -> Signatur | None:
    """Signatur der laufenden Anfrage – für eigene Routen eines Plugins.

    Fehlt sie, kann die Route :class:`SignaturErforderlich` werfen (HTTP 428, der Client
    fragt die Signatur ab und wiederholt die Anfrage).
    """
    return AKTUELLE_SIGNATUR.get()


@dataclass
class SchreibKontext:
    """Kontext für ``before_write``. ``session`` ist die laufende Transaktion.

    Core-Tabellen nur lesen; eigene Plugin-Tabellen darf das Plugin hier beschreiben – atomar
    mit der Änderung (scheitert der Schreibvorgang, ist auch der Eintrag weg).
    """

    principal: Principal
    session: AsyncSession
    events: tuple[EventDaten, ...]
    signatur: Signatur | None = None
    """Mit der Anfrage geleistete Signatur; fehlt sie, kann das Plugin
    :class:`SignaturErforderlich` werfen."""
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
    signatur: Signatur | None = None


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
    oberflaeche: ClassVar[str | None] = None
    """Pfad zum ES-Modul für die Seiten (ausgeliefert unter ``…/<name>/oberflaeche.js``)."""
    seiten: ClassVar[tuple[PluginSeite, ...]] = ()
    """Eigene Seiten in der Oberfläche; brauchen ``oberflaeche``."""
    sessionmaker: async_sessionmaker[AsyncSession] | None = None
    """Datenbankzugriff für ``on_event`` und ``after_write``; der Core setzt ihn beim Start."""

    async def before_write(self, ctx: SchreibKontext) -> None:
        """Vor dem Commit. :class:`PluginAbgelehnt` (oder jede andere Exception) rollt zurück."""

    async def after_write(self, ctx: NachSchreibKontext) -> None:
        """Nach dem Commit. Fehler werden geloggt, der Schreibvorgang bleibt gültig."""

    async def on_event(self, event: EventDaten) -> None:
        """Je Event in ``nr``-Reihenfolge; eine Exception wiederholt dieses Event später."""

    def register_routes(self, router: APIRouter) -> None:
        """Endpunkte an ``router`` hängen (Präfix ``/api/v1/plugins/<name>``)."""
