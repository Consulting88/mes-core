# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""FastAPI-Einstiegspunkt.

Start: ``uvicorn app.main:create_app --factory``
"""

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

from app import __version__
from app.api import (
    auftraege,
    ausfuehrung,
    chargen,
    equipment,
    health,
    maschinendaten,
    materialien,
    me,
    oee,
    personal,
    rezepturen,
    stillstandsgruende,
)
from app.api.errors import register_error_handlers
from app.api.security import configure_oauth2_urls
from app.auth.oidc import JwksCache, TokenVerifier
from app.config import Settings
from app.db.session import create_engine, create_sessionmaker, database_probe
from app.domain.enums import Role
from app.domain.permissions import Principal
from app.events.mqtt import Bridge, event_schleife, mqtt_probe
from app.integrations.erp import BEISPIEL_DATEI, AuftragsQuelle, SapMockQuelle
from app.services import auftraege as auftrag_service
from app.services.common import Sessionmaker

logger = logging.getLogger(__name__)

ERP_ABRUF = Principal(
    subject="system:erp-abruf",
    username="erp-abruf",
    name="Automatischer ERP-Abruf",
    roles=frozenset({Role.ERP_IMPORT}),
)


def build_erp_quelle(settings: Settings) -> AuftragsQuelle | None:
    if settings.erp_adapter == "mock":
        return SapMockQuelle(
            settings.erp_mock_datei or BEISPIEL_DATEI, settings.erp_arbeitsplatz_linie
        )
    return None


async def erp_abruf_schleife(
    sessionmaker: Sessionmaker, quelle: AuftragsQuelle, intervall_s: float
) -> None:
    """Ruft offene Aufträge periodisch ab; Fehler werden geloggt, die Schleife läuft weiter."""
    while True:
        await asyncio.sleep(intervall_s)
        try:
            bericht = await auftrag_service.abrufen(sessionmaker, ERP_ABRUF, quelle)
            logger.info("ERP-Abruf (%s): %s", quelle.name, bericht.zaehler)
        except Exception:
            logger.exception("ERP-Abruf (%s) fehlgeschlagen", quelle.name)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    logging.basicConfig(level=settings.log_level)

    erp_quelle = build_erp_quelle(settings)
    http = httpx.AsyncClient(timeout=5.0)
    token_verifier = TokenVerifier(
        JwksCache(settings.jwks_url, http, ttl_s=settings.jwks_cache_ttl_s),
        issuer=settings.oidc_issuer,
        audience=settings.oidc_audience,
        leeway_s=settings.oidc_leeway_s,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = create_engine(settings)
        app.state.sessionmaker = create_sessionmaker(engine)
        app.state.probes = {
            "database": database_probe(engine),
            "mqtt": mqtt_probe(settings),
        }
        hintergrund: list[asyncio.Task[None]] = []
        if erp_quelle is not None and settings.erp_abruf_intervall_s:
            hintergrund.append(
                asyncio.create_task(
                    erp_abruf_schleife(
                        app.state.sessionmaker, erp_quelle, settings.erp_abruf_intervall_s
                    )
                )
            )
        if settings.mqtt_bridge:
            hintergrund.append(asyncio.create_task(Bridge(app.state.sessionmaker, settings).run()))
            hintergrund.append(
                asyncio.create_task(event_schleife(app.state.sessionmaker, settings))
            )
        try:
            yield
        finally:
            for task in hintergrund:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
            await engine.dispose()
            await http.aclose()

    configure_oauth2_urls(settings.oidc_issuer)
    app = FastAPI(
        title="MES Core",
        version=__version__,
        lifespan=lifespan,
        swagger_ui_init_oauth={
            "clientId": settings.oidc_client_id,
            "usePkceWithAuthorizationCodeGrant": True,
            "scopes": "openid profile",
        },
    )
    app.state.token_verifier = token_verifier
    app.state.settings = settings
    app.state.erp_quelle = erp_quelle
    register_error_handlers(app)
    app.include_router(health.router)
    app.include_router(me.router)
    for modul in (
        materialien,
        equipment,
        rezepturen,
        personal,
        stillstandsgruende,
        auftraege,
        ausfuehrung,
        maschinendaten,
        chargen,
        oee,
    ):
        app.include_router(modul.router)
    return app
