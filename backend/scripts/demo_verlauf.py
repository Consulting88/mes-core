# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Produktionsverlauf der letzten 7 Tage für das OEE-Dashboard der Demo.

Je Schicht ein beendeter Auftrag mit Pause, zufälligen (aber reproduzierbaren) Stillständen
und stündlichen Mengenbuchungen. Mischlinie 1 läuft werktags Früh und Spät, Montagelinie A
werktags Früh, samstags nur die Frühschicht der Mischlinie. Die laufende Schicht bleibt frei –
die füllt man selbst am Terminal.

Die Rückmeldungen werden direkt in die Tabellen geschrieben (rückdatiert, was über die
Terminal-API nicht geht); der Änderungslog vermerkt sie als „demo-daten“.
Idempotent: gibt es schon Verlaufsaufträge, passiert nichts.
"""

import os
import random
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    Equipment,
    JobOrder,
    JobResponse,
    Material,
    MengenBuchung,
    OperationsDefinition,
    Stillstand,
    Stillstandsgrund,
)
from app.domain.enums import JobOrderStatus, OperationsDefinitionStatus
from app.domain.permissions import Principal
from app.services.common import Sessionmaker, write

PREFIX = "VERLAUF-"
TAGE = 7


@dataclass(frozen=True)
class Linie:
    pfad: str
    material: str
    ideal_je_h: Decimal
    schichten: dict[int, tuple[time, ...]]
    """Wochentag (0 = Montag) → Schichtbeginne."""
    gruende: tuple[str, ...]
    stellen: int
    """Nachkommastellen der Mengen (kg: 1, Stk: 0)."""
    leistung: tuple[float, float]
    ausschuss: tuple[float, float]


FRUEH, SPAET = time(6), time(14)
WERKTAGS = range(5)

LINIEN = (
    Linie(
        "werk1/mischerei/linie1",
        "100-4711",
        Decimal(240),
        {**{t: (FRUEH, SPAET) for t in WERKTAGS}, 5: (FRUEH,)},
        ("RUESTEN", "REINIGUNG", "MATERIAL", "STOERUNG", "RUESTEN", "REINIGUNG"),
        1,
        (0.82, 0.95),
        (0.005, 0.02),
    ),
    Linie(
        "werk1/montage/linie-a",
        "300-0815",
        Decimal(30),
        {t: (FRUEH,) for t in WERKTAGS},
        ("MATERIAL", "STOERUNG", "PERSONAL", "FREIGABE", "STOERUNG"),
        0,
        (0.75, 0.92),
        (0.01, 0.05),
    ),
)


def _uuid(zufall: random.Random) -> uuid.UUID:
    return uuid.UUID(int=zufall.getrandbits(128), version=4)


def _runden(wert: float, stellen: int) -> Decimal:
    return Decimal(str(round(wert, stellen)))


async def _ideal_leistung(
    session: AsyncSession, rezeptur: OperationsDefinition, linie: Linie
) -> None:
    # Demodaten von vor Schritt 9 haben noch keine Idealleistung; nur hier wird eine
    # freigegebene Rezeptur direkt nachgetragen.
    if rezeptur.ideal_leistung_je_h is None:
        rezeptur.ideal_leistung_je_h = linie.ideal_je_h
        await session.flush()


async def _schicht(
    session: AsyncSession,
    zufall: random.Random,
    linie: Linie,
    anlage: Equipment,
    rezeptur: OperationsDefinition,
    gruende: dict[str, Stillstandsgrund],
    beginn: datetime,
    erp_nr: str,
) -> None:
    start = beginn + timedelta(minutes=10)
    ende = beginn + timedelta(hours=8, minutes=-10)
    auftrag = JobOrder(
        erp_nr=erp_nr,
        sollmenge=_runden(float(linie.ideal_je_h) * 7, 0),
        termin=beginn,
        status=JobOrderStatus.BEENDET.value,
        operations_definition_id=rezeptur.id,
        equipment_id=anlage.id,
    )
    session.add(auftrag)
    await session.flush()

    # Pause in Stunde 4, ungeplante Stillstände in zufälligen anderen Stunden (je höchstens
    # einer, damit sie sich nicht überschneiden).
    stillstand_min: dict[int, float] = {4: 30.0}
    ereignisse = [(start + timedelta(hours=4), 30, "PAUSE")]
    for stunde in zufall.sample([0, 1, 2, 3, 5, 6, 7], zufall.choice((0, 1, 1, 2, 2, 3))):
        dauer = zufall.randint(5, 35)
        versatz = zufall.randint(0, 60 - dauer - 2)
        ereignisse.append(
            (start + timedelta(hours=stunde, minutes=versatz), dauer, zufall.choice(linie.gruende))
        )
        stillstand_min[stunde] = dauer
    for beginn_st, dauer, code in ereignisse:
        session.add(
            Stillstand(
                equipment_id=anlage.id,
                job_order_id=auftrag.id,
                grund_id=gruende[code].id,
                beginn=beginn_st,
                ende=min(beginn_st + timedelta(minutes=dauer), ende),
                benutzer="demo-daten",
                kommentar="",
            )
        )

    gut_summe = aus_summe = Decimal(0)
    stunden = (ende - start) / timedelta(hours=1)
    stunde = 0
    while stunde < stunden:
        anteil = min(1.0, stunden - stunde)
        laufzeit_h = max(0.0, anteil - stillstand_min.get(stunde, 0) / 60)
        menge = float(linie.ideal_je_h) * laufzeit_h * zufall.uniform(*linie.leistung)
        ausschuss = _runden(menge * zufall.uniform(*linie.ausschuss), linie.stellen)
        gut = _runden(menge, linie.stellen) - ausschuss
        if gut > 0 or ausschuss > 0:
            session.add(
                MengenBuchung(
                    id=_uuid(zufall),
                    job_order_id=auftrag.id,
                    zeitpunkt=min(start + timedelta(hours=stunde + anteil), ende),
                    menge=gut,
                    ausschuss=ausschuss,
                    benutzer="demo-daten",
                )
            )
            gut_summe += gut
            aus_summe += ausschuss
        stunde += 1
    session.add(
        JobResponse(
            job_order_id=auftrag.id, istmenge=gut_summe, ausschuss=aus_summe, start=start, ende=ende
        )
    )


async def anlegen(
    sm: Sessionmaker,
    principal: Principal,
    *,
    jetzt: datetime | None = None,
    linien: tuple[Linie, ...] = LINIEN,
    prefix: str = PREFIX,
) -> int:
    """Legt den Verlauf an; Rückgabe: Anzahl Aufträge (0 = schon vorhanden)."""
    zone = ZoneInfo(os.environ.get("MES_ZEITZONE") or "Europe/Berlin")
    jetzt = jetzt or datetime.now(UTC)
    zufall = random.Random(4711)  # noqa: S311 – reproduzierbare Demo, keine Kryptografie
    async with write(sm, principal) as session:
        if await session.scalar(select(JobOrder.id).where(JobOrder.erp_nr.startswith(prefix))):
            return 0
        gruende = {g.code: g for g in await session.scalars(select(Stillstandsgrund))}
        heute: date = jetzt.astimezone(zone).date()
        nr = 0
        for linie in linien:
            anlage = await session.scalar(select(Equipment).where(Equipment.uns_pfad == linie.pfad))
            rezeptur = await session.scalar(
                select(OperationsDefinition)
                .join(Material, Material.id == OperationsDefinition.material_id)
                .where(
                    Material.nummer == linie.material,
                    OperationsDefinition.status == OperationsDefinitionStatus.FREIGEGEBEN.value,
                )
            )
            if anlage is None or rezeptur is None:
                continue
            await _ideal_leistung(session, rezeptur, linie)
            for tage_zurueck in range(TAGE - 1, -1, -1):
                tag = heute - timedelta(days=tage_zurueck)
                for schichtbeginn in linie.schichten.get(tag.weekday(), ()):
                    beginn = datetime.combine(tag, schichtbeginn, tzinfo=zone).astimezone(UTC)
                    if beginn + timedelta(hours=8) > jetzt:
                        continue  # laufende und künftige Schichten bleiben frei
                    nr += 1
                    await _schicht(
                        session,
                        zufall,
                        linie,
                        anlage,
                        rezeptur,
                        gruende,
                        beginn,
                        f"{prefix}{nr:04d}",
                    )
        return nr
