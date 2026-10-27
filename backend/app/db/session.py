# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Async-Engine, Sessions und Datenbank-Readiness-Check."""

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.config import DatabaseSettings

SYSTEM_USER = "system"
"""Benutzerkennung für Schreibvorgänge ohne angemeldeten Benutzer (z. B. Importe)."""


def create_engine(settings: DatabaseSettings) -> AsyncEngine:
    return create_async_engine(
        settings.database_url.get_secret_value(),
        pool_pre_ping=True,
        connect_args={"timeout": settings.db_connect_timeout_s},
    )


def create_sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


@asynccontextmanager
async def unit_of_work(
    sessionmaker: async_sessionmaker[AsyncSession], benutzer: str
) -> AsyncIterator[AsyncSession]:
    """Eine Transaktion; ``benutzer`` landet über den Trigger im Änderungslog.

    Commit beim normalen Verlassen, Rollback bei Exception.
    """
    async with sessionmaker() as session, session.begin():
        await session.execute(
            text("SELECT set_config('mes.benutzer', :benutzer, true)"), {"benutzer": benutzer}
        )
        yield session


def database_probe(engine: AsyncEngine) -> Callable[[], Awaitable[None]]:
    async def probe() -> None:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))

    return probe
