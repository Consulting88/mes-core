# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio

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
