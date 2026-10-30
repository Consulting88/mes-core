# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Aufbewahrung der Messwerte setzen (TimescaleDB-Retention). Läuft nach jeder Migration.

``MES_TAGWERTE_AUFBEWAHRUNG_TAGE`` (Standard 365, ``0`` = unbegrenzt). Idempotent: Die
bestehende Richtlinie wird ersetzt, ältere Chunks löscht TimescaleDB im Hintergrund.

Aufruf: ``python -m scripts.zeitreihen`` (als Eigentümer der Tabellen, Dienst ``migrate``).
"""

import asyncio
import os

from sqlalchemy import text

from app.config import DatabaseSettings
from app.db.session import create_engine


def aufbewahrung_tage() -> int:
    wert = os.environ.get("MES_TAGWERTE_AUFBEWAHRUNG_TAGE", "365").strip() or "365"
    tage = int(wert)
    if tage < 0:
        raise ValueError("MES_TAGWERTE_AUFBEWAHRUNG_TAGE darf nicht negativ sein")
    return tage


async def main() -> None:
    tage = aufbewahrung_tage()
    engine = create_engine(DatabaseSettings())
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text("SELECT remove_retention_policy('tag_value', if_exists => true)")
            )
            if tage:
                await conn.execute(
                    text("SELECT add_retention_policy('tag_value', make_interval(days => :tage))"),
                    {"tage": tage},
                )
    finally:
        await engine.dispose()
    print(f"Messwerte: Aufbewahrung {f'{tage} Tage' if tage else 'unbegrenzt'}")


if __name__ == "__main__":
    asyncio.run(main())
