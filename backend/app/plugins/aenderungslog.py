# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Lesender Zugriff auf den Änderungslog für Plugins (öffentlich über :mod:`app.plugins.api`).

Der Log ist append-only und wird nur per Trigger befüllt; Plugins lesen ihn hierüber, ohne
die Core-Tabelle direkt zu kennen (z. B. für einen Audit Trail).
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import AUDITED_TABLES, ChangeLog

AUDIT_TABELLEN: tuple[str, ...] = AUDITED_TABLES
"""Tabellen, deren Änderungen der Log festhält."""


@dataclass(frozen=True, slots=True)
class LogEintrag:
    """Eine Zeile des Änderungslogs; bei UPDATE nur die geänderten Felder in ``alt``/``neu``."""

    id: int
    zeitpunkt: datetime
    benutzer: str
    aktion: str
    tabelle: str
    datensatz_id: uuid.UUID
    alt: dict[str, Any] | None
    neu: dict[str, Any] | None
    transaktion_id: int


@dataclass(frozen=True, slots=True)
class LogFilter:
    tabelle: str | None = None
    datensatz_id: uuid.UUID | None = None
    benutzer: str | None = None
    """Teil des Benutzernamens, ohne Groß-/Kleinschreibung."""
    von: datetime | None = None
    bis: datetime | None = None
    """Ausschließlich."""
    transaktion_id: int | None = None
    """Alle Änderungen einer Transaktion (z. B. zum Prüfen einer Signatur)."""


def _gefiltert(query: Select[Any], f: LogFilter) -> Select[Any]:
    if f.tabelle:
        query = query.where(ChangeLog.tabelle == f.tabelle)
    if f.datensatz_id:
        query = query.where(ChangeLog.datensatz_id == f.datensatz_id)
    if f.benutzer:
        query = query.where(ChangeLog.benutzer.icontains(f.benutzer, autoescape=True))
    if f.von:
        query = query.where(ChangeLog.zeitpunkt >= f.von)
    if f.bis:
        query = query.where(ChangeLog.zeitpunkt < f.bis)
    if f.transaktion_id is not None:
        query = query.where(ChangeLog.transaktion_id == f.transaktion_id)
    return query


async def aenderungslog_lesen(
    sessionmaker: async_sessionmaker[AsyncSession],
    filter: LogFilter = LogFilter(),  # noqa: B008 – unveränderlich
    *,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[LogEintrag], int]:
    """Neueste zuerst; Rückgabe: Seite und Gesamtzahl der Treffer."""
    async with sessionmaker() as session:
        total = await session.scalar(_gefiltert(select(func.count(ChangeLog.id)), filter))
        zeilen = await session.scalars(
            _gefiltert(select(ChangeLog), filter)
            .order_by(ChangeLog.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return [
            LogEintrag(
                id=z.id,
                zeitpunkt=z.zeitpunkt,
                benutzer=z.benutzer,
                aktion=z.aktion,
                tabelle=z.tabelle,
                datensatz_id=z.datensatz_id,
                alt=z.alt,
                neu=z.neu,
                transaktion_id=z.transaktion_id,
            )
            for z in zeilen
        ], total or 0
