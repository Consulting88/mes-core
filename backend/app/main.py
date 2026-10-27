# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""FastAPI-Einstiegspunkt.

Start: ``uvicorn app.main:create_app --factory``
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

from app import __version__
from app.api import equipment, health, materialien, me, personal, rezepturen
from app.api.errors import register_error_handlers
from app.api.security import configure_oauth2_urls
from app.auth.oidc import JwksCache, TokenVerifier
from app.config import Settings
from app.db.session import create_engine, create_sessionmaker, database_probe
from app.events.mqtt import mqtt_probe


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    logging.basicConfig(level=settings.log_level)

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
        try:
            yield
        finally:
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
    register_error_handlers(app)
    app.include_router(health.router)
    app.include_router(me.router)
    for stammdaten in (materialien, equipment, rezepturen, personal):
        app.include_router(stammdaten.router)
    return app
