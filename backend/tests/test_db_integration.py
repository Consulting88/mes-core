# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Läuft nur mit echter Datenbank, z. B. in der CI (Service-Container) oder gegen Compose."""

import os

import pytest
from pydantic import SecretStr
from sqlalchemy import text

from app.config import DatabaseSettings
from app.db.session import create_engine, database_probe

DATABASE_URL = os.environ.get("MES_TEST_DATABASE_URL")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not DATABASE_URL, reason="MES_TEST_DATABASE_URL nicht gesetzt"),
]


async def test_database_probe_and_timescaledb_available() -> None:
    assert DATABASE_URL is not None
    engine = create_engine(DatabaseSettings(database_url=SecretStr(DATABASE_URL)))
    try:
        await database_probe(engine)()
        async with engine.connect() as conn:
            result = await conn.execute(
                text("SELECT count(*) FROM pg_available_extensions WHERE name = 'timescaledb'")
            )
            assert result.scalar_one() == 1
    finally:
        await engine.dispose()
