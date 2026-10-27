# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""FastAPI-Einstiegspunkt.

Start: ``uvicorn app.main:create_app --factory``
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app import __version__
from app.api import health
from app.config import Settings
from app.db.session import create_engine, database_probe
from app.events.mqtt import mqtt_probe


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    logging.basicConfig(level=settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = create_engine(settings)
        app.state.probes = {
            "database": database_probe(engine),
            "mqtt": mqtt_probe(settings),
        }
        try:
            yield
        finally:
            await engine.dispose()

    app = FastAPI(title="MES Core", version=__version__, lifespan=lifespan)
    app.include_router(health.router)
    return app
