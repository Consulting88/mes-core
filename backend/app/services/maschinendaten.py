# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Lesen der Maschinendaten: aktuelle Werte, verdichteter Verlauf, Edge-Status."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import DateTime, Interval, Uuid, bindparam, func, or_, select, text

from app.db.models import EdgeStatus, Equipment, TagAktuell
from app.services.common import Sessionmaker
from app.services.equipment import get_equipment
from app.services.errors import NotFoundError, ServiceError


class UngueltigerZeitraumError(ServiceError):
    pass


MAX_ZEITRAUM = timedelta(days=31)


@dataclass(frozen=True, slots=True)
class AktuellerWert:
    equipment_id: uuid.UUID
    uns_pfad: str
    equipment_bezeichnung: str
    tag: str
    einheit: str | None
    zeit: datetime
    wert: float | None
    wert_text: str | None
    qualitaet: str


@dataclass(frozen=True, slots=True)
class Verlaufspunkt:
    zeit: datetime
    mittel: float | None
    min: float | None
    max: float | None


async def aktuelle_werte(
    sm: Sessionmaker, equipment_id: uuid.UUID, *, unteranlagen: bool = True
) -> list[AktuellerWert]:
    anlage = await get_equipment(sm, equipment_id)
    bedingung = Equipment.id == anlage.id
    if unteranlagen:
        bedingung = or_(bedingung, Equipment.uns_pfad.startswith(f"{anlage.uns_pfad}/"))
    stmt = (
        select(TagAktuell, Equipment.uns_pfad, Equipment.bezeichnung)
        .join(Equipment, Equipment.id == TagAktuell.equipment_id)
        .where(bedingung)
        .order_by(Equipment.uns_pfad, TagAktuell.tag)
    )
    async with sm() as session:
        rows = await session.execute(stmt)
        return [
            AktuellerWert(
                t.equipment_id,
                pfad,
                bez,
                t.tag,
                t.einheit,
                t.zeit,
                t.wert,
                t.wert_text,
                t.qualitaet,
            )
            for t, pfad, bez in rows
        ]


async def wert_per_pfad(sm: Sessionmaker, pfad: str) -> AktuellerWert:
    """Aktueller Wert zu ``<uns_pfad>/<tag>`` – so verweisen Sollparameter auf Messwerte."""
    anlage, _, tag = pfad.rpartition("/")
    stmt = (
        select(TagAktuell, Equipment.uns_pfad, Equipment.bezeichnung)
        .join(Equipment, Equipment.id == TagAktuell.equipment_id)
        .where(Equipment.uns_pfad == anlage, TagAktuell.tag == tag)
    )
    async with sm() as session:
        row = (await session.execute(stmt)).first()
    if row is None:
        raise NotFoundError("Messwert", pfad)
    t, uns_pfad, bez = row
    return AktuellerWert(
        equipment_id=t.equipment_id,
        uns_pfad=uns_pfad,
        equipment_bezeichnung=bez,
        tag=t.tag,
        einheit=t.einheit,
        zeit=t.zeit,
        wert=t.wert,
        wert_text=t.wert_text,
        qualitaet=t.qualitaet,
    )


async def verlauf(
    sm: Sessionmaker,
    equipment_id: uuid.UUID,
    tag: str,
    *,
    von: datetime,
    bis: datetime,
    punkte: int,
) -> list[Verlaufspunkt]:
    if bis <= von:
        raise UngueltigerZeitraumError("„bis“ muss nach „von“ liegen")
    if bis - von > MAX_ZEITRAUM:
        raise UngueltigerZeitraumError("Zeitraum höchstens 31 Tage")
    await get_equipment(sm, equipment_id)
    breite = max((bis - von) / punkte, timedelta(seconds=1))
    # time_bucket verdichtet in der Datenbank – auch über Monate kommen nur ``punkte`` Zeilen.
    stmt = text(
        """
        SELECT time_bucket(:breite, zeit, :von) AS zeit,
               avg(wert) AS mittel, min(wert) AS min, max(wert) AS max
        FROM tag_value
        WHERE equipment_id = :equipment_id AND tag = :tag AND zeit >= :von AND zeit < :bis
        GROUP BY 1 ORDER BY 1
        """
    ).bindparams(
        bindparam("breite", type_=Interval()),
        bindparam("von", type_=DateTime(timezone=True)),
        bindparam("bis", type_=DateTime(timezone=True)),
        bindparam("equipment_id", type_=Uuid()),
    )
    async with sm() as session:
        rows = await session.execute(
            stmt,
            {"breite": breite, "von": von, "bis": bis, "equipment_id": equipment_id, "tag": tag},
        )
        return [Verlaufspunkt(r.zeit, r.mittel, r.min, r.max) for r in rows]


async def edge_status(sm: Sessionmaker) -> Sequence[tuple[EdgeStatus, datetime]]:
    async with sm() as session:
        rows = await session.execute(select(EdgeStatus, func.now()).order_by(EdgeStatus.edge_id))
        return [(e, jetzt) for e, jetzt in rows]
