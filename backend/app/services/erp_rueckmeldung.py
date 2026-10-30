# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ERP-Rückmeldung: Vormerken in der Outbox (innerhalb der Buchungstransaktion)."""

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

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
from app.domain.enums import RueckmeldeArt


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
