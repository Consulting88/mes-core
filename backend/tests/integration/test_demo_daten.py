# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import JobOrder, LotGenealogy, MaterialLot, MengenBuchung, Stillstand
from scripts import demo_daten


async def test_demo_covers_both_lines_and_every_status(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    meldung = await demo_daten.anlegen(sessionmaker)
    assert meldung.startswith("Demodaten angelegt"), meldung
    assert "schon vorhanden" in await demo_daten.anlegen(sessionmaker), "idempotent"

    async with sessionmaker() as session:
        status = dict(
            (
                await session.execute(
                    select(JobOrder.erp_nr, JobOrder.status).where(
                        JobOrder.erp_nr.startswith("45001")
                    )
                )
            ).all()
        )
        fertig = await session.scalar(select(JobOrder).where(JobOrder.erp_nr == "4500123986"))
        assert fertig is not None
        erzeugnis = await session.scalar(
            select(MaterialLot).where(MaterialLot.auftrag_id == fertig.id)
        )
        herkunft = await session.scalars(
            select(LotGenealogy).where(LotGenealogy.auftrag_id == fertig.id)
        )
        ausschuss_ohne_kommentar = await session.scalar(
            select(MengenBuchung.id)
            .join(JobOrder, JobOrder.id == MengenBuchung.job_order_id)
            .where(
                JobOrder.erp_nr.startswith("45001") | JobOrder.erp_nr.startswith("VERLAUF-"),
                MengenBuchung.ausschuss > 0,
                MengenBuchung.kommentar == "",
            )
        )
        offen = await session.scalar(
            select(Stillstand)
            .join(JobOrder, JobOrder.id == Stillstand.job_order_id)
            .where(JobOrder.erp_nr == "4500123988", Stillstand.ende.is_(None))
        )

    assert status == {
        "4500123986": "beendet",
        "4500123987": "freigegeben",  # Mischlinie 1 bleibt frei für die Vorführung mit Waage
        "4500123988": "unterbrochen",
        "4500124001": "laufend",
        "4500124002": "angelegt",
    }
    assert erzeugnis is not None and erzeugnis.menge > 0
    assert len(list(herkunft)) == 3, "Paprika, Salz und Öl in der Rückverfolgung"
    assert ausschuss_ohne_kommentar is None, "Plugin pflichtkommentar"
    assert offen is not None and offen.kommentar
