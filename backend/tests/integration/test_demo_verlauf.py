# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import ErpRueckmeldung, JobOrder
from scripts import demo_daten, demo_verlauf
from tests.auth_helpers import TestIdp
from tests.integration.api_helpers import create_linie, ok
from tests.integration.conftest import as_role, unique
from tests.integration.test_api_oee import _material_mit_takt


async def test_history_fills_the_dashboard(
    api: AsyncClient, idp: TestIdp, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    material = await _material_mit_takt(api, idp)
    linie = await create_linie(api, idp)
    prefix = unique("V") + "-"
    test_linie = demo_verlauf.Linie(
        linie["uns_pfad"],
        material["nummer"],
        Decimal(600),
        {t: (time(6), time(14)) for t in range(7)},
        ("STOERUNG", "MATERIAL"),
        0,
        (0.8, 0.9),
        (0.01, 0.03),
    )
    # Fester Zeitpunkt mitten in der Woche: 6 volle Tage mit je 2 Schichten davor.
    jetzt = datetime.now(UTC).replace(hour=3, minute=0, second=0, microsecond=0)

    anzahl = await demo_verlauf.anlegen(
        sessionmaker, demo_daten.DEMO, jetzt=jetzt, linien=(test_linie,), prefix=prefix
    )
    assert anzahl == 12
    again = await demo_verlauf.anlegen(
        sessionmaker, demo_daten.DEMO, jetzt=jetzt, linien=(test_linie,), prefix=prefix
    )
    assert again == 0, "idempotent"

    async with sessionmaker() as session:
        outbox = (
            await session.execute(
                select(ErpRueckmeldung.art, ErpRueckmeldung.status, JobOrder.erp_nr)
                .join(JobOrder, JobOrder.id == ErpRueckmeldung.job_order_id)
                .where(JobOrder.erp_nr.startswith(prefix))
            )
        ).all()
    assert sum(art == "abschluss" for art, _, _ in outbox) == 12
    assert sum(art == "menge" for art, _, _ in outbox) > 12 * 6
    # Nur die Endrückmeldung des jüngsten Auftrags ist aufgegeben.
    assert [(a, nr) for a, s, nr in outbox if s != "gesendet"] == [("abschluss", f"{prefix}0012")]

    params: dict[str, Any] = {
        "von": (jetzt - timedelta(days=7)).isoformat(),
        "bis": jetzt.isoformat(),
        "equipment_id": linie["id"],
    }
    body = ok(await api.get("/api/v1/oee", params=params, headers=as_role(idp, "werker")))
    gesamt = body["linien"][0]["gesamt"]
    for feld in ("verfuegbarkeit", "leistung", "qualitaet", "oee"):
        assert 0.4 < gesamt[feld] < 1, (feld, gesamt[feld])
    assert gesamt["geplanter_stillstand_s"] == 12 * 1800
    pareto = ok(await api.get("/api/v1/oee/pareto", params=params, headers=as_role(idp, "werker")))
    assert {e["grund_code"] for e in pareto["eintraege"]} <= {"STOERUNG", "MATERIAL"}
