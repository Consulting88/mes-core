# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Plugin-API: Änderungslog lesen (Grundlage für einen Audit Trail)."""

import uuid
from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.plugins.api import AUDIT_TABELLEN, LogFilter, aenderungslog_lesen
from tests.auth_helpers import TestIdp
from tests.integration.api_helpers import if_match, ok
from tests.integration.conftest import as_role, unique


async def test_change_log_can_be_filtered_and_paged(
    api: AsyncClient, idp: TestIdp, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    assert "material" in AUDIT_TABELLEN
    vorher = datetime.now(UTC) - timedelta(seconds=1)
    planer = as_role(idp, "planer", "paula.planer")
    angelegt = await api.post(
        "/api/v1/materialien",
        json={"nummer": unique("LOG"), "bezeichnung": "Vorher", "einheit": "kg"},
        headers=planer,
    )
    material = ok(angelegt, 201)
    ok(
        await api.patch(
            f"/api/v1/materialien/{material['id']}",
            json={"bezeichnung": "Nachher"},
            headers={**as_role(idp, "admin", "anton.admin"), **if_match(angelegt)},
        )
    )
    datensatz = uuid.UUID(material["id"])

    eintraege, total = await aenderungslog_lesen(
        sessionmaker, LogFilter(tabelle="material", datensatz_id=datensatz)
    )
    assert total == 2
    neu, erst = eintraege  # neueste zuerst
    assert (erst.aktion, erst.benutzer, erst.neu and erst.neu["bezeichnung"]) == (
        "INSERT",
        "paula.planer",
        "Vorher",
    )
    assert (neu.aktion, neu.benutzer) == ("UPDATE", "anton.admin")
    assert neu.alt is not None and neu.neu is not None
    assert (neu.alt["bezeichnung"], neu.neu["bezeichnung"]) == ("Vorher", "Nachher")
    assert neu.zeitpunkt >= vorher

    # Benutzer: Teil des Namens, ohne Groß-/Kleinschreibung; Zeitraum; Seiten.
    nur_admin, _ = await aenderungslog_lesen(
        sessionmaker, LogFilter(datensatz_id=datensatz, benutzer="ANTON")
    )
    assert [e.aktion for e in nur_admin] == ["UPDATE"]
    leer, total_leer = await aenderungslog_lesen(
        sessionmaker, LogFilter(datensatz_id=datensatz, bis=vorher)
    )
    assert (leer, total_leer) == ([], 0)
    seite, total_seite = await aenderungslog_lesen(
        sessionmaker, LogFilter(datensatz_id=datensatz), limit=1, offset=1
    )
    assert ([e.aktion for e in seite], total_seite) == (["INSERT"], 2)
    gleiche_tx, _ = await aenderungslog_lesen(
        sessionmaker, LogFilter(transaktion_id=neu.transaktion_id)
    )
    assert [e.id for e in gleiche_tx] == [neu.id]
