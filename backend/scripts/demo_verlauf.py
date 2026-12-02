# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Produktionsverlauf der letzten 7 Tage für das OEE-Dashboard der Demo.

Je Schicht ein beendeter Auftrag mit Pause, zufälligen (aber reproduzierbaren) Stillständen
und stündlichen Mengenbuchungen. Mischlinie 1 läuft werktags Früh und Spät, Montagelinie A
werktags Früh, samstags nur die Frühschicht der Mischlinie. Die laufende Schicht bleibt frei –
die füllt man selbst am Terminal.

Hat das Erzeugnis einen Fertigungs-Prüfplan, gibt es dazu Prüfungen (je Intervall eine) mit
zufälligen Messwerten um den Sollwert; in der letzten Schicht je Linie driftet der Prozess, damit
die Regelkarte etwas zu zeigen hat.

Die Rückmeldungen werden direkt in die Tabellen geschrieben (rückdatiert, was über die
Terminal-API nicht geht); der Änderungslog vermerkt sie als „demo-daten“. Dazu passend die
ERP-Rückmeldungen in der Outbox: alle gesendet, nur die Endrückmeldung des jüngsten Auftrags
je Linie ist nach mehreren Ausfällen aufgegeben – zum Vorführen von „Erneut senden“.
Idempotent: gibt es schon Verlaufsaufträge, passiert nichts.
"""

import itertools
import math
import os
import random
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    Equipment,
    ErpRueckmeldung,
    JobOrder,
    JobResponse,
    Material,
    MengenBuchung,
    OperationsDefinition,
    Pruefung,
    PruefungMerkmal,
    Stillstand,
    Stillstandsgrund,
)
from app.domain import erp_rueckmeldung as erp
from app.domain.enums import (
    JobOrderStatus,
    MerkmalArt,
    OperationsDefinitionStatus,
    PruefAnlass,
    RueckmeldeArt,
    RueckmeldeStatus,
)
from app.domain.permissions import Principal
from app.domain.qm import bewerten
from app.services import qm
from app.services.common import Sessionmaker, write

PREFIX = "VERLAUF-"
TAGE = 7
AUSFALL = "ErpNichtErreichbar: SAP-Mock: simulierter Ausfall (HTTP 503)"
AUSFALL_VERSUCHE = 10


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
    ausschussgruende: tuple[str, ...] = ("Ausschuss bei der Sichtprüfung",)
    """Kommentare zum Ausschuss (das Beispiel-Plugin ``pflichtkommentar`` verlangt einen)."""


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
        ("Sackware beschädigt", "Fremdkörper im Sieb", "Rückstellproben", "Klumpen im Mischgut"),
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
        ("Gewinde ausgerissen", "Gehäuse verkratzt", "Schraube fehlt", "Dichtung verdreht"),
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


@dataclass
class Rueckmelder:
    """Outbox-Einträge zu den rückdatierten Buchungen, mit fortlaufenden Belegnummern."""

    session: AsyncSession
    belege: "itertools.count[int]"

    def gesendet(
        self,
        auftrag: JobOrder,
        art: RueckmeldeArt,
        schluessel: str,
        payload: dict[str, Any],
        zeit: datetime,
    ) -> None:
        self.session.add(
            ErpRueckmeldung(
                schluessel=schluessel,
                job_order_id=auftrag.id,
                art=art,
                payload=payload,
                status=RueckmeldeStatus.GESENDET,
                versuche=1,
                naechster_versuch=zeit,
                erp_beleg=f"10{next(self.belege):08d}",
                angelegt_am=zeit,
                gesendet_am=zeit + timedelta(seconds=3),
            )
        )

    def aufgegeben(
        self,
        auftrag: JobOrder,
        art: RueckmeldeArt,
        schluessel: str,
        payload: dict[str, Any],
        zeit: datetime,
    ) -> None:
        letzter = zeit + erp.naechster_versuch_in(AUSFALL_VERSUCHE)
        self.session.add(
            ErpRueckmeldung(
                schluessel=schluessel,
                job_order_id=auftrag.id,
                art=art,
                payload=payload,
                status=RueckmeldeStatus.AUFGEGEBEN,
                versuche=AUSFALL_VERSUCHE,
                naechster_versuch=letzter,
                letzter_fehler=AUSFALL,
                angelegt_am=zeit,
            )
        )


async def _schicht(
    session: AsyncSession,
    zufall: random.Random,
    linie: Linie,
    anlage: Equipment,
    rezeptur: OperationsDefinition,
    gruende: dict[str, Stillstandsgrund],
    beginn: datetime,
    erp_nr: str,
    einheit: str,
    rueckmelder: Rueckmelder,
    *,
    ausfall: bool,
    plan: qm.PlanMitMerkmalen | None = None,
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
        # Die letzte Stunde ist kürzer (Schicht endet 10 min vor dem Wechsel).
        rest = min(60, int((ende - start) / timedelta(minutes=1)) - stunde * 60)
        dauer = zufall.randint(5, min(35, rest - 7))
        versatz = zufall.randint(0, rest - dauer - 2)
        ereignisse.append(
            (start + timedelta(hours=stunde, minutes=versatz), dauer, zufall.choice(linie.gruende))
        )
        stillstand_min[stunde] = dauer
    unterbrechungen = []
    for beginn_st, dauer, code in ereignisse:
        bis = min(beginn_st + timedelta(minutes=dauer), ende)
        session.add(
            Stillstand(
                equipment_id=anlage.id,
                job_order_id=auftrag.id,
                grund_id=gruende[code].id,
                beginn=beginn_st,
                ende=bis,
                benutzer="demo-daten",
                kommentar="",
            )
        )
        unterbrechungen.append(erp.Unterbrechung(beginn_st, bis, gruende[code].geplant))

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
            buchung_id = _uuid(zufall)
            zeitpunkt = min(start + timedelta(hours=stunde + anteil), ende)
            session.add(
                MengenBuchung(
                    id=buchung_id,
                    job_order_id=auftrag.id,
                    zeitpunkt=zeitpunkt,
                    menge=gut,
                    ausschuss=ausschuss,
                    kommentar=zufall.choice(linie.ausschussgruende) if ausschuss else "",
                    benutzer="demo-daten",
                )
            )
            rueckmelder.gesendet(
                auftrag,
                RueckmeldeArt.MENGE,
                erp.schluessel_buchung(buchung_id),
                erp.menge_payload(erp_nr, gut, ausschuss, einheit),
                zeitpunkt,
            )
            gut_summe += gut
            aus_summe += ausschuss
        stunde += 1
    session.add(
        JobResponse(
            job_order_id=auftrag.id, istmenge=gut_summe, ausschuss=aus_summe, start=start, ende=ende
        )
    )
    abschluss = erp.abschluss_payload(
        erp_nr,
        istmenge=gut_summe,
        ausschuss=aus_summe,
        einheit=einheit,
        start=start,
        ende=ende,
        unterbrechungen=unterbrechungen,
    )
    melden = rueckmelder.aufgegeben if ausfall else rueckmelder.gesendet
    melden(auftrag, RueckmeldeArt.ABSCHLUSS, erp.schluessel_abschluss(auftrag.id), abschluss, ende)
    if plan is not None:
        # Die letzte Schicht je Linie driftet: Stoff für die Regelkarte.
        await _pruefungen(session, zufall, plan, auftrag, start, ende, gut_summe, drift=ausfall)


NIO_KOMMENTARE = (
    "Nacharbeit veranlasst, Schichtleitung informiert",
    "Teile aussortiert, Ursache wird geklärt",
)


async def _pruefungen(
    session: AsyncSession,
    zufall: random.Random,
    plan: qm.PlanMitMerkmalen,
    auftrag: JobOrder,
    start: datetime,
    ende: datetime,
    gutmenge: Decimal,
    *,
    drift: bool,
) -> None:
    """Fertigungsprüfungen einer Schicht: je angefangenes Intervall eine, gleichmäßig verteilt."""
    intervall = plan.plan.intervall_menge
    anzahl = max(1, math.ceil(gutmenge / intervall)) if intervall else 1
    merkmale = [qm.merkmal_von(m) for m in plan.merkmale]
    for k in range(anzahl):
        ergebnisse = []
        for m in merkmale:
            werte: tuple[Decimal, ...] = ()
            fehlerhaft = 0
            if m.art == MerkmalArt.QUANTITATIV:
                unten = float(m.toleranz_min) if m.toleranz_min is not None else None
                oben = float(m.toleranz_max) if m.toleranz_max is not None else None
                if m.sollwert is not None:
                    mitte = float(m.sollwert)
                elif unten is not None and oben is not None:
                    mitte = (unten + oben) / 2
                else:
                    mitte = unten if unten is not None else (oben or 0.0)
                breite = oben - unten if unten is not None and oben is not None else 1.0
                # Prozess fähig (Cp ≈ 1,33); in der Drift-Schicht um 2,5 σ verschoben – das
                # verletzt fast immer eine Regel nach Western Electric.
                sigma = breite / 8
                lage = mitte + (2.5 * sigma if drift else 0.0)
                werte = tuple(_runden(zufall.gauss(lage, sigma), 3) for _ in range(m.stichprobe))
            else:
                fehlerhaft = 1 if zufall.random() < 0.04 else 0
            ergebnisse.append((m, werte, fehlerhaft, bewerten(m, werte, fehlerhaft)))
        io = all(e[3] for e in ergebnisse)
        pruefung_id = _uuid(zufall)
        session.add(
            Pruefung(
                id=pruefung_id,
                pruefplan_id=plan.plan.id,
                anlass=PruefAnlass.FERTIGUNG.value,
                material_id=plan.material.id,
                job_order_id=auftrag.id,
                zeitpunkt=start + (ende - start) * ((k + 0.5) / anzahl),
                benutzer="demo-daten",
                io=io,
                kommentar="" if io else zufall.choice(NIO_KOMMENTARE),
            )
        )
        await session.flush()
        for nr, (m, werte, fehlerhaft, merkmal_io) in enumerate(ergebnisse, 1):
            session.add(
                PruefungMerkmal(
                    pruefung_id=pruefung_id,
                    reihenfolge=nr,
                    name=m.name,
                    art=m.art.value,
                    einheit=m.einheit,
                    sollwert=m.sollwert,
                    toleranz_min=m.toleranz_min,
                    toleranz_max=m.toleranz_max,
                    stichprobe=m.stichprobe,
                    werte=list(werte),
                    fehlerhaft=fehlerhaft,
                    io=merkmal_io,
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
    # Je Präfix eigene Folge: Buchungs-IDs (und damit Outbox-Schlüssel) kollidieren nicht.
    zufall = random.Random(f"4711-{prefix}")  # noqa: S311 – reproduzierbare Demo
    async with write(sm, principal) as session:
        if await session.scalar(select(JobOrder.id).where(JobOrder.erp_nr.startswith(prefix))):
            return 0
        gruende = {g.code: g for g in await session.scalars(select(Stillstandsgrund))}
        heute: date = jetzt.astimezone(zone).date()
        rueckmelder = Rueckmelder(session, itertools.count(1))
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
            einheit = await session.scalar(
                select(Material.einheit).where(Material.id == rezeptur.material_id)
            )
            plan = await qm.aktiver_plan(session, rezeptur.material_id, PruefAnlass.FERTIGUNG)
            schichten = [
                beginn
                for tage_zurueck in range(TAGE - 1, -1, -1)
                for tag in [heute - timedelta(days=tage_zurueck)]
                for schichtbeginn in linie.schichten.get(tag.weekday(), ())
                for beginn in [datetime.combine(tag, schichtbeginn, tzinfo=zone).astimezone(UTC)]
                # laufende und künftige Schichten bleiben frei
                if beginn + timedelta(hours=8) <= jetzt
            ]
            for i, beginn in enumerate(schichten):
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
                    einheit or "",
                    rueckmelder,
                    ausfall=i == len(schichten) - 1,
                    plan=plan,
                )
        return nr
