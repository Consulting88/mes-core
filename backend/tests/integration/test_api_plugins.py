# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Beispiel-Plugin „Pflichtkommentar“ über die API: alle vier Hooks."""

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.api.deps import get_sessionmaker
from app.api.security import get_token_verifier
from app.config import Settings
from app.db.session import create_sessionmaker
from app.domain.permissions import Permission
from app.main import create_app
from app.plugins.api import Plugin, PluginSeite
from app.plugins.beispiele.pflichtkommentar import Pflichtkommentar
from app.plugins.registry import PluginLadefehler, PluginRegistry, _instanz
from app.plugins.zustellung import events_zustellen
from tests.auth_helpers import ISSUER, TestIdp, verifier_for
from tests.integration.api_helpers import ok, problem
from tests.integration.conftest import IntegrationDatabase, as_role
from tests.integration.test_api_ausfuehrung import AUFTRAEGE, _starten
from tests.integration.test_api_ausfuehrung import setup as setup

PFAD = "app.plugins.beispiele.pflichtkommentar:erstellen"


@dataclass(frozen=True)
class PluginApp:
    client: AsyncClient
    registry: PluginRegistry
    sessionmaker: async_sessionmaker[AsyncSession]


@pytest.fixture
async def plugin_app(
    migrated_db: IntegrationDatabase, app_engine: AsyncEngine, idp: TestIdp
) -> AsyncIterator[PluginApp]:
    app = create_app(
        Settings(
            database_url=SecretStr(migrated_db.app_url),
            oidc_issuer=ISSUER,
            plugins=[PFAD],
            plugins_entry_points=False,
        )
    )
    registry: PluginRegistry = app.state.plugins
    sessionmaker = create_sessionmaker(app_engine)
    registry.binden(sessionmaker)
    app.dependency_overrides[get_token_verifier] = lambda: verifier_for(idp)
    app.dependency_overrides[get_sessionmaker] = lambda: sessionmaker
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield PluginApp(client, registry, sessionmaker)


async def test_pflichtkommentar_uses_all_hooks(
    api: AsyncClient,
    plugin_app: PluginApp,
    idp: TestIdp,
    setup: dict[str, Any],
) -> None:
    client, sessionmaker = plugin_app.client, plugin_app.sessionmaker
    [plugin] = plugin_app.registry.plugins
    assert isinstance(plugin, Pflichtkommentar)
    await events_zustellen(sessionmaker, plugin)  # Cursor ab jetzt
    werker = as_role(idp, "werker", "max.muster")
    await _starten(api, idp, setup["auftrag"])
    url = f"{AUFTRAEGE}/{setup['auftrag']['id']}/buchungen"

    abgelehnt = problem(
        await client.post(
            url, json={"id": str(uuid.uuid4()), "menge": "10", "ausschuss": "2"}, headers=werker
        ),
        422,
    )
    assert abgelehnt["title"] == "Abgelehnt von Plugin pflichtkommentar"
    assert abgelehnt["errors"][0]["feld"] == "kommentar"

    state = ok(
        await client.post(
            url,
            json={
                "id": str(uuid.uuid4()),
                "menge": "10",
                "ausschuss": "2",
                "kommentar": "Folie gerissen",
            },
            headers=werker,
        )
    )
    assert (state["istmenge"], state["ausschuss"]) == ("10", "2")  # Ablehnung zählt nicht
    ok(await client.post(url, json={"id": str(uuid.uuid4()), "menge": "5"}, headers=werker))
    while await events_zustellen(sessionmaker, plugin):
        pass

    bericht = ok(await client.get("/api/v1/plugins/pflichtkommentar/ausschuss", headers=werker))
    assert bericht["geprueft"] == 2
    assert [(m["ausschuss"], m["kommentar"]) for m in bericht["meldungen"]] == [
        ("2", "Folie gerissen")
    ]

    antwort = await client.get("/api/v1/plugins", headers=werker)
    assert antwort.status_code == 200
    [info] = antwort.json()
    assert info["name"] == "pflichtkommentar"
    assert info["hooks"] == ["before_write", "after_write", "on_event", "register_routes"]
    assert info["routen"] == "/api/v1/plugins/pflichtkommentar"
    assert info["cursor"]["rueckstand"] == 0
    assert info["cursor"]["letzter_fehler"] is None
    assert info["skript"] == "/api/v1/plugins/pflichtkommentar/oberflaeche.js"
    assert info["seiten"] == [
        {"pfad": "ausschuss", "titel": {"de": "Ausschussbegründungen", "en": "Scrap reasons"}}
    ]


async def test_plugin_routes_need_login(plugin_app: PluginApp) -> None:
    client = plugin_app.client
    problem(await client.get("/api/v1/plugins/pflichtkommentar/ausschuss"), 401)
    problem(await client.get("/api/v1/plugins"), 401)


async def test_without_plugins_the_list_is_empty(api: AsyncClient, idp: TestIdp) -> None:
    antwort = await api.get("/api/v1/plugins", headers=as_role(idp, "werker"))
    assert (antwort.status_code, antwort.json()) == (200, [])


async def test_plugin_page_script_is_served(plugin_app: PluginApp) -> None:
    client = plugin_app.client
    # Programmcode ohne Daten: ohne Anmeldung abrufbar (dynamischer Import im Browser).
    antwort = await client.get("/api/v1/plugins/pflichtkommentar/oberflaeche.js")
    assert antwort.status_code == 200
    assert antwort.headers["content-type"].startswith("text/javascript")
    assert "export function mount" in antwort.text
    problem(await client.get("/api/v1/plugins/gibt-es-nicht/oberflaeche.js"), 404)


async def test_plugin_pages_are_filtered_by_permission(plugin_app: PluginApp, idp: TestIdp) -> None:
    [plugin] = plugin_app.registry.plugins
    seiten = type(plugin).seiten
    try:
        type(plugin).seiten = (
            *seiten,
            PluginSeite("verwaltung", {"de": "Verwaltung"}, Permission.BENUTZER_VERWALTEN),
        )
        for rolle, erwartet in (("werker", ["ausschuss"]), ("admin", ["ausschuss", "verwaltung"])):
            antwort = await plugin_app.client.get("/api/v1/plugins", headers=as_role(idp, rolle))
            [info] = antwort.json()
            assert [s["pfad"] for s in info["seiten"]] == erwartet
    finally:
        type(plugin).seiten = seiten


@pytest.mark.parametrize(
    ("attribute", "meldung"),
    [
        ({"seiten": (PluginSeite("x", {"de": "X"}),)}, "Seiten ohne Skript"),
        (
            {"oberflaeche": __file__, "seiten": (PluginSeite("Gross", {"de": "X"}),)},
            "ungültig",
        ),
        ({"oberflaeche": __file__, "seiten": (PluginSeite("x", {"en": "X"}),)}, "ungültig"),
    ],
)
def test_invalid_plugin_pages_stop_loading(attribute: dict[str, Any], meldung: str) -> None:
    kaputt = type("Kaputt", (Plugin,), {"name": "kaputt", **attribute})
    with pytest.raises(PluginLadefehler, match=meldung):
        _instanz(kaputt, "test")
