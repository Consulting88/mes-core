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
from fastapi import Depends, FastAPI

from app import __version__
from app.api import (
    abweichungen,
    auftraege,
    ausfuehrung,
    chargen,
    equipment,
    erp_rueckmeldungen,
    health,
    leitstand,
    maschinendaten,
    materialien,
    me,
    oee,
    personal,
    pruefungen,
    qm,
    rezepturen,
    stillstandsgruende,
    stoerungen,
    wartung,
)
from app.api import (
    plugins as plugins_api,
)
from app.api.errors import register_error_handlers
from app.api.groessengrenze import Groessengrenze
from app.api.security import configure_oauth2_urls
from app.api.signatur import signaturpflicht
from app.auth.oidc import JwksCache, TokenVerifier
from app.config import Settings
from app.db.session import create_engine, create_sessionmaker, database_probe
from app.domain.enums import Role
from app.domain.permissions import Principal
from app.events.mqtt import Bridge, event_schleife, mqtt_probe
from app.integrations.erp import (
    BEISPIEL_DATEI,
    AuftragsQuelle,
    RueckmeldeZiel,
    SapMockQuelle,
    SapMockZiel,
)
from app.integrations.sap_odata import SapClient, SapODataQuelle, SapODataZiel, SapVerbindung
from app.plugins.registry import PluginRegistry
from app.plugins.zustellung import plugin_event_schleife
from app.services import auftraege as auftrag_service
from app.services import erp_rueckmeldung as rueckmeldung_service
from app.services.common import Sessionmaker

logger = logging.getLogger(__name__)

ERP_ABRUF = Principal(
    subject="system:erp-abruf",
    username="erp-abruf",
    name="Automatischer ERP-Abruf",
    roles=frozenset({Role.ERP_IMPORT}),
)


def build_sap_client(settings: Settings) -> SapClient | None:
    """Ein gemeinsamer OData-Client für Abruf und Rückmeldung (Session, CSRF-Token)."""
    if settings.erp_adapter != "sap" or not settings.sap_url:
        return None
    return SapClient(
        SapVerbindung(
            url=settings.sap_url,
            mandant=settings.sap_mandant,
            benutzer=settings.sap_benutzer,
            passwort=settings.sap_passwort.get_secret_value() if settings.sap_passwort else None,
            api_key=settings.sap_api_key.get_secret_value() if settings.sap_api_key else None,
            timeout_s=settings.sap_timeout_s,
            ca_datei=settings.sap_ca_datei,
        )
    )


def build_erp_quelle(settings: Settings, sap: SapClient | None = None) -> AuftragsQuelle | None:
    if settings.erp_adapter == "mock":
        return SapMockQuelle(
            settings.erp_mock_datei or BEISPIEL_DATEI, settings.erp_arbeitsplatz_linie
        )
    if sap is not None:
        return SapODataQuelle(sap, settings.erp_arbeitsplatz_linie, werk=settings.sap_werk)
    return None


ERP_RUECKMELDUNG = Principal(
    subject="system:erp-rueckmeldung",
    username="erp-rueckmeldung",
    name="ERP-Rückmeldung",
    roles=frozenset(),
)


def build_erp_ziel(settings: Settings, sap: SapClient | None = None) -> RueckmeldeZiel | None:
    if settings.erp_adapter == "mock":
        return SapMockZiel(
            settings.erp_mock_rueckmeldung_datei,
            settings.erp_mock_fehlerquote,
            settings.erp_mock_unklarquote,
        )
    if sap is not None:
        return SapODataZiel(sap, vorgang=settings.sap_vorgang, folge=settings.sap_folge)
    return None


async def erp_rueckmelde_schleife(
    sessionmaker: Sessionmaker, ziel: RueckmeldeZiel, settings: Settings
) -> None:
    """Stellt fällige Rückmeldungen zu; volle Durchgänge laufen ohne Pause weiter."""
    while True:
        try:
            versucht = await rueckmeldung_service.zustellen(
                sessionmaker,
                ziel,
                ERP_RUECKMELDUNG,
                max_versuche=settings.erp_rueckmeldung_max_versuche,
            )
        except Exception:
            logger.exception("ERP-Rückmeldung (%s): Durchgang fehlgeschlagen", ziel.name)
            versucht = 0
        if not versucht:
            await asyncio.sleep(settings.erp_rueckmeldung_intervall_s)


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

    plugins = PluginRegistry.laden(
        settings.plugins, entry_points_laden=settings.plugins_entry_points
    )
    sap = build_sap_client(settings)
    erp_quelle = build_erp_quelle(settings, sap)
    erp_ziel = build_erp_ziel(settings, sap)
    engine = create_engine(settings)  # verbindet erst bei der ersten Abfrage
    http = httpx.AsyncClient(timeout=5.0)
    token_verifier = TokenVerifier(
        JwksCache(settings.jwks_url, http, ttl_s=settings.jwks_cache_ttl_s),
        issuer=settings.oidc_issuer,
        audience=settings.oidc_audience,
        leeway_s=settings.oidc_leeway_s,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        plugins.binden(app.state.sessionmaker)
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
        if erp_ziel is not None:
            hintergrund.append(
                asyncio.create_task(
                    erp_rueckmelde_schleife(app.state.sessionmaker, erp_ziel, settings)
                )
            )
        for plugin in plugins.mit_hook("on_event"):
            hintergrund.append(
                asyncio.create_task(
                    plugin_event_schleife(
                        app.state.sessionmaker, plugin, settings.plugin_event_intervall_s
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
            if sap is not None:
                await sap.aclose()

    configure_oauth2_urls(settings.oidc_issuer)
    app = FastAPI(
        title="MES Core",
        version=__version__,
        lifespan=lifespan,
        dependencies=[Depends(signaturpflicht)],
        swagger_ui_init_oauth={
            "clientId": settings.oidc_client_id,
            "usePkceWithAuthorizationCodeGrant": True,
            "scopes": "openid profile",
        },
    )
    app.state.sessionmaker = create_sessionmaker(engine)
    app.state.token_verifier = token_verifier
    app.state.settings = settings
    app.state.erp_quelle = erp_quelle
    app.state.erp_ziel = erp_ziel
    app.state.plugins = plugins
    register_error_handlers(app)
    app.add_middleware(Groessengrenze, max_bytes=settings.anfrage_max_bytes)
    app.include_router(health.router)
    app.include_router(me.router)
    for modul in (
        materialien,
        equipment,
        rezepturen,
        personal,
        stillstandsgruende,
        auftraege,
        leitstand,
        ausfuehrung,
        maschinendaten,
        chargen,
        oee,
        erp_rueckmeldungen,
        qm,
        pruefungen,
        abweichungen,
        wartung,
        stoerungen,
        plugins_api,
    ):
        app.include_router(modul.router)
    plugins.routen_einhaengen(app)
    return app
