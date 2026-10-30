# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ERP-Rückmeldung: Vormerken in der Outbox (in der Buchungstransaktion) und Zustellen."""

import logging
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.db.models import (
    ErpRueckmeldung,
    JobOrder,
    JobResponse,
    Material,
    MaterialLot,
    OperationsDefinition,
    Stillstand,
    Stillstandsgrund,
)
from app.domain import erp_rueckmeldung as erp
from app.domain.enums import RueckmeldeArt, RueckmeldeStatus
from app.domain.permissions import Principal
from app.integrations.erp import RueckmeldeZiel
from app.services.common import Sessionmaker, record_event

logger = logging.getLogger(__name__)


async def _vormerken(
    session: AsyncSession,
    auftrag: JobOrder,
    art: RueckmeldeArt,
    schluessel: str,
    payload: dict[str, Any],
) -> None:
    session.add(
        ErpRueckmeldung(schluessel=schluessel, job_order_id=auftrag.id, art=art, payload=payload)
    )
    await session.flush()


async def _erzeugnis_einheit(session: AsyncSession, auftrag: JobOrder) -> str:
    einheit = await session.execute(
        select(Material.einheit)
        .join(OperationsDefinition, OperationsDefinition.material_id == Material.id)
        .where(OperationsDefinition.id == auftrag.operations_definition_id)
    )
    return einheit.scalar_one()


async def menge(
    session: AsyncSession,
    auftrag: JobOrder,
    buchung_id: uuid.UUID,
    menge: Decimal,
    ausschuss: Decimal,
) -> None:
    payload = erp.menge_payload(
        auftrag.erp_nr, menge, ausschuss, await _erzeugnis_einheit(session, auftrag)
    )
    await _vormerken(
        session, auftrag, RueckmeldeArt.MENGE, erp.schluessel_buchung(buchung_id), payload
    )


async def verbrauch(
    session: AsyncSession,
    auftrag: JobOrder,
    buchung_id: uuid.UUID,
    lot: MaterialLot,
    menge: Decimal,
) -> None:
    material = await session.get_one(Material, lot.material_id)
    payload = erp.verbrauch_payload(
        auftrag.erp_nr, material.nummer, lot.chargennr, menge, material.einheit
    )
    await _vormerken(
        session, auftrag, RueckmeldeArt.VERBRAUCH, erp.schluessel_buchung(buchung_id), payload
    )


async def abschluss(session: AsyncSession, auftrag: JobOrder, rueckmeldung: JobResponse) -> None:
    """Endrückmeldung; ``rueckmeldung.ende`` muss gesetzt sein."""
    if rueckmeldung.ende is None:
        raise ValueError("Endrückmeldung ohne Ende")
    zeilen = await session.execute(
        select(Stillstand.beginn, Stillstand.ende, Stillstandsgrund.geplant)
        .join(Stillstandsgrund, Stillstandsgrund.id == Stillstand.grund_id)
        .where(Stillstand.job_order_id == auftrag.id)
    )
    payload = erp.abschluss_payload(
        auftrag.erp_nr,
        istmenge=rueckmeldung.istmenge,
        ausschuss=rueckmeldung.ausschuss,
        einheit=await _erzeugnis_einheit(session, auftrag),
        start=rueckmeldung.start,
        ende=rueckmeldung.ende,
        unterbrechungen=[erp.Unterbrechung(b, e, g) for b, e, g in zeilen.all()],
    )
    await _vormerken(
        session, auftrag, RueckmeldeArt.ABSCHLUSS, erp.schluessel_abschluss(auftrag.id), payload
    )


# ---------- Zustellung ----------

ZUSTELLBAR = (RueckmeldeStatus.OFFEN.value, RueckmeldeStatus.FEHLER.value)


def _faellig(batch: int) -> Any:
    """Fällige Einträge; je Auftrag nur der älteste noch nicht gesendete (Reihenfolge)."""
    frueher = aliased(ErpRueckmeldung)
    return (
        select(ErpRueckmeldung)
        .where(
            ErpRueckmeldung.status.in_(ZUSTELLBAR),
            ErpRueckmeldung.naechster_versuch <= func.now(),
            ~select(frueher.id)
            .where(
                frueher.job_order_id == ErpRueckmeldung.job_order_id,
                frueher.nr < ErpRueckmeldung.nr,
                frueher.status != RueckmeldeStatus.GESENDET.value,
            )
            .exists(),
        )
        .order_by(ErpRueckmeldung.nr)
        .limit(batch)
        .with_for_update(skip_locked=True)
    )


async def zustellen(
    sessionmaker: Sessionmaker,
    ziel: RueckmeldeZiel,
    principal: Principal,
    *,
    max_versuche: int,
    batch: int = 20,
) -> int:
    """Ein Durchgang: fällige Rückmeldungen senden. Liefert die Zahl der Versuche.

    Die Zeilen bleiben während des Sendens gesperrt; parallele Worker überspringen sie.
    """
    async with sessionmaker() as session, session.begin():
        eintraege = list(await session.scalars(_faellig(batch)))
        for e in eintraege:
            zustellung = erp.Zustellung(e.schluessel, e.art, e.payload, e.angelegt_am)
            e.versuche += 1
            try:
                beleg = await ziel.senden(zustellung)
            except Exception as exc:
                e.letzter_fehler = erp.fehlertext(exc)
                e.naechster_versuch = func.now() + erp.naechster_versuch_in(e.versuche)
                if e.versuche >= max_versuche:
                    e.status = RueckmeldeStatus.AUFGEGEBEN
                    await record_event(
                        session,
                        principal,
                        "erp_rueckmeldung.aufgegeben",
                        {"schluessel": e.schluessel, "art": e.art, "fehler": e.letzter_fehler},
                        job_order_id=e.job_order_id,
                    )
                    logger.error("ERP-Rückmeldung %s aufgegeben: %s", e.schluessel, exc)
                else:
                    e.status = RueckmeldeStatus.FEHLER
                    logger.warning("ERP-Rückmeldung %s fehlgeschlagen: %s", e.schluessel, exc)
                continue
            e.status = RueckmeldeStatus.GESENDET
            e.erp_beleg = beleg
            e.gesendet_am = func.now()
            e.letzter_fehler = None
        return len(eintraege)
