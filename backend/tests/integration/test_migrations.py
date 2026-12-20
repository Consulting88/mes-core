# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
from datetime import UTC, datetime
from typing import Any

from alembic import command
from sqlalchemy import NullPool, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from tests.integration.conftest import (
    IntegrationDatabase,
    alembic_config,
    create_test_database,
    drop_test_database,
)


async def _table_names(url: str) -> set[str]:
    engine = create_async_engine(url, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            rows = await conn.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            )
            return {row[0] for row in rows}
    finally:
        await engine.dispose()


def test_upgrade_downgrade_upgrade_roundtrip() -> None:
    db = create_test_database()
    try:
        cfg = alembic_config(db)
        command.upgrade(cfg, "head")
        assert "material" in asyncio.run(_table_names(db.owner_url))

        command.downgrade(cfg, "base")
        assert asyncio.run(_table_names(db.owner_url)) == {"alembic_version"}

        command.upgrade(cfg, "head")
        assert "change_log" in asyncio.run(_table_names(db.owner_url))
    finally:
        drop_test_database(db)


ABBRUCH_ALTDATEN = (
    "INSERT INTO material (id, nummer, bezeichnung, einheit) "
    "VALUES ('00000000-0000-0000-0000-000000000001', 'M', 'M', 'kg')",
    "INSERT INTO operations_definition (id, material_id, version_nr, bezeichnung, status) VALUES "
    "('00000000-0000-0000-0000-000000000002', '00000000-0000-0000-0000-000000000001', 1, 'S', "
    "'freigegeben')",
    "INSERT INTO equipment (id, typ, kennung, bezeichnung, uns_pfad) "
    "VALUES ('00000000-0000-0000-0000-000000000003', 'werk', 'w', 'W', 'w')",
    "INSERT INTO job_order (id, erp_nr, operations_definition_id, sollmenge, status, equipment_id) "
    "SELECT ('00000000-0000-0000-0001-00000000000' || n)::uuid, 'A' || n, "
    "'00000000-0000-0000-0000-000000000002', 1, s, '00000000-0000-0000-0000-000000000003' "
    "FROM (VALUES (1, 'abgebrochen'), (2, 'laufend')) v (n, s)",
    "INSERT INTO job_response (job_order_id, start) "
    "SELECT id, '2026-11-01 06:00+00' FROM job_order",
    "INSERT INTO stillstand (equipment_id, job_order_id, grund_id, beginn, benutzer) "
    "SELECT equipment_id, id, (SELECT id FROM stillstandsgrund LIMIT 1), '2026-11-01 07:00+00', "
    "'max' FROM job_order WHERE erp_nr = 'A1'",
    "INSERT INTO event (typ, job_order_id, zeitstempel) "
    "SELECT 'auftrag.abgebrochen', id, '2026-11-01 08:00+00' FROM job_order WHERE erp_nr = 'A1'",
)


async def _ausfuehren(url: str, *befehle: str) -> list[Any]:
    """Führt die Befehle in einer Transaktion aus; gibt die Zeilen des letzten zurück."""
    engine = create_async_engine(url, poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            for befehl in befehle[:-1]:
                await conn.execute(text(befehl))
            ergebnis = await conn.execute(text(befehle[-1]))
            return [tuple(r) for r in ergebnis] if ergebnis.returns_rows else []
    finally:
        await engine.dispose()


def test_0019_closes_open_times_of_cancelled_orders() -> None:
    db = create_test_database()
    try:
        cfg = alembic_config(db)
        command.upgrade(cfg, "0018")
        asyncio.run(_ausfuehren(db.owner_url, *ABBRUCH_ALTDATEN))
        command.upgrade(cfg, "0019")
        zeilen = asyncio.run(
            _ausfuehren(
                db.owner_url,
                "SELECT o.erp_nr, r.ende, s.ende FROM job_order o "
                "JOIN job_response r ON r.job_order_id = o.id "
                "LEFT JOIN stillstand s ON s.job_order_id = o.id ORDER BY o.erp_nr",
            )
        )
        abbruch = datetime(2026, 11, 1, 8, tzinfo=UTC)
        assert zeilen == [("A1", abbruch, abbruch), ("A2", None, None)]
        log = asyncio.run(
            _ausfuehren(
                db.owner_url,
                "SELECT tabelle, benutzer FROM change_log WHERE aktion = 'UPDATE' ORDER BY 1",
            )
        )
        assert log == [("job_response", "migration"), ("stillstand", "migration")]
    finally:
        drop_test_database(db)


def test_0020_marks_possibly_booked_confirmations_as_unknown() -> None:
    db = create_test_database()
    try:
        cfg = alembic_config(db)
        command.upgrade(cfg, "0019")
        asyncio.run(
            _ausfuehren(
                db.owner_url,
                *ABBRUCH_ALTDATEN[:4],
                "INSERT INTO erp_rueckmeldung (schluessel, job_order_id, art, payload, status, "
                "letzter_fehler) SELECT s, '00000000-0000-0000-0001-000000000001', 'menge', '{}', "
                "st, f FROM (VALUES "
                "('a', 'fehler', 'ErpNichtErreichbar: SAP nicht erreichbar: ReadTimeout('''')'), "
                "('b', 'aufgegeben', 'ErpNichtErreichbar: SAP HTTP 504: Gateway Timeout'), "
                "('c', 'fehler', 'ErpNichtErreichbar: SAP nicht erreichbar: ConnectError('''')'), "
                "('d', 'aufgegeben', 'SapFehler: RU/372: Vorgang fehlt'), "
                "('e', 'offen', NULL), ('f', 'gesendet', NULL)) v (s, st, f)",
            )
        )
        command.upgrade(cfg, "0020")
        abfrage = (
            "SELECT schluessel, status, buchung_begonnen_am IS NOT NULL "
            "FROM erp_rueckmeldung ORDER BY 1"
        )
        assert asyncio.run(_ausfuehren(db.owner_url, abfrage)) == [
            ("a", "unklar", True),
            ("b", "unklar", True),
            ("c", "fehler", False),
            ("d", "aufgegeben", False),
            ("e", "offen", False),
            ("f", "gesendet", False),
        ]
        command.downgrade(cfg, "0019")
        zeilen = asyncio.run(
            _ausfuehren(db.owner_url, "SELECT status FROM erp_rueckmeldung ORDER BY schluessel")
        )
        assert [z[0] for z in zeilen] == [
            "aufgegeben",
            "aufgegeben",
            "fehler",
            "aufgegeben",
            "offen",
            "gesendet",
        ]
    finally:
        drop_test_database(db)


def test_models_match_migrations(migrated_db: IntegrationDatabase) -> None:
    # Schlägt fehl, wenn jemand ein Modell ändert und die Migration vergisst.
    command.check(alembic_config(migrated_db))


async def test_tag_value_is_hypertable(owner_engine: AsyncEngine) -> None:
    async with owner_engine.connect() as conn:
        result = await conn.execute(
            text(
                "SELECT count(*) FROM timescaledb_information.hypertables "
                "WHERE hypertable_name = 'tag_value'"
            )
        )
        assert result.scalar_one() == 1
