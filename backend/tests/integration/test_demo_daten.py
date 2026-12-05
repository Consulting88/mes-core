# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later

from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import JobOrder, LotGenealogy, Material, MaterialLot, MengenBuchung, Stillstand
from app.domain.enums import Faelligkeit, PruefAnlass
from app.services import abweichungen, leitstand, qm, stoerungen, wartung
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
        "4500123989": "freigegeben",
        "4500123990": "angelegt",
        "4500124001": "laufend",
        "4500124002": "angelegt",
        "4500124003": "angelegt",
    }
    assert erzeugnis is not None and erzeugnis.menge > 0
    assert len(list(herkunft)) == 3, "Paprika, Salz und Öl in der Rückverfolgung"
    assert ausschuss_ohne_kommentar is None, "Plugin pflichtkommentar"
    assert offen is not None and offen.kommentar


async def test_demo_has_inspections_and_a_control_chart(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    await demo_daten.anlegen(sessionmaker)  # idempotent – im selben Lauf evtl. schon angelegt

    async with sessionmaker() as session:
        lots = {
            lot.chargennr: lot
            for lot in await session.scalars(
                select(MaterialLot).where(
                    MaterialLot.chargennr.in_(("CH-2026-10-0417", "CH-2026-11-0233"))
                )
            )
        }
        frei = await qm.pruefstand_charge(session, lots["CH-2026-10-0417"])
        nio = await qm.pruefstand_charge(session, lots["CH-2026-11-0233"])
        offen_nio = await abweichungen.offene_nummern(session, lots["CH-2026-11-0233"])
        montage = await session.scalar(select(JobOrder).where(JobOrder.erp_nr == "4500124001"))
        assert montage is not None
        terminal = await qm.pruefstand_auftrag(session, montage)
        baugruppe = await session.scalar(select(Material).where(Material.nummer == "300-0815"))
        assert baugruppe is not None

    assert (lots["CH-2026-10-0417"].status, frei.nio, frei.faellig) == ("frei", False, 0)
    assert (lots["CH-2026-11-0233"].status, nio.nio) == ("gesperrt", True)
    assert nio.pruefungen[-1].pruefung.kommentar, "n. i. O. mit Begründung"
    assert terminal.faellig == 1, "Am Terminal der Montagelinie ist eine Prüfung fällig"
    assert offen_nio, "die n. i. O.-Lieferung hat eine offene Abweichung bis zum Abschluss"

    karte = await qm.regelkarte_laden(
        sessionmaker,
        material_id=baugruppe.id,
        anlass=PruefAnlass.FERTIGUNG,
        merkmal="Drehmoment Nachprüfung",
        limit=50,
    )
    assert len(karte.punkte) >= 8, "genug Punkte für die Regeln nach Western Electric"
    assert karte.karte is not None
    # Die letzte Schicht driftet um 2,5 σ nach oben – deutlich über dem Rest.
    werte = [p.wert for p in karte.punkte]
    assert sum(werte[-3:]) / 3 > sum(werte[:-3]) / len(werte[:-3])


async def test_demo_has_a_planned_control_board(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    await demo_daten.anlegen(sessionmaker)  # idempotent – im selben Lauf evtl. schon angelegt
    stand = await leitstand.leitstand(sessionmaker, schichten=[], zone=ZoneInfo("Europe/Berlin"))
    schlangen = {
        lp.linie.uns_pfad: [k.uebersicht.auftrag.erp_nr for k in lp.warteschlange]
        for lp in stand.linien
    }
    assert schlangen["werk1/mischerei/linie1"] == ["4500123987", "4500123989"]
    assert schlangen["werk1/montage/linie-a"] == ["4500124002", "4500124003"]
    assert "4500123990" in [k.uebersicht.auftrag.erp_nr for k in stand.nicht_eingeplant]
    montage = next(lp for lp in stand.linien if lp.linie.uns_pfad == "werk1/montage/linie-a")
    assert montage.aktiv is not None and montage.aktiv.plan is not None
    assert all(k.plan and k.plan.ende for k in montage.warteschlange), "Ideal-Leistung gepflegt"


async def test_demo_has_maintenance_in_every_state(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    await demo_daten.anlegen(sessionmaker)  # idempotent – im selben Lauf evtl. schon angelegt
    plaene = {a.plan.bezeichnung: a for a in await wartung.list_plaene(sessionmaker)}
    assert plaene["Mischwerkzeug prüfen und reinigen"].stand.faelligkeit == Faelligkeit.FAELLIG
    assert plaene["Waage mit Prüfgewicht kontrollieren"].stand.faelligkeit == Faelligkeit.BALD
    assert plaene["Sichtprüfung Schutzgitter"].stand.faelligkeit == Faelligkeit.OK
    meldungen, _ = await stoerungen.list_meldungen(sessionmaker, offen=True, limit=50, offset=0)
    oel = next(m for m in meldungen if m.meldung.titel == "Öldosierung undicht")
    assert oel.stillstand is not None and oel.erp_nr == "4500123988"
